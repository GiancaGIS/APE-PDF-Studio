"""List without decoding. Only the editor worker decodes a selected attachment."""
from __future__ import annotations

import ntpath
from pathlib import PureWindowsPath
import re
import unicodedata

from ..errors import PDFOperationError
from ..localization import tr
from ..security.policy import MAX_STREAM_BYTES

MAX_ATTACHMENTS = 1000
EXTRACTABLE = {".txt": "/text/plain", ".pdf": "/application/pdf", ".png": "/image/png",
               ".jpg": "/image/jpeg", ".jpeg": "/image/jpeg"}


def extraction_suffix(name):
    """Return an allowed extension only for an unambiguous, portable basename."""
    if (not isinstance(name, str) or name != display_name(name) or name.startswith(".")
            or any(c in name for c in '/\\:<>"|?*�') or ".." in name
            or unicodedata.normalize("NFKC", name) != name):
        return None
    path = PureWindowsPath(name)
    reserved = ntpath.isreserved(name) if hasattr(ntpath, "isreserved") else path.is_reserved()
    if reserved:
        return None
    suffix = path.suffix.lower()
    if suffix not in EXTRACTABLE or path.stem.endswith(" "):
        return None
    # Do not let a second extension disguise a launcher, script or archive.
    if any(part.strip().lower() in {
        "exe", "com", "bat", "cmd", "dll", "msi", "msp", "scr", "hta", "ps1", "vbs",
        "js", "jse", "wsf", "jar", "sh", "py", "lnk", "url", "desktop", "app", "dmg",
        "html", "htm", "svg", "zip", "rar", "7z", "iso", "docm", "xlsm", "pptm",
    } for part in path.stem.split(".")[1:]):
        return None
    return suffix


def blocked_extraction():
    return PDFOperationError(tr("Estrazione bloccata. Nome, formato o contenuto dell’allegato non consentito."))


def display_name(value):
    if not isinstance(value, str):
        return "—"
    return "".join("�" if unicodedata.category(c).startswith("C") else c
                   for c in value[:255]).strip() or "—"


def validate_name(name):
    if (type(name) is not str or name in ("", ".", "..") or display_name(name) != name
            or any(c in name for c in "/\\:")):
        raise PDFOperationError(tr("Nome dell’allegato non valido."))


def size_error():
    return PDFOperationError(tr("Seleziona un file fino a 32 MiB."))


def _invalid():
    return PDFOperationError(tr("La struttura degli allegati è danneggiata o troppo complessa."))


def _entries(root):
    """Read the entire bounded name tree, including nested Kids and duplicate names."""
    from pypdf.generic import ArrayObject, DictionaryObject

    if "/Names" not in root:
        return []
    names = root["/Names"]
    if not isinstance(names, DictionaryObject):
        raise _invalid()
    if "/EmbeddedFiles" not in names:
        return []
    stack = [names["/EmbeddedFiles"]]
    seen = set()
    entries = []
    while stack:
        node = stack.pop().get_object()
        if not isinstance(node, DictionaryObject) or id(node) in seen or len(seen) >= 4096:
            raise _invalid()
        seen.add(id(node))
        if "/Kids" in node:
            kids = node["/Kids"]
            if "/Names" in node or not isinstance(kids, ArrayObject) or len(kids) + len(stack) > 4096:
                raise _invalid()
            stack.extend(reversed(kids))
            continue
        if "/Names" not in node:
            raise _invalid()
        pairs = node["/Names"]
        if not isinstance(pairs, ArrayObject) or len(pairs) % 2 or len(entries) + len(pairs)//2 > MAX_ATTACHMENTS:
            raise _invalid()
        entries.extend(zip(pairs[::2], pairs[1::2]))
    return entries


def _index(reader):
    """Group all supported references to one filespec into a single selectable row."""
    from pypdf.generic import ArrayObject, DictionaryObject, StreamObject

    pairs = _entries(reader.root_object)
    rows = {}
    references = []

    def register(ref, label=None):
        spec = ref.get_object()
        if not isinstance(spec, DictionaryObject) or "/EF" not in spec:
            raise _invalid()
        key = id(spec)
        if key not in rows:
            if len(rows) >= MAX_ATTACHMENTS:
                raise _invalid()
            ef = spec["/EF"]
            stream = next((ef[k] for k in ("/UF", "/F", "/DOS", "/Mac", "/Unix") if k in ef), None)
            if not isinstance(stream, StreamObject):
                raise _invalid()
            name = next((spec[k] for k in ("/UF", "/F") if k in spec), label)
            rows[key] = (name, stream, spec)
        return key

    for name, ref in pairs:
        register(ref, name)
    remaining = 100_000
    for parent in (reader.root_object, *reader.pages):
        for field in ("/AF", "/Annots"):
            if field not in parent:
                continue
            items = parent[field]
            if not isinstance(items, ArrayObject) or len(items) > remaining:
                raise _invalid()
            remaining -= len(items)
            for i, item in enumerate(items):
                obj = item.get_object()
                if not isinstance(obj, DictionaryObject):
                    continue
                if field == "/Annots":
                    # A separate popup can link back to its parent annotation
                    # and would otherwise keep the entire file reachable.
                    if obj.get("/Subtype") == "/Popup" and "/Parent" in obj:
                        obj = obj["/Parent"]
                    if (not isinstance(obj, DictionaryObject)
                            or obj.get("/Subtype") != "/FileAttachment" or "/FS" not in obj):
                        continue
                    obj = obj["/FS"]
                if isinstance(obj, DictionaryObject) and "/EF" in obj:
                    references.append((parent, field, i, register(obj)))
    return pairs, rows, references


def list_files(reader):
    return [(display_name(name), len(stream._data)) for name, stream, _ in _index(reader)[1].values()]


def _validate_payload(data, suffix):
    if not isinstance(data, bytes) or not 0 < len(data) <= MAX_STREAM_BYTES:
        raise blocked_extraction()
    if suffix == ".txt":
        text = data.decode("utf-8-sig")
        prefix = text.lstrip()[:64].lower()
        if (re.search(r"[\x00-\x08\x0b\x0e-\x1f\x7f]", text)
                or prefix.startswith(("mz", "#!", "%pdf-", "@echo", "[internetshortcut]", "[desktop entry]",
                                      "<script", "<html", "<!doctype", "<svg", "<?xml", "powershell ", "pwsh "))):
            raise blocked_extraction()
    elif suffix == ".pdf":
        from io import BytesIO
        from pypdf import PdfReader
        from ..security.policy import inspect_reader
        if not data.startswith(b"%PDF-") or not data.rstrip().endswith(b"%%EOF"):
            raise blocked_extraction()
        with PdfReader(BytesIO(data), strict=True) as pdf:
            if pdf.is_encrypted or inspect_reader(pdf):
                raise blocked_extraction()
    elif suffix in (".png", ".jpg", ".jpeg"):
        from ..editing.image_signature import MAX_IMAGE_PIXELS, image_size
        if suffix == ".png":
            if not data.startswith(b"\x89PNG\r\n\x1a\n") or not data.endswith(b"\0\0\0\0IEND\xae\x42\x60\x82"):
                raise blocked_extraction()
        elif not data.startswith(b"\xff\xd8\xff") or not data.endswith(b"\xff\xd9"):
            raise blocked_extraction()
        width, height = image_size(data)
        if not (0 < width <= 8192 and 0 < height <= 8192 and width * height <= MAX_IMAGE_PIXELS):
            raise blocked_extraction()
    else:
        raise blocked_extraction()


def extract_file(reader, index, artifact, expected_suffix):
    """Decode only this entry, never follow external file references or use a PDF-supplied path."""
    from pypdf.generic import ArrayObject
    rows = _index(reader)[1]
    if type(index) is not int or not 0 <= index < len(rows):
        raise _invalid()
    name, stream, spec = list(rows.values())[index]
    suffix = extraction_suffix(name)
    if (not suffix or suffix != expected_suffix or "/F" in stream or "/FS" in spec
            or any(extraction_suffix(spec[k]) != suffix for k in ("/UF", "/F", "/DOS", "/Mac", "/Unix") if k in spec)):
        raise blocked_extraction()
    try:
        if "/Subtype" in stream:
            mime = str(stream["/Subtype"]).lower().split(";", 1)[0].strip()
            if mime not in (EXTRACTABLE[suffix], "/application/octet-stream"):
                raise blocked_extraction()
        filters = stream["/Filter"] if "/Filter" in stream else ArrayObject()
        filters = filters if isinstance(filters, ArrayObject) else [filters]
        if len(filters) > 4 or any(f not in ("/FlateDecode", "/ASCII85Decode", "/ASCIIHexDecode",
                                             "/RunLengthDecode", "/LZWDecode") for f in filters):
            raise blocked_extraction()
        data = stream.get_data()
        if "/Params" in stream and "/Size" in stream["/Params"]:
            declared = stream["/Params"]["/Size"]
            if not isinstance(declared, int) or declared != len(data):
                raise blocked_extraction()
        _validate_payload(data, suffix)
    except Exception as exc:
        raise blocked_extraction() from exc
    with artifact.open("xb") as output:
        output.write(data)
    return len(data)


def _set_pairs(root, pairs):
    from pypdf.generic import ArrayObject, DictionaryObject, NameObject

    names = root["/Names"]
    if pairs:
        names[NameObject("/EmbeddedFiles")] = DictionaryObject({
            NameObject("/Names"): ArrayObject(item for pair in pairs for item in pair)
        })
    else:
        del names["/EmbeddedFiles"]
        if not names:
            del root["/Names"]


def add_file(writer, reader, snapshot, name):
    from pypdf.generic import NameObject, TextStringObject, DictionaryObject, NumberObject

    validate_name(name)
    pairs, rows, _ = _index(reader)
    if len(rows) >= MAX_ATTACHMENTS or len(pairs) >= MAX_ATTACHMENTS:
        raise _invalid()
    if any(n.casefold() == name.casefold() for n, *_ in [*pairs, *rows.values()] if isinstance(n, str)):
        raise PDFOperationError(tr("Esiste già un allegato con questo nome."))
    with snapshot.open("rb") as source:
        data = source.read(MAX_STREAM_BYTES + 1)
    if len(data) > MAX_STREAM_BYTES:
        raise size_error()
    if pairs:
        _set_pairs(reader.root_object, pairs)
    writer.clone_document_from_reader(reader)
    writer.pdf_header = max(writer.pdf_header, "%PDF-1.7")
    spec = writer.add_attachment(name, data).pdf_object
    spec[NameObject("/UF")] = TextStringObject(name)
    spec["/EF"]["/F"][NameObject("/Params")] = DictionaryObject({NameObject("/Size"): NumberObject(len(data))})


def remove_file(writer, reader, index):
    pairs, rows, refs = _index(reader)
    if type(index) is not int or not 0 <= index < len(rows):
        raise _invalid()
    key = list(rows)[index]
    kept = [(name, ref) for name, ref in pairs if id(ref.get_object()) != key]
    if len(kept) != len(pairs):
        _set_pairs(reader.root_object, kept)
    removed = set()
    for parent, field, i, target in reversed(refs):
        if target != key:
            continue
        items = parent[field]
        marker = (id(items), i)
        if marker not in removed:
            removed.add(marker)
            del items[i]
        if not items and field == "/AF":
            del parent[field]
    # Clone only after unlinking. Otherwise the writer serializes orphan streams too.
    writer.clone_document_from_reader(reader)
