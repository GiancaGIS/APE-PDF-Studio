"""Literal PDF search. Keep an index back to the unmodified page text."""
import heapq
import unicodedata

OPTIONS = {"case", "whole", "accents", "spaces", "hyphens", "multiple", "notes", "fields", "bookmarks"}
DEFAULTS = {"spaces": True, "hyphens": True}
MAX_RESULTS = 5000
MAX_RECTS = 20000


def normalize(text, options):
    output, positions = [], []
    i = 0
    while i < len(text):
        char = text[i]
        if options.get("hyphens"):
            if char == "\u00ad":
                i += 1
                continue
            if char in "-\u2010" and i and text[i-1].isalpha():
                j = i + 1
                while j < len(text) and text[j].isspace():
                    j += 1
                if j < len(text) and text[j].isalpha() and any(c in "\r\n" for c in text[i+1:j]):
                    i = j
                    continue
        if options.get("spaces") and char.isspace():
            char = "" if output and output[-1] == " " else " "
        if not options.get("case"):
            char = char.casefold()
        # Expand typographic ligatures even in case-sensitive searches.
        elif "\ufb00" <= char <= "\ufb06":
            char = unicodedata.normalize("NFKD", char)
        for part in unicodedata.normalize("NFD", char):
            if options.get("accents") and unicodedata.category(part) == "Mn":
                continue
            output.append(part)
            positions.append(i)
        i += 1
    return "".join(output), positions


def terms(query, options):
    if not isinstance(query, str) or len(query) > 4096 or not isinstance(options, dict) or any(
            key not in OPTIONS or type(value) is not bool for key, value in options.items()):
        raise ValueError("Invalid search options")
    parts = query.split(";") if options.get("multiple") else [query]
    if len(parts) > 12:
        raise ValueError("Too many search terms")
    return sorted({normalize(part.strip(), options)[0] for part in parts} - {""}, key=len, reverse=True)


def _occurrences(text, needle):
    offset = 0
    while (hit := text.find(needle, offset)) >= 0:
        yield hit, -len(needle)
        offset = hit + 1


def _word(char):
    return char.isalnum() or char == "_" or unicodedata.category(char).startswith("M")


def matches(text, needles, options):
    value, positions = normalize(text, options)
    consumed = 0
    for hit, negative_length in heapq.merge(*(_occurrences(value, word) for word in needles)):
        stop = hit - negative_length
        start = positions[hit]
        if start < consumed:
            continue
        if options.get("whole") and ((hit and _word(value[hit-1])) or
                                     (stop < len(value) and _word(value[stop]))):
            continue
        # A partial match must not turn an accented letter into its base letter.
        if stop < len(value) and unicodedata.category(value[stop]) == "Mn":
            continue
        end = positions[stop-1] + 1
        while end < len(text) and unicodedata.category(text[end]) == "Mn":
            end += 1
        consumed = end
        yield start, end
