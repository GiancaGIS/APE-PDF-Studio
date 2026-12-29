"""Non-destructive PDF operations and revision history; no Qt imports.

Each edit creates a full PDF snapshot in a per-document temporary directory.
This favors reliable undo/redo over speed on very large files.
Saving uses an atomic replacement in the destination directory.
"""

from __future__ import annotations
from .localization import tr

import os
import math
import shutil
import tempfile
from pathlib import Path
from .user_paths import user_path, same_file
from typing import Callable
from uuid import uuid4

from pypdf import PdfReader, PdfWriter
from pypdf.annotations import Highlight, Text
from pypdf.generic import ArrayObject, FloatObject, NameObject, DictionaryObject, DecodedStreamObject, TextStringObject, NumberObject

from .documents.document_info import inspect_document
from .documents.metadata import EDITABLE_FIELDS, MetadataSnapshot, read_metadata, valid_xml_text, write_metadata
from .errors import PDFOperationError, PDFPasswordRequired, PDFSecurityError
from .security.policy import SecurityReport, check_pdf, configure_parser, copy_checked
from .documents.page_coordinates import to_pdf, from_pdf, displayed_size
from .security.provenance import propagate_zone
from .security.private_work import PrivateDirectory, check_budget


class PDFEditor:
    """Owns one PDF's immutable source, working snapshots and save target."""

    def __init__(self, source: str | Path, password: str | None = None, *, workspace: Path | None = None):
        self.source = user_path(source)
        if not self.source.is_file() or self.source.suffix.lower() != ".pdf":
            raise PDFOperationError(tr("Seleziona un file PDF esistente."))
        self._temp = PrivateDirectory(dir=workspace)
        original = Path(self._temp.name) / "original.pdf"
        try:
            copy_checked(self.source, original)
            self.security_report = check_pdf(original, password)
            configure_parser()
            with PdfReader(original) as reader:
                self.encrypted = reader.is_encrypted
                if self.encrypted and not reader.decrypt(password or ""):
                    raise PDFPasswordRequired(tr("Password necessaria o non corretta."))
                if not len(reader.pages):
                    raise PDFOperationError(tr("Il PDF non contiene pagine."))
                self.document_info = inspect_document(reader)
                self._original_metadata = read_metadata(reader)
        except PDFOperationError:
            self._temp.cleanup()
            raise
        except Exception as exc:
            self._temp.cleanup()
            raise PDFOperationError(tr('Impossibile leggere il PDF: {0}', exc)) from exc
        self._revisions: list[Path] = [original]
        self._attachment_flags = {original: "attachments" in self.security_report.findings}
        self._index = 0
        self._saved_index = 0
        self.output_path = self.source
        self._password = password
        from .editing.text_edit import TextCache
        self._text_cache = TextCache()

    @property
    def path(self) -> Path:
        return self._revisions[self._index]

    @property
    def dirty(self) -> bool:
        return self._index != self._saved_index

    @property
    def modified_from_original(self) -> bool:
        return self._index != 0

    @property
    def can_undo(self) -> bool:
        return self._index > 0

    @property
    def can_redo(self) -> bool:
        return self._index < len(self._revisions) - 1

    def _reader(self, path: Path | None = None) -> PdfReader:
        if self.encrypted:
            raise PDFOperationError(
                tr("I PDF protetti da password sono in sola lettura in questa versione.")
            )
        try:
            return PdfReader(path or self.path, strict=False)
        except Exception as exc:
            raise PDFOperationError(tr('Impossibile elaborare il PDF: {0}', exc)) from exc

    @staticmethod
    def _copy_metadata(writer: PdfWriter, reader: PdfReader) -> None:
        if reader.metadata:
            values = {
                str(key): str(value)
                for key, value in reader.metadata.items()
                if isinstance(key, str) and key.startswith("/") and value is not None
            }
            if values:
                writer.add_metadata(values)
        metadata = reader.root_object.get("/Metadata")
        if metadata is not None and "/Metadata" not in writer.root_object:
            writer.root_object[NameObject("/Metadata")] = metadata.clone(writer)

    def _commit(self, transform: Callable[[PdfWriter, PdfReader], None], *, copy_metadata: bool = True, origins=()) -> None:
        check_budget(Path(self._temp.name), self.path.stat().st_size)
        reader = self._reader()
        candidate = Path(self._temp.name) / f"rev_{uuid4().hex}.pdf"
        try:
            writer = PdfWriter()
            transform(writer, reader)
            if len(writer.pages) == 0:
                raise PDFOperationError(tr("Il documento deve contenere almeno una pagina."))
            if copy_metadata:
                self._copy_metadata(writer, reader)
                # Page rebuilds do not copy the catalog's embedded files.
                root = reader.root_object
                if ("/Names" in root and isinstance(root["/Names"], DictionaryObject)
                        and "/EmbeddedFiles" in root["/Names"]):
                    if "/Names" not in writer.root_object:
                        writer.root_object[NameObject("/Names")] = DictionaryObject()
                    names = writer.root_object["/Names"]
                    if "/EmbeddedFiles" not in names:
                        names[NameObject("/EmbeddedFiles")] = root["/Names"]["/EmbeddedFiles"].clone(writer)
                if "/AF" in root and "/AF" not in writer.root_object:
                    writer.root_object[NameObject("/AF")] = root["/AF"].clone(writer)
            with candidate.open("wb") as stream:
                writer.write(stream)
            propagate_zone(candidate, self.path, *origins)
            check_budget(Path(self._temp.name))
            # Combined pages and generated content must still satisfy the input
            # policy before the revision is parsed or passed to the renderer.
            report = check_pdf(candidate)
            # Verify the PDF was produced before changing history.
            check = PdfReader(candidate)
            count = len(check.pages)
            check.close()
            if count == 0:
                raise PDFOperationError(tr("Il PDF generato è vuoto."))
        except PDFOperationError:
            candidate.unlink(missing_ok=True)
            raise
        except Exception as exc:
            candidate.unlink(missing_ok=True)
            raise PDFOperationError(tr('Modifica non riuscita: {0}', exc)) from exc
        finally:
            reader.close()

        self._text_cache.invalidate()
        obsolete = self._revisions[self._index + 1:]
        for old in obsolete:
            self._attachment_flags.pop(old, None)
            if old != self.source:
                old.unlink(missing_ok=True)
        if self._saved_index > self._index:
            self._saved_index = -1
        self._revisions = self._revisions[: self._index + 1] + [candidate]
        self._index += 1
        self._attachment_flags[candidate] = "attachments" in report.findings
        self.security_report = SecurityReport(
            tuple(sorted((set(self.security_report.findings) - {"attachments"}) | set(report.findings))),
            self.security_report.memory_limited and report.memory_limited,
        )

    @staticmethod
    def _valid_page(page: int, count: int) -> None:
        if not 0 <= page < count:
            raise PDFOperationError(tr('Pagina non valida: {0}.', page + 1))

    def attachments(self):
        from .documents.attachments import list_files
        with self._reader() as reader:
            return list_files(reader)

    def add_attachment(self, snapshot, name, revision):
        from .documents.attachments import add_file
        if revision != self.path:
            raise PDFOperationError(tr("Il documento è cambiato. Riapri la gestione degli allegati."))
        self._commit(lambda w, r: add_file(w, r, snapshot, name), copy_metadata=False)

    def remove_attachment(self, index, revision):
        from .documents.attachments import remove_file
        if revision != self.path:
            raise PDFOperationError(tr("Il documento è cambiato. Riapri la gestione degli allegati."))
        self._commit(lambda w, r: remove_file(w, r, index), copy_metadata=False)

    def extract_attachment(self, index, artifact, revision, expected_suffix):
        from .documents.attachments import extract_file
        if revision != self.path:
            raise PDFOperationError(tr("Il documento è cambiato. Riapri la gestione degli allegati."))
        with self._reader() as reader:
            return extract_file(reader, index, artifact, expected_suffix)

    def metadata(self) -> MetadataSnapshot:
        if self.encrypted:
            return self._original_metadata
        reader = self._reader()
        try:
            return read_metadata(reader)
        finally:
            reader.close()

    def signature_certificates(self, index: int):
        """Read the certificates of a signature from the untouched revision."""
        from .documents.signature_certificates import read_signature_certificates

        if type(index) is not int or not 0 <= index < len(self.document_info.signatures):
            raise PDFOperationError(tr("Firma digitale non disponibile."))
        with PdfReader(self._revisions[0]) as reader:
            if reader.is_encrypted and not reader.decrypt(self._password or ""):
                raise PDFPasswordRequired(tr("Password necessaria o non corretta."))
            return read_signature_certificates(reader, index)

    def update_metadata(self, values: dict[str, str]) -> None:
        if self.encrypted:
            raise PDFOperationError(tr("I PDF protetti sono in sola lettura."))
        if not isinstance(values, dict) or any(key not in EDITABLE_FIELDS for key in values):
            raise PDFOperationError(tr("Si possono modificare soltanto i campi descrittivi del documento."))
        if any(not isinstance(value, str) or not valid_xml_text(value) for value in values.values()):
            raise PDFOperationError(tr("I metadati contengono caratteri non validi."))
        current = self.metadata()
        if not current.editable:
            raise PDFOperationError(tr("I metadati XMP non sono leggibili: modifica disabilitata."))
        changes = {key: value for key, value in values.items() if value != current.values[key]}
        if not changes:
            return

        def op(writer: PdfWriter, reader: PdfReader) -> None:
            # Preserve outlines, forms, attachments and custom metadata. This
            # still rewrites the file, so the original signatures are invalidated.
            writer.clone_document_from_reader(reader)
            write_metadata(writer, changes)

        self._commit(op, copy_metadata=False)

    def interactions(self):
        """Inspect links and static fields in the already checked revision."""
        from .security.pdf_links import read_links
        from .forms.pdf_forms import read_fields
        with PdfReader(self.path) as reader:
            if reader.is_encrypted and not reader.decrypt(self._password or ""):
                raise PDFPasswordRequired(tr("Password necessaria o non corretta."))
            return read_links(reader), read_fields(reader)

    def fill_form(self, values: dict, revision: str | Path) -> None:
        from .forms.pdf_forms import read_fields, validate_changes, write_values
        if Path(revision) != self.path:
            raise PDFOperationError(tr("Il documento è cambiato. Riapri il modulo prima di compilare."))
        with self._reader() as reader:
            changes = validate_changes(read_fields(reader), values)
        if not changes:
            return

        def op(writer, reader):
            writer.clone_document_from_reader(reader)
            writer.pdf_header = reader.pdf_header
            write_values(writer, changes)

        self._commit(op, copy_metadata=False)

    def insert_blank(self, index: int, reference: int = 0, paper: str = 'same') -> None:
        from .editing.document_tools import insert_blank
        self._commit(lambda writer, reader: insert_blank(writer, reader, index, reference, paper))

    def add_watermark(self, text, size, color, opacity, angle) -> None:
        from .editing.document_tools import watermark
        self._commit(lambda writer, reader: watermark(writer, reader, text, size, color, opacity, angle))

    def _require_revision(self, revision):
        if revision != self.path:
            raise PDFOperationError(tr("Il documento è cambiato. Ripeti l'operazione."))

    def organize_pages(self, action, pages, position, revision):
        from .editing.page_tools import organize
        self._require_revision(revision)
        self._commit(lambda w, r: organize(w, r, action, pages, position), copy_metadata=action == "delete")

    def insert_pages(self, snapshot, pages, position, revision):
        from .editing.page_tools import import_pages
        self._require_revision(revision)
        check_pdf(snapshot)
        self._commit(lambda w, r: import_pages(w, r, snapshot, pages, position),
                     copy_metadata=False, origins=(snapshot,))

    def update_bookmarks(self, rows, revision):
        from .editing.page_tools import bookmarks
        self._require_revision(revision)
        self._commit(lambda w, r: bookmarks(w, r, rows), copy_metadata=False)

    def number_pages(self, start, placement, total, size, revision):
        from .editing.page_tools import number_pages
        self._require_revision(revision)
        self._commit(lambda w, r: number_pages(w, r, start, placement, total, size), copy_metadata=False)

    def pictures(self, page):
        from .editing.picture_tools import pictures
        with self._reader() as reader:
            return pictures(reader, page)

    def edit_picture(self, page, index, rect, angle, asset, revision):
        from .editing.picture_tools import edit_picture
        self._require_revision(revision)
        self._commit(lambda w, r: edit_picture(w, r, page, index, rect, angle, asset), copy_metadata=False)

    def prepare_stamp(self, text, rgb, asset, raster):
        from .editing.picture_tools import stamp
        if self.encrypted:
            raise PDFOperationError(tr("I PDF protetti sono in sola lettura."))
        return stamp(text, rgb, asset, raster)

    def prepare_signature(self, source, asset, raster):
        from .editing.image_signature import prepare
        if self.encrypted:
            raise PDFOperationError(tr('I PDF protetti sono in sola lettura.'))
        return prepare(source, asset, raster)

    def insert_signature(self, page, asset, rect, revision):
        from .editing.image_signature import insert
        if str(revision) != str(self.path):
            raise PDFOperationError(tr("Il documento è cambiato. Ripeti l'operazione."))
        self._commit(lambda writer, reader: insert(writer, reader, page, asset, rect))

    def ink(self):
        from .editing.ink import read_ink
        with PdfReader(self.path) as reader:
            if reader.is_encrypted and not reader.decrypt(self._password or ''):
                raise PDFPasswordRequired(tr("Password necessaria o non corretta."))
            return read_ink(reader)

    def update_ink(self, strokes, deleted, revision, replaced=()) -> None:
        from .editing.ink import apply_ink
        if str(revision) != str(self.path):
            raise PDFOperationError(tr("Il documento è cambiato. Ripeti l'operazione."))
        if not isinstance(strokes, list) or not isinstance(deleted, list) or not isinstance(replaced, (list, tuple)):
            raise PDFOperationError('Invalid ink batch')
        if strokes or deleted or replaced:
            self._commit(lambda writer, reader: apply_ink(writer, reader, strokes, deleted, replaced))

    def rotate(self, page: int, degrees: int = 90) -> None:
        if degrees not in (90, 180, 270, -90, -180, -270):
            raise PDFOperationError(tr("Rotazione consentita: multipli di 90°."))

        def op(writer: PdfWriter, reader: PdfReader) -> None:
            self._valid_page(page, len(reader.pages))
            writer.append(reader)
            writer.pages[page].rotate(degrees)

        self._commit(op)

    def create_form_fields(self, proposals: list, revision: str | Path) -> None:
        from .forms.form_design import create_fields
        if Path(revision) != self.path:
            raise PDFOperationError(tr("Il documento è cambiato. Ripeti la preparazione del modulo."))

        def op(writer, reader):
            writer.clone_document_from_reader(reader)
            writer.pdf_header = reader.pdf_header
            create_fields(writer, proposals)

        self._commit(op, copy_metadata=False)

    def form_design(self):
        from .forms.form_edit import design_fields
        with self._reader() as reader:
            return design_fields(reader)

    def update_form_fields(self, proposals: list, deleted: list, revision: str | Path) -> None:
        from .forms.form_edit import apply_design, design_fields, validate_design
        if Path(revision) != self.path:
            raise PDFOperationError(tr("Il documento è cambiato. Ripeti la preparazione del modulo."))
        with self._reader() as reader:
            proposals = validate_design(reader, proposals, deleted)
            if not deleted and proposals == design_fields(reader):
                return

        def op(writer, reader):
            writer.clone_document_from_reader(reader)
            writer.pdf_header = reader.pdf_header
            apply_design(writer, proposals, deleted)

        self._commit(op, copy_metadata=False)

    def delete(self, page: int) -> None:
        def op(writer: PdfWriter, reader: PdfReader) -> None:
            count = len(reader.pages)
            self._valid_page(page, count)
            if count == 1:
                raise PDFOperationError(tr("Non puoi eliminare l'ultima pagina."))
            for i in range(count):
                if i != page:
                    writer.add_page(reader.pages[i])

        self._commit(op)

    def move(self, page: int, offset: int) -> None:
        if offset not in (-1, 1):
            raise PDFOperationError(tr("Spostamento consentito: -1 o +1."))

        def op(writer: PdfWriter, reader: PdfReader) -> None:
            count = len(reader.pages)
            self._valid_page(page, count)
            target = page + offset
            self._valid_page(target, count)
            order = list(range(count))
            order[page], order[target] = order[target], order[page]
            for i in order:
                writer.add_page(reader.pages[i])

        self._commit(op)

    def insert_pdf(self, filename: str | Path, after_page: int) -> None:
        incoming = user_path(filename)
        if not incoming.is_file():
            raise PDFOperationError(tr("Il PDF da inserire non esiste."))

        def op(writer: PdfWriter, reader: PdfReader) -> None:
            self._valid_page(after_page, len(reader.pages))
            other = PdfReader(snapshot)
            try:
                if other.is_encrypted:
                    raise PDFOperationError(tr("Non è possibile inserire un PDF protetto."))
                if not other.pages:
                    raise PDFOperationError(tr("Il PDF da inserire è vuoto."))
                for index, original in enumerate(reader.pages):
                    writer.add_page(original)
                    if index == after_page:
                        for extra in other.pages:
                            writer.add_page(extra)
            finally:
                other.close()

        with PrivateDirectory(dir=self._temp.name) as work:
            snapshot = Path(work) / "input.pdf"
            copy_checked(incoming, snapshot)
            report = check_pdf(snapshot)
            self._commit(op, origins=(snapshot,))
        self.security_report = SecurityReport(tuple(sorted(set(self.security_report.findings) | (set(report.findings) - {"attachments"}))),
                                              self.security_report.memory_limited and report.memory_limited)

    @staticmethod
    def _note_rect(page, position, size):
        width, height = displayed_size(page)
        if (not isinstance(position, (tuple, list)) or len(position) != 2 or
                any(type(v) not in (int, float) or not 0 <= v <= limit for v, limit in zip(position, (width, height))) or
                any(not math.isfinite(v) or v <= 0 for v in (width, height, *size))):
            raise PDFOperationError(tr("Scegli un punto all'interno della pagina."))
        w, h = min(width, size[0]), min(height, size[1])
        x, y = min(position[0], width - w), min(position[1], height - h)
        x0, y0 = to_pdf(page, x, y)
        x1, y1 = to_pdf(page, x + w, y + h)
        return min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)

    @staticmethod
    def _note_bounds(page, note):
        left, bottom, right, top = map(float, note["/Rect"])
        x0, y0 = from_pdf(page, left, bottom)
        x1, y1 = from_pdf(page, right, top)
        return min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)

    @staticmethod
    def _note_movable(note):
        # Older pypdf Text annotations wrote /Flags instead of the standard /F.
        flags = note.get("/F", note.get("/Flags", 0))
        # ReadOnly and Locked both prohibit changing the annotation's position.
        return isinstance(flags, int) and not flags & (64 | 128)

    def add_note(self, page: int, message: str, position=None) -> None:
        message = message.strip()
        if not message:
            raise PDFOperationError(tr("La nota non può essere vuota."))
        if len(message) > 32768 or not valid_xml_text(message):
            raise PDFOperationError(tr("Il testo della nota è troppo lungo o contiene caratteri non validi."))

        def op(writer: PdfWriter, reader: PdfReader) -> None:
            self._valid_page(page, len(reader.pages))
            writer.clone_document_from_reader(reader)
            target = writer.pages[page]
            point = position
            if point is None:
                width, height = displayed_size(target)
                point = (max(0, width - 60), min(36, height))
            rect = self._note_rect(target, point, (24, 24))
            note = Text(rect=rect, text=message, open=False, flags=4)
            note.pop("/Flags", None)
            note[NameObject("/F")] = NumberObject(4)
            note[NameObject("/Name")] = NameObject("/Comment")
            note[NameObject("/C")] = ArrayObject([FloatObject(v) for v in (1, .84, .2)])
            appearance = DecodedStreamObject()
            appearance.update({NameObject("/Type"): NameObject("/XObject"), NameObject("/Subtype"): NameObject("/Form"),
                               NameObject("/BBox"): ArrayObject([NumberObject(v) for v in (0, 0, 24, 24)]),
                               NameObject("/Resources"): DictionaryObject()})
            appearance.set_data(b"q 1 .84 .2 rg .65 .44 .05 RG 1 w 5 5 m 2 5 1 8 1 12 c 1 18 5 21 12 21 c 19 21 23 18 23 12 c 23 7 19 5 12 5 c 6 1 l 7 5 l h B .8 .58 .12 RG 1 w 6 15 m 18 15 l S 6 11 m 15 11 l S Q")
            note[NameObject("/AP")] = DictionaryObject({NameObject("/N"): writer._add_object(appearance)})
            writer.add_annotation(page_number=page, annotation=note)

        self._commit(op)

    def notes(self):
        reader = PdfReader(self.path)
        if reader.is_encrypted:
            reader.decrypt(self._password or "")
        result = {}
        try:
            for number, page in enumerate(reader.pages):
                entries = []
                for index, reference in enumerate(page.get("/Annots", ArrayObject()).get_object()):
                    note = reference.get_object()
                    if note.get("/Subtype") != "/Text" or "/Rect" not in note:
                        continue
                    entries.append({"index": index, "text": str(note.get("/Contents", "")),
                                    "rect": self._note_bounds(page, note),
                                    "movable": not self.encrypted and self._note_movable(note)})
                if entries:
                    result[number] = entries
            return result
        finally:
            reader.close()

    def move_note(self, page: int, index: int, position, revision: Path) -> None:
        """Move the existing annotation in displayed points, retaining its appearance and links."""
        self._require_revision(revision)
        if type(page) is not int or type(index) is not int:
            raise PDFOperationError(tr("La nota non è più disponibile."))

        def op(writer, reader):
            self._valid_page(page, len(reader.pages))
            writer.clone_document_from_reader(reader)
            target = writer.pages[page]
            annotations = target.get("/Annots", ArrayObject()).get_object()
            if not 0 <= index < len(annotations):
                raise PDFOperationError(tr("La nota non è più disponibile."))
            note = annotations[index].get_object()
            if note.get("/Subtype") != "/Text" or "/Rect" not in note or not self._note_movable(note):
                raise PDFOperationError(tr("Impossibile spostare questa nota."))
            left, top, right, bottom = self._note_bounds(target, note)
            size = right - left, bottom - top
            if any(length > limit for length, limit in zip(size, displayed_size(target))):
                raise PDFOperationError(tr("Impossibile spostare questa nota."))
            rect = self._note_rect(target, position, size)
            note[NameObject("/Rect")] = ArrayObject([FloatObject(v) for v in rect])

        self._commit(op)

    def update_note(self, page: int, index: int, message: str | None):
        if message is not None and (not message.strip() or len(message) > 32768 or not valid_xml_text(message)):
            raise PDFOperationError(tr("Il testo della nota non è valido."))
        def op(writer, reader):
            self._valid_page(page, len(reader.pages))
            writer.clone_document_from_reader(reader)
            annotations = writer.pages[page].get("/Annots", ArrayObject()).get_object()
            if not 0 <= index < len(annotations) or annotations[index].get_object().get("/Subtype") != "/Text":
                raise PDFOperationError(tr("La nota non è più disponibile."))
            note = annotations[index].get_object()
            if message is None:
                popup = note.get("/Popup")
                annotations[:] = [ref for i, ref in enumerate(annotations) if i != index and ref != popup]
            else:
                note[NameObject("/Contents")] = TextStringObject(message.strip())
        self._commit(op)

    def add_text_markup(self, page: int, rectangles: list[tuple[float, float, float, float]], kind: str = "highlight") -> None:
        """Annotate bounds in displayed page points, with origin at top-left."""
        if kind not in ("highlight", "underline") or not rectangles:
            raise PDFOperationError(tr("Seleziona del testo da evidenziare o sottolineare."))

        self._mark_groups([(page, rectangles)], kind)

    def add_measurements(self, records, revision):
        from .editing.measurement_annotations import add_measurements
        if self.encrypted:
            raise PDFOperationError(tr("I PDF protetti sono in sola lettura."))
        if revision != self.path:
            raise PDFOperationError(tr("Il documento è cambiato. Ripeti la misurazione."))

        def op(writer, reader):
            writer.clone_document_from_reader(reader)
            add_measurements(writer, records)

        self._commit(op, copy_metadata=False)

    def highlight_search(self, groups, revision):
        from .documents.search import MAX_RECTS, MAX_RESULTS
        if self.encrypted:
            raise PDFOperationError(tr("I PDF protetti sono in sola lettura."))
        if revision != self.path:
            raise PDFOperationError(tr("Il documento è cambiato. Ripeti la ricerca."))
        if not isinstance(groups, list) or not 1 <= len(groups) <= MAX_RESULTS:
            raise PDFOperationError(tr("La selezione di testo non è valida."))
        remaining = MAX_RECTS
        for page, rectangles in groups:
            if type(page) is not int or not isinstance(rectangles, list) or not rectangles:
                raise PDFOperationError(tr("La selezione di testo non è valida."))
            remaining -= len(rectangles)
            if remaining < 0:
                raise PDFOperationError(tr("La selezione di testo non è valida."))
        self._mark_groups(groups, "highlight")

    def _mark_groups(self, groups, kind):
        def op(writer, reader):
            writer.clone_document_from_reader(reader)
            for page, rectangles in groups:
                self._valid_page(page, len(reader.pages))
                annotate(writer, page, rectangles)

        def annotate(writer, page, rectangles):
            target = writer.pages[page]
            box = target.cropbox
            x0, y0, x1, y1 = map(float, box)
            rotation = target.rotation % 360
            unit = float(target.get("/UserUnit", 1))

            def pdf_point(x, y):
                x, y = x / unit, y / unit
                if rotation == 90:
                    return x0 + y, y0 + x
                if rotation == 180:
                    return x1 - x, y0 + y
                if rotation == 270:
                    return x1 - y, y1 - x
                return x0 + x, y1 - y

            quads = []
            points = []
            for left, top, right, bottom in rectangles:
                if (any(type(v) not in (int, float) or not math.isfinite(v) or abs(v) > 1e7
                        for v in (left, top, right, bottom)) or right <= left or bottom <= top):
                    raise PDFOperationError(tr("La selezione di testo non è valida."))
                for x, y in ((left, top), (right, top), (left, bottom), (right, bottom)):
                    px, py = pdf_point(x, y)
                    quads.extend((FloatObject(px), FloatObject(py)))
                    points.append((px, py))
            rect = (min(p[0] for p in points), min(p[1] for p in points),
                    max(p[0] for p in points), max(p[1] for p in points))
            annotation = Highlight(rect=rect, quad_points=ArrayObject(quads),
                                   highlight_color="FFD24A" if kind == "highlight" else "2563EB", printing=True)
            if kind == "underline":
                annotation[NameObject("/Subtype")] = NameObject("/Underline")
            writer.add_annotation(page_number=page, annotation=annotation)

        self._commit(op)

    def extract(self, pages: list[int], destination: str | Path) -> Path:
        if any(same_file(destination, path) for path in [*self._revisions, self.source, self.output_path]):
            raise PDFOperationError(tr("Non puoi estrarre sopra un PDF aperto nella cronologia. Scegli un altro nome."))
        reader = self._reader()
        try:
            if not pages:
                raise PDFOperationError(tr("Indica almeno una pagina da estrarre."))
            if len(set(pages)) != len(pages):
                raise PDFOperationError(tr("L'intervallo contiene pagine duplicate."))
            writer = PdfWriter()
            for page in pages:
                self._valid_page(page, len(reader.pages))
            # Append also rebuilds AcroForm fields for the selected widgets.
            # add_page alone leaves form controls without a document field tree.
            writer.append(reader, pages=pages, import_outline=False)
            self._copy_metadata(writer, reader)
            return self._atomic_write(writer, Path(destination))
        finally:
            reader.close()

    def write_repaired_metadata_copy(self, artifact: Path) -> None:
        from .security.pdf_scripts import repair_metadata_references

        workspace = Path(self._temp.name)
        check_budget(workspace, self.path.stat().st_size)
        created = False
        try:
            with self._reader() as reader:
                writer = PdfWriter(clone_from=reader)
                if not repair_metadata_references(writer):
                    raise PDFOperationError(tr("Nessun riferimento XMP da riparare nella revisione corrente."))
                page_count = len(reader.pages)
                with artifact.open("xb") as output:
                    created = True
                    writer.write(output)
            check_budget(workspace)
            report = check_pdf(artifact)
            with PdfReader(artifact) as verified:
                if len(verified.pages) != page_count or "invalid_metadata" in report.findings:
                    raise PDFOperationError(tr("Impossibile verificare la copia riparata."))
        except Exception:
            if created:
                artifact.unlink(missing_ok=True)
            raise

    def paragraph_at(self, page, position):
        from .editing.paragraph_edit import paragraph_at
        self._text_revision()
        return paragraph_at(self.path, page, position, self._text_cache)

    def paragraph_boxes(self, page):
        from .editing.paragraph_edit import paragraph_boxes
        self._text_revision()
        return paragraph_boxes(self.path, page, self._text_cache)

    def new_paragraph_at(self, page, position):
        from .editing.paragraph_edit import new_paragraph_at
        self._text_revision()
        return new_paragraph_at(self.path, page, position, self._text_cache)

    def paragraph_info(self, target, text, size, alignment):
        return self.text_preview(target, text, size, alignment)

    def text_preview(self, target, text, size, alignment=None, formatting=None, artifact=None):
        from .editing.text_edit import layout_info
        self._text_revision(target)
        return layout_info(self.path, target, text, size, alignment, self._text_cache, artifact, formatting)

    def _text_revision(self, target=None):
        if self.encrypted:
            raise PDFOperationError(tr("I PDF protetti sono in sola lettura."))
        if target is not None and target.revision != str(self.path):
            raise PDFOperationError(tr("Il documento è cambiato. Seleziona nuovamente il testo."))

    def replace_paragraph(self, target, text, size=None, alignment=None, formatting=None):
        self._text_revision(target)
        size = target.size if size is None else size
        alignment = target.alignment if alignment is None else alignment
        if target.members and text == target.text and size == target.size and alignment == target.alignment and formatting is None:
            return
        self._edit_text(target, text, size, alignment, formatting)

    def text_boxes(self, page):
        from .editing.text_edit import editable_boxes
        self._text_revision()
        return editable_boxes(self.path, page, self._text_cache)

    def text_at(self, page, position):
        from .editing.text_edit import find_target
        self._text_revision()
        try:
            return find_target(self.path, page, position, self._text_cache)
        except PDFOperationError:
            raise
        except Exception as exc:
            raise PDFOperationError(tr("Impossibile leggere il testo per la modifica.")) from exc

    def replace_text(self, target, text, size=None, formatting=None):
        self._text_revision(target)
        size = target.size if size is None else size
        if text == target.text and size == target.size and formatting is None:
            return
        self._edit_text(target, text, size, None, formatting)

    def delete_text(self, target):
        self._text_revision(target)
        self._edit_text(target, '', target.size, None, delete=True)

    def _edit_text(self, target, text, size, alignment, formatting=None, *, delete=False):
        from .editing.text_edit import replace_content
        def op(writer, reader):
            self._valid_page(target.page, len(reader.pages))
            replace_content(writer, reader, self.path, target, text, size, alignment,
                            self._text_cache, formatting, delete=delete)
        self._commit(op)

    def apply_ocr(self, result: str | Path, revision: str | Path) -> None:
        """Import a completed OCR job as one undoable edit, rejecting stale results."""
        self._check_ocr_source(result, revision)

        def op(writer, reader):
            with PdfReader(result) as recognized:
                self._check_ocr_pages(reader, recognized)
                writer.clone_document_from_reader(recognized)
                writer.pdf_header = recognized.pdf_header

        self._commit(op, copy_metadata=False)

    def validate_ocr(self, result, revision):
        self._check_ocr_source(result, revision)
        with self._reader() as reader, PdfReader(result) as recognized:
            self._check_ocr_pages(reader, recognized)

    def _check_ocr_source(self, result, revision):
        if self.encrypted:
            raise PDFOperationError(tr("I PDF protetti sono in sola lettura."))
        if Path(revision) != self.path:
            raise PDFOperationError(tr("Il documento è cambiato durante l'OCR. Ripeti il riconoscimento."))
        check_pdf(Path(result))

    @staticmethod
    def _check_ocr_pages(reader, recognized):
        if len(recognized.pages) != len(reader.pages) or any(
                tuple(a.mediabox) != tuple(b.mediabox) or tuple(a.cropbox) != tuple(b.cropbox)
                or a.rotation != b.rotation or a.get("/UserUnit", 1) != b.get("/UserUnit", 1)
                for a, b in zip(recognized.pages, reader.pages)):
            raise PDFOperationError(tr("Il risultato OCR non corrisponde alle pagine del documento."))

    def _atomic_write(self, writer: PdfWriter, destination: Path) -> Path:
        destination = user_path(destination)
        if destination.suffix.lower() != ".pdf":
            raise PDFOperationError(tr("Il file di destinazione deve terminare con .pdf."))
        if not destination.parent.is_dir():
            raise PDFOperationError(tr("La cartella di destinazione non esiste."))
        fd, tmpname = tempfile.mkstemp(prefix=".apex_", suffix=".pdf", dir=destination.parent)
        try:
            with os.fdopen(fd, "wb") as output:
                writer.write(output)
                output.flush()
                os.fsync(output.fileno())
            propagate_zone(tmpname, self.path, destination if destination.exists() else None)
            os.replace(tmpname, destination)
        except Exception as exc:
            Path(tmpname).unlink(missing_ok=True)
            raise PDFOperationError(tr('Salvataggio non riuscito: {0}', exc)) from exc
        return destination

    def save_as(self, destination: str | Path) -> Path:
        if self.encrypted:
            raise PDFOperationError(tr("I PDF protetti non possono essere risalvati con questa versione."))
        destination = user_path(destination)
        if same_file(destination, self.path):
            self.output_path = destination
            self._saved_index = self._index
            return destination
        if destination.suffix.lower() != ".pdf":
            raise PDFOperationError(tr("Il file di destinazione deve terminare con .pdf."))
        if not destination.parent.is_dir():
            raise PDFOperationError(tr("La cartella di destinazione non esiste."))
        fd, tmpname = tempfile.mkstemp(prefix=".apex_", suffix=".pdf", dir=destination.parent)
        try:
            with os.fdopen(fd, "wb") as output, self.path.open("rb") as source:
                shutil.copyfileobj(source, output)
                output.flush()
                os.fsync(output.fileno())
            propagate_zone(tmpname, self.path, destination if destination.exists() else None)
            os.replace(tmpname, destination)
        except Exception as exc:
            Path(tmpname).unlink(missing_ok=True)
            raise PDFOperationError(tr('Salvataggio non riuscito: {0}', exc)) from exc
        self.output_path = destination
        self._saved_index = self._index
        return destination

    def _select_revision(self, index):
        path = self._revisions[index]
        if path not in self._attachment_flags:
            # A restarted worker initially knows only the restored revision.
            self._attachment_flags[path] = "attachments" in check_pdf(path, self._password).findings
        findings = set(self.security_report.findings) - {"attachments"}
        if self._attachment_flags[path]:
            findings.add("attachments")
        self.security_report = SecurityReport(tuple(sorted(findings)), self.security_report.memory_limited)
        self._text_cache.invalidate()
        self._index = index

    def undo(self) -> bool:
        if not self.can_undo:
            return False
        self._select_revision(self._index - 1)
        return True

    def redo(self) -> bool:
        if not self.can_redo:
            return False
        self._select_revision(self._index + 1)
        return True

    def close(self) -> None:
        self._password = None
        self._text_cache.invalidate()
        self._temp.cleanup()


def parse_page_range(spec: str, page_count: int) -> list[int]:
    """Parse human 1-indexed expressions like '1,3-5,9'."""
    result: list[int] = []
    seen: set[int] = set()
    if not spec.strip():
        raise PDFOperationError(tr("Indica le pagine da estrarre."))
    for group in spec.split(","):
        part = group.strip()
        try:
            if "-" in part:
                start_text, end_text = part.split("-", 1)
                start, end = int(start_text), int(end_text)
                if start > end:
                    raise ValueError(tr("intervallo invertito"))
                members = range(start, end + 1)
            else:
                members = [int(part)]
            for item in members:
                if not 1 <= item <= page_count or item in seen:
                    raise ValueError(tr("duplicato o fuori intervallo"))
                result.append(item - 1)
                seen.add(item)
        except ValueError as exc:
            raise PDFOperationError(tr("Intervallo di pagine non valido: '{0}'.", part)) from exc
    return result
