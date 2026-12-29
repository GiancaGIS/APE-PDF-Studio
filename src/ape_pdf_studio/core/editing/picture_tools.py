"""Static pictures and stamp artwork. All decoding is restricted to the PDF worker."""
import math

from pypdf import PdfReader
from pypdf.generic import ContentStream, DictionaryObject, FloatObject, NameObject

from ..errors import PDFOperationError
from .image_signature import MAX_IMAGE_BYTES, MAX_IMAGE_PIXELS, image_size
from ..localization import tr
from ..documents.page_coordinates import displayed_size, from_pdf
from ..security.pdf_runtime import open_static_pdf


def invalid():
    return PDFOperationError(tr("Immagine non valida o non modificabile."))


def images_pdf(root, count):
    import pymupdf
    if type(count) is not int or not 1 <= count <= 100:
        raise invalid()
    pixels = 0
    with open_static_pdf() as document:
        for index in range(count):
            with (root / f"{index}.image").open("rb") as stream:
                data = stream.read(MAX_IMAGE_BYTES + 1)
            if not 0 < len(data) <= MAX_IMAGE_BYTES:
                raise invalid()
            w, h = image_size(data)
            pixels += w * h
            if (not 0 < min(w,h) <= max(w,h) <= 8192 or w*h > MAX_IMAGE_PIXELS
                    or max(w,h) > 100*min(w,h) or pixels > 64*1024*1024):
                raise invalid()
            pixmap = pymupdf.Pixmap(data)
            if (pixmap.width, pixmap.height) != (w, h):
                raise invalid()
            del pixmap
            width, height = (842, 595) if w > h else (595, 842)
            page = document.new_page(width=width, height=height)
            page.insert_image(page.rect, stream=data, keep_proportion=True)
        document.save(str(root / "images.pdf"), deflate=True)


def stamp(text, rgb, asset, raster):
    import pymupdf
    if (type(text) is not str or not text.strip() or len(text) > 60 or not text.isprintable()
            or type(rgb) is not list or len(rgb) != 3 or any(type(c) is not int or not 0 <= c <= 255 for c in rgb)):
        raise invalid()
    color = tuple(c/255 for c in rgb)
    font = pymupdf.Font("hebo")
    if any(not font.has_glyph(ord(c)) for c in text):
        font = pymupdf.Font("cjk")
    size = min(36, 880 / max(1, font.text_length(text, fontsize=1)))
    width = math.ceil(font.text_length(text, fontsize=size)) + 36
    height = math.ceil((font.ascender - font.descender) * size) + 18
    with open_static_pdf() as doc:
        page = doc.new_page(width=width, height=height)
        page.draw_rect((3, 3, width-3, height-3), color=color, width=3)
        label = pymupdf.TextWriter(page.rect)
        label.append((18, 9 + font.ascender * size), text, font=font, fontsize=size)
        label.write_text(page, color=color)
        doc.save(str(asset), deflate=True)
        pix = page.get_pixmap(matrix=pymupdf.Matrix(2, 2), alpha=True)
        raster.write_bytes(pix.samples)
        return {"width": pix.width, "height": pix.height}


def _objects(page, owner):
    """Locate individual Do operators, including repeated uses of a shared image."""
    import pymupdf
    if "/Contents" not in page or "/Resources" not in page or "/XObject" not in page["/Resources"]:
        return None, []
    objects = page["/Resources"]["/XObject"]
    stream = ContentStream(page["/Contents"], owner)
    x, y = from_pdf(page, 0, 0)
    a, b = from_pdf(page, 1, 0)
    c, d = from_pdf(page, 0, 1)
    screen = pymupdf.Matrix(a-x, b-y, c-x, d-y, x, y)
    matrix = pymupdf.Matrix(1, 1)
    stack, rows = [], []
    for index, (args, op) in enumerate(stream.operations):
        if index > 500000 or len(stack) > 256:
            raise invalid()
        if op == b"q":
            stack.append(matrix)
        elif op == b"Q":
            if not stack:
                raise invalid()
            matrix = stack.pop()
        elif op == b"cm":
            if len(args) != 6 or any(not math.isfinite(float(v)) for v in args):
                raise invalid()
            matrix = pymupdf.Matrix(*map(float, args)) * matrix
        elif op == b"Do" and len(args) == 1 and args[0] in objects:
            obj = objects[args[0]]
            if obj.get("/Subtype") != "/Image" or obj.get("/ImageMask") == True:
                continue
            transform = matrix * screen
            bounds = pymupdf.Rect(0, 0, 1, 1) * transform
            if (not all(math.isfinite(v) and abs(v) <= 1e7 for v in bounds) or bounds.is_empty
                    or abs(transform.a * transform.d - transform.b * transform.c) < 1e-5):
                continue
            rows.append((index, tuple(bounds), transform))
            if len(rows) > 1000:
                raise invalid()
    return stream, rows


def pictures(reader, page):
    if type(page) is not int or not 0 <= page < len(reader.pages):
        raise invalid()
    return [rect for _, rect, _ in _objects(reader.pages[page], reader)[1]]


def edit_picture(writer, reader, page_index, index, rect, angle, asset):
    import pymupdf
    if (type(page_index) is not int or not 0 <= page_index < len(reader.pages) or
            type(angle) is not int or angle not in (0, 90, 180, 270)):
        raise invalid()
    writer.clone_document_from_reader(reader)
    page = writer.pages[page_index]
    stream, rows = _objects(page, writer)
    if type(index) is not int or not 0 <= index < len(rows):
        raise invalid()
    pos, bounds, original = rows[index]
    updates = []
    if rect is not None:
        w, h = displayed_size(page)
        if (type(rect) is not list or len(rect) != 4 or
                any(type(v) not in (float,int) or not math.isfinite(v) for v in rect)
                or not 0 <= rect[0] < rect[2] <= w+.01 or not 0 <= rect[1] < rect[3] <= h+.01):
            raise invalid()
        args, op = stream.operations[pos]
        if asset is not None:
            # Give the replacement its own resource name, leaving other uses intact.
            resources = DictionaryObject(page["/Resources"])
            objects = DictionaryObject(resources["/XObject"])
            name = NameObject("/APE" + asset.stem.split(".")[0])
            if name in objects:
                raise invalid()
            with PdfReader(asset) as picture:
                source = picture.pages[0]["/Resources"]["/XObject"]
                key = next(iter(source))
                objects[name] = source.raw_get(key).clone(writer)
            resources[NameObject("/XObject")] = objects
            page[NameObject("/Resources")] = resources
            args = [name]
        before = pymupdf.Rect(bounds)
        after = pymupdf.Rect(rect)
        change = pymupdf.Matrix(1, 0, 0, 1, -before.x0, -before.y0) * pymupdf.Matrix(angle)
        rotated = before * change
        change *= pymupdf.Matrix(1, 0, 0, 1, -rotated.x0, -rotated.y0)
        change *= pymupdf.Matrix(after.width/rotated.width, after.height/rotated.height)
        change *= pymupdf.Matrix(1, 0, 0, 1, after.x0, after.y0)
        transform = original * change * ~original
        if not all(math.isfinite(v) and abs(v) <= 1e7 for v in transform):
            raise invalid()
        updates = [([], b"q"), ([FloatObject(v) for v in transform], b"cm"), (args, op), ([], b"Q")]
    operations = stream.operations
    operations[pos:pos+1] = updates
    stream.operations = operations
    # A content stream can be shared by multiple pages. Leave its original
    # indirect reference intact and attach the edit to this page only.
    page[NameObject("/Contents")] = writer._add_object(stream)
