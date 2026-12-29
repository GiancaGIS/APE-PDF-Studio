"""Text and optional document objects searched only inside the PDF worker."""
from collections import defaultdict, OrderedDict
import time

from ..documents.search import DEFAULTS, MAX_RECTS, MAX_RESULTS, matches, terms


def _objects(renderer, document, options):
    enabled = tuple(key for key in ("notes", "fields", "bookmarks") if options.get(key))
    if not enabled:
        return {}
    if getattr(document, "_search_keys", None) == enabled:
        return document._search_objects
    objects = defaultdict(list)
    size = count = 0

    def add(page, kind, value, rect=None):
        nonlocal size, count
        if not value or type(page) is not int or not 0 <= page < document.pageCount():
            return
        size += len(value)
        count += 1
        if size > 2000000 or count > 10000 or len(value) > 250000:
            raise ValueError("Search object budget exceeded")
        bounds = []
        if rect:
            x, y, right, bottom = rect
            bounds.append((x, y, right-x, bottom-y))
        objects[page].append((kind, value, bounds))

    if "notes" in enabled:
        for page, notes in renderer.editor.notes().items():
            for note in notes:
                add(page, "notes", note["text"], note["rect"])
    if "fields" in enabled:
        for field in renderer.editor.interactions()[1]:
            if field.kind == "text" and field.flags & (1 << 13):  # Password
                continue
            value = field.value if isinstance(field.value, str) else " ".join(field.value)
            for page, rect in field.widgets:
                add(page, "fields", value, rect)
    if "bookmarks" in enabled:
        pending = list(renderer.call("qt_info", [renderer.editor.path])["bookmarks"])
        while pending:
            row = pending.pop()
            add(row["page"], "bookmarks", row["title"])
            pending.extend(row["children"])
    document._search_keys = enabled
    document._search_objects = objects
    return objects


def _page_text(renderer, document, page):
    if not hasattr(document, "_search_text"):
        document._search_text = OrderedDict()
        document._search_size = 0
    cache = document._search_text
    if page not in cache:
        cache[page] = renderer.text(document, page)
        document._search_size += len(cache[page])
        while document._search_size > 2000000:
            document._search_size -= len(cache.popitem(last=False)[1])
    cache.move_to_end(page)
    return cache[page]


def search(renderer, document, args):
    deadline = time.monotonic() + 10
    if len(args) == 2:
        pages, options, limit = range(document.pageCount()), DEFAULTS, MAX_RESULTS
    else:
        pages, options, limit = args[2:]
        if (not isinstance(pages, list) or not 1 <= len(pages) <= 8 or
                any(type(i) is not int or not 0 <= i < document.pageCount() for i in pages) or
                len(set(pages)) != len(pages) or type(limit) is not int or not 1 <= limit <= MAX_RESULTS):
            raise ValueError("Invalid search batch")
    needles = terms(args[1], options)
    rows, empty = [], []
    response = dict(results=rows, empty=empty, truncated=True)
    objects = _objects(renderer, document, options) if needles else {}
    remaining = MAX_RECTS
    for page in pages:
        text = _page_text(renderer, document, page)
        if not text.strip():
            empty.append(page)
        utf16 = None
        for kind, content, bounds in [("text", text, [])] + objects.get(page, []):
            for start, end in matches(content, needles, options):
                if len(rows) >= limit or time.monotonic() > deadline:
                    return response
                if kind == "text":
                    if utf16 is None:
                        utf16 = renderer.offsets(text)
                    selection = document.getSelectionAtIndex(page, utf16[start], utf16[end]-utf16[start])
                    sx, sy = document._ape_scales[page]
                    bounds = [(r.x()*sx, r.y()*sy, r.width()*sx, r.height()*sy)
                              for r in (polygon.boundingRect() for polygon in selection.bounds())]
                remaining -= len(bounds)
                if remaining < 0 or len(bounds) > 10000:
                    return response
                rows.append(dict(page=page, rectangles=bounds, kind=kind, match=content[start:min(end,start+160)],
                                 before=content[max(0,start-50):start], after=content[end:end+80]))
        if time.monotonic() > deadline:
            return response
    response["truncated"] = False
    return response
