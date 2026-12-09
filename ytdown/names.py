"""File name rules: make a name valid on Windows and unique, and say what was changed and why.

check(raw) cleans one name. plan(items, outdir) decides the final name of every queued video at once,
so duplicates inside the queue and files already in the save folder are both caught before downloading.
"""

import os

MAX_LEN = 180  # characters for the name itself (before the extension)
MAX_PATH = 250  # stay under Windows' classic 260-character path limit
MAX_FOLDER = 190  # leaves room for a short name, and for the hidden folder with the parts being downloaded

# Characters Windows forbids, replaced by look-alikes so "Title: Part 1" still reads naturally.
LOOKALIKE = {":": "：", "?": "？", '"': "＂", "*": "＊", "<": "＜", ">": "＞", "|": "｜", "/": "⧸", "\\": "⧹"}
RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}


def _unsaveable(c):
    """Control characters, and half of a broken emoji (a lone surrogate: titles can have them, files can't)."""
    return ord(c) < 32 or 0xD800 <= ord(c) <= 0xDFFF


def _quote(chars):
    shown = [repr(c)[1:-1] if c.isprintable() and not _unsaveable(c) else "control characters" for c in chars]
    shown = list(dict.fromkeys(shown))
    return ", ".join(f"'{c}'" if c != "control characters" else c for c in shown)


def length(text):
    """Length as Windows counts it: emoji and rare characters are two."""
    return len(text.encode("utf-16-le", "surrogatepass")) // 2


def shorten(text, limit):
    """The start of text that fits, without cutting a character in two."""
    n = 0
    for k, c in enumerate(text):
        n += 2 if ord(c) > 0xFFFF else 1
        if n > limit:
            return text[:k].rstrip("\u200d\ufe0f. ")  # nor leave a loose emoji joiner
    return text


def room(outdir):
    """How long a name may be in this folder."""
    return max(10, min(MAX_LEN, MAX_PATH - length(outdir) - 12))


def folder_too_long(outdir):
    return length(outdir) > MAX_FOLDER


def check(raw, fallback="video", max_len=MAX_LEN):
    """Return (clean_name, [problems]); problems are short sentences, empty when raw was already fine."""
    problems = []
    name = raw
    if not name.strip():
        return fallback, ["The name is empty, so the video title will be used"]
    if name != name.strip():
        name = name.strip()
    bad = [c for c in name if c in LOOKALIKE or _unsaveable(c)]
    if bad:
        name = "".join(LOOKALIKE.get(c, "") if (c in LOOKALIKE or _unsaveable(c)) else c for c in name)
        problems.append(f"{_quote(bad)} can't be used in file names and will be replaced")
        name = name.strip()  # (what was taken out may have been between spaces and the edge)
    if name.rstrip(". ") != name:
        name = name.rstrip(". ")
        problems.append("A name can't end with a dot or a space; it will be removed")
    if not name:
        return fallback, problems + ["Nothing is left of the name, so the video title will be used"]
    first, dot, rest = name.partition(".")
    if first.upper().strip() in RESERVED:  # (CON.txt is CON too: the '_' goes before the first dot)
        name = first + "_" + dot + rest
        problems.append(f"'{raw.strip()}' is a reserved name in Windows; '_' will be added")
    if length(name) > max_len:
        name = shorten(name, max_len)
        problems.append(f"The name is too long and will be cut to {max_len} characters")
    return name, problems


def clean(raw, fallback="video"):
    return check(raw, fallback)[0]


def folder_files(outdir):
    try:
        return {f.lower() for f in os.listdir(outdir)}
    except OSError:
        return set()


class Plan:
    """Outcome for one video: the name it will really get and why it differs from what was typed."""

    __slots__ = ("final", "ext", "problems")

    def __init__(self, final, ext, problems):
        self.final, self.ext, self.problems = final, ext, problems

    @property
    def ok(self):
        return not self.problems

    def message(self):
        return "; ".join(self.problems)


def plan(entries, outdir, files=None):
    """entries: [(key, typed_name, title, ext)] or [(key, typed_name, title, ext, also)] in queue order, also being
    the endings of files saved next to it with the same name (["en.srt"]: name.en.srt). Returns {key: Plan}.

    Earlier videos keep their name; a later one with the same name and extension (ignoring case, as
    Windows does) or one whose file is already in the folder gets ' (2)', ' (3)'… like Explorer does.
    """
    files = folder_files(outdir) if files is None else files
    limit = room(outdir)
    taken = set()
    out = {}
    for key, typed, title, ext, *also in entries:
        ends = [ext] + list(also[0] if also else [])
        fallback = check(title or "video", max_len=limit)[0]
        name, problems = check(typed, fallback, limit)
        base, n = name, 2
        exists = False
        dup = False
        while True:
            fname = f"{base}.{ext}".lower()
            if any(f"{base}.{e}".lower() in files for e in ends):
                exists = True
            elif fname in taken:
                dup = True
            else:
                break
            base = f"{name} ({n})"
            n += 1
        if exists:
            problems.append(f"A file with this name is already in the save folder; it will be saved as "
                            f"'{base}.{ext}'")
        elif dup:
            problems.append(f"Another video in the queue has the same name; this one will be saved as "
                            f"'{base}.{ext}'")
        taken.add(f"{base}.{ext}".lower())
        out[key] = Plan(base, ext, problems)
    return out


__all__ = ["check", "clean", "plan", "Plan", "folder_files", "room", "length", "folder_too_long", "MAX_LEN"]
