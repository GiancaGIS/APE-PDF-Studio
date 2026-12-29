"""Batch page edits, bookmarks and numbering in the document worker."""
import io

from pypdf import PdfReader
from pypdf.generic import ArrayObject, NameObject

from ..errors import PDFOperationError
from ..localization import tr
from ..documents.metadata import valid_xml_text
from ..documents.page_coordinates import displayed_size, to_pdf
from ..security.pdf_runtime import open_static_pdf
from ..security.policy import MAX_PAGES


def selection(pages, count):
    if (not isinstance(pages, list) or not 1 <= len(pages) <= count
            or any(type(i) is not int or not 0 <= i < count for i in pages)
            or len(set(pages)) != len(pages)):
        raise PDFOperationError(tr("Selezione di pagine non valida."))
    return sorted(pages)


def organize(writer, reader, action, pages, position):
    count = len(reader.pages)
    picked = selection(pages, count)
    selected = set(picked)
    if type(position) is not int or not 0 <= position <= count:
        raise PDFOperationError(tr("Selezione di pagine non valida."))
    if action == "delete":
        if len(picked) == count:
            raise PDFOperationError(tr("Non puoi eliminare l'ultima pagina."))
        writer.append(reader, pages=[i for i in range(count) if i not in selected])
        return
    writer.clone_document_from_reader(reader)
    if action in ("left", "right"):
        for i in picked:
            writer.pages[i].rotate(90 if action == "right" else -90)
    elif action == "duplicate":
        if count + len(picked) > MAX_PAGES:
            raise PDFOperationError(tr("Selezione di pagine non valida."))
        writer.merge(position, reader, pages=picked, import_outline=False)
    elif action == "move":
        # clone_document_from_reader produces a flat /Kids array. Reuse the
        # original page references so that links, fields and outlines follow.
        target = position - sum(i < position for i in picked)
        order = [i for i in range(count) if i not in selected]
        order[target:target] = picked
        reordered = [writer.pages[i] for i in order]
        writer.root_object["/Pages"][NameObject("/Kids")] = ArrayObject(
            page.indirect_reference for page in reordered)
        writer.flattened_pages = reordered
    else:
        raise PDFOperationError(tr("Selezione di pagine non valida."))


def import_pages(writer, reader, incoming, pages, position):
    with PdfReader(incoming) as other:
        if other.is_encrypted:
            raise PDFOperationError(tr("Non è possibile inserire un PDF protetto."))
        chosen = selection(pages if pages is not None else list(range(len(other.pages))), len(other.pages))
        if (type(position) is not int or not 0 <= position <= len(reader.pages)
                or len(reader.pages) + len(chosen) > MAX_PAGES):
            raise PDFOperationError(tr("Selezione di pagine non valida."))
        writer.clone_document_from_reader(reader)
        writer.merge(position, other, pages=chosen)


def bookmarks(writer, reader, rows):
    if not isinstance(rows, list) or len(rows) > 10000:
        raise PDFOperationError(tr("Segnalibri non validi."))
    writer.clone_document_from_reader(reader)
    writer.root_object.pop("/Outlines", None)
    parents = [None]
    for row in rows:
        if not isinstance(row, tuple) or len(row) != 3:
            raise PDFOperationError(tr("Segnalibri non validi."))
        depth, title, page = row
        if (type(depth) is not int or not 0 <= depth < len(parents) or depth >= 64
                or type(title) is not str or not title.strip() or len(title) > 4096
                or not valid_xml_text(title) or type(page) is not int or not 0 <= page < len(reader.pages)):
            raise PDFOperationError(tr("Segnalibri non validi."))
        node = writer.add_outline_item(title=title, page_number=page, parent=parents[depth])
        parents[depth+1:] = [node]


def number_pages(writer, reader, start, placement, total, size):
    if (type(start) is not int or not 0 <= start <= 999999 or type(placement) is not int
            or not 0 <= placement <= 5 or type(total) is not bool or type(size) is not int or not 6 <= size <= 48):
        raise PDFOperationError(tr("Numerazione non valida."))
    import pymupdf
    writer.clone_document_from_reader(reader)
    with open_static_pdf() as doc:
        for i, original in enumerate(reader.pages):
            w, h = displayed_size(original)
            label = str(start + i)
            if total:
                label += f" / {start + len(reader.pages) - 1}"
            length = pymupdf.get_text_length(label, fontsize=size)
            if w < length + 24 or h < 2 * size + 24:
                raise PDFOperationError(tr("Numerazione non valida."))
            page = doc.new_page(width=w, height=h)
            x = (12, (w-length)/2, w-length-12)[placement % 3]
            page.insert_text((x, h-16 if placement < 3 else size+12), label, fontsize=size)
        data = doc.tobytes()
    with PdfReader(io.BytesIO(data)) as overlay:
        for page, stamp in zip(writer.pages, overlay.pages, strict=True):
            h = displayed_size(page)[1]
            x, y = to_pdf(page, 0, h)
            a, b = to_pdf(page, 1, h)
            c, d = to_pdf(page, 0, h-1)
            page.merge_transformed_page(stamp, (a-x, b-y, c-x, d-y, x, y))
