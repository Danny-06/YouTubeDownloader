"""Fuzz tests: random and broken input into everything that reads text or saved files. Nothing may crash; names
must stay valid; a broken queue file must not lose the readable videos, nor overwrite the file.

    .venv\\Scripts\\python.exe tests\\test_fuzz.py WORKDIR [--rounds N] [--seed N]
"""

import json
import os
import random
import string
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common as C  # noqa: E402

from ytdown import engine as E  # noqa: E402
from ytdown import names as N  # noqa: E402

need = C.need
PIECES = ["https://", "http://", "www.", "youtube.com", "youtu.be/", "x.com/", "twitter.com/", "instagram.com/",
          "/watch?v=", "&list=", "/status/", "/reel/", "/p/", "/shorts/", "#video-", "%", "%00", "?", "&", "=", ":",
          "[", "]", "@", "..", "/", "\\", " ", "\t", "\n", "\x00", "😀", "\u200d", "\ufe0f", "é", "ß", "中文", "١٢",
          "CON", "nul", ".", "-->", "1:02", "h", "m", "s", "0x", "ff", "nan", "inf", "-", "e", "\ud800", "\U0010ffff",
          ".m3u8", "<", ">", "|", "*", '"', "'"]


def rand_text(rng, n=None):
    n = rng.randint(0, 12) if n is None else n
    out = []
    for _ in range(n):
        r = rng.random()
        if r < 0.5:
            out.append(rng.choice(PIECES))
        elif r < 0.8:
            out.append("".join(rng.choice(string.printable) for _ in range(rng.randint(1, 8))))
        else:
            out.append("".join(chr(rng.randint(1, 0x2FFFF)) for _ in range(rng.randint(1, 4))))
    return "".join(out)


def text_inputs(rounds, seed):
    rng = random.Random(seed)
    for k in range(rounds):
        t = rand_text(rng)
        where = f"round {k}, input {t!r}"
        for fn in (E.classify_link, E.site_of, E.social_url, E.post_kind, E._read_key, E.is_stream_link,
                   E.split_part, E.clean_error, E.block_reason, E.parse_time, E.video_url, E.playlist_url):
            try:
                fn(t)
            except Exception as ex:
                raise C.Fail(f"{fn.__name__} crashed ({type(ex).__name__}: {ex}) on {where}")
        try:
            E.stream_title(t, rand_text(rng, 2))
        except Exception as ex:
            raise C.Fail(f"stream_title crashed ({ex}) on {where}")
        v = E.parse_time(t)
        need(v is None or (v >= 0 and v == v and v != float("inf")), f"parse_time gave {v!r} for {where}")
        for fn in (E.parse_key, E.parse_iv):
            try:
                out = fn(t)
                need(out == "" or all(c in "0123456789abcdef" for c in out), f"{fn.__name__} gave {out!r}")
            except ValueError:
                pass
            except Exception as ex:
                raise C.Fail(f"{fn.__name__} crashed ({type(ex).__name__}: {ex}) on {where}")
        try:
            name, problems = N.check(t, "fallback")
        except Exception as ex:
            raise C.Fail(f"names.check crashed ({ex}) on {where}")
        need(name and name == name.strip() and not name.endswith(".") and N.length(name) <= N.MAX_LEN,
             f"names.check gave {name!r} for {where}")
        need(not any(c in name for c in '<>:"/\\|?*') and not any(ord(c) < 32 for c in name),
             f"names.check kept a forbidden character in {name!r}")
        need(name.split(".")[0].upper().strip() not in N.RESERVED, f"names.check kept a reserved name {name!r}")
        try:
            name.encode("utf-16-le")
        except UnicodeEncodeError:
            raise C.Fail(f"names.check kept a lone surrogate in {name!r} (Windows can't save it)")
        try:
            E.social_title({"uploader": rand_text(rng, 2), "description": t}, rng.choice([None, 1, 3]),
                           rng.choice([None, 1, 5]))
        except Exception as ex:
            raise C.Fail(f"social_title crashed ({ex}) on {where}")
    return f"{rounds} inputs"


def chapters_and_subs(rounds, seed, workdir):
    rng = random.Random(seed + 1)
    for k in range(rounds):
        chapters = []
        for _ in range(rng.randint(0, 6)):
            c = {"title": rand_text(rng, 2) if rng.random() < 0.8 else None}
            c["start_time"] = rng.choice([None, 0, rng.uniform(-5, 5000), 1e9])
            if rng.random() < 0.7:
                c["end_time"] = rng.choice([None, rng.uniform(-5, 5000)])
            chapters.append(c)
        cut = E.Cut(rng.uniform(0, 100), rng.uniform(0, 200), rng.random() < 0.5)
        try:
            clipped = E.clip_chapters([dict(c) for c in chapters if c.get("start_time") is not None], cut,
                                      rng.choice([None, 300]))
        except Exception as ex:
            raise C.Fail(f"clip_chapters crashed ({ex}) on {chapters} {cut}")
        for c in clipped:
            need(c["start_time"] >= 0 and c["end_time"] <= cut.length + 1e-6, f"clip_chapters out of the cut {c}")
        for fmt, _ in E.CHAPTER_FORMATS:
            try:
                text = E.chapters_text(chapters, fmt, {"title": rand_text(rng, 2), "channel": rand_text(rng, 1),
                                                       "url": rand_text(rng, 1)}, rng.choice([None, 100]),
                                       rand_text(rng, 1) or None)
            except Exception as ex:
                raise C.Fail(f"chapters_text {fmt} crashed ({type(ex).__name__}: {ex}) on {chapters}")
            if fmt == "JSON":
                json.loads(text)
        if chapters and k % 10 == 0:  # the file itself is written whatever the titles hold
            folder = os.path.join(workdir, "chapters")
            os.makedirs(folder, exist_ok=True)
            try:
                path = E.write_chapters_file(folder, "c", rng.choice(E.CHAPTER_FORMATS)[0], chapters,
                                             {"title": rand_text(rng, 2)}, "u", 100, "a.mp3")
                os.remove(path)
            except Exception as ex:
                raise C.Fail(f"write_chapters_file crashed ({type(ex).__name__}: {ex}) on {chapters}")
        srt = "\n\n".join(f"{n}\n{rng.randint(0, 2):02d}:{rng.randint(0, 59):02d}:{rng.randint(0, 59):02d},"
                          f"{rng.randint(0, 999):03d} --> {rng.randint(0, 2):02d}:{rng.randint(0, 59):02d}:"
                          f"{rng.randint(0, 59):02d},{rng.randint(0, 999):03d}\n{rand_text(rng, 2)}"
                          for n in range(rng.randint(0, 8)))
        if rng.random() < 0.3:
            srt = rand_text(rng, 20)
        try:
            E.clip_srt(srt, rng.uniform(0, 100), rng.choice([None, rng.uniform(0, 9000)]))
        except Exception as ex:
            raise C.Fail(f"clip_srt crashed ({ex}) on {srt!r}")
    return f"{rounds} chapter lists"


# ---- saved files ------------------------------------------------------------------------------------------------
def _good_row(k):
    it = {"uid": f"uid{k:04d}", "url": f"https://www.youtube.com/watch?v=vid{k:08d}", "title": f"Video {k}",
          "channel": "Ch", "duration": 61, "video_id": f"vid{k:08d}", "filename": f"name {k}", "status": "",
          "error": "", "detail": "", "settings": dict(E.Settings().__dict__),
          "info": dict(E.VideoInfo(f"vid{k:08d}", "u", "t", "c", 61, [1080, 720], [[None, "Default"]]).__dict__),
          "cut": None, "stream": None}
    return it


def _use(it):
    """What the app does with a restored card: its settings must work everywhere they're used."""
    from ytdown.queue_store import to_dict

    s = it.settings
    E.final_ext(s)
    if s.mode != E.CHAPTERS_ONLY:
        E.build_options(s, "C:\\x", "media")
    E.wants_subs(s), E.wants_chapters(s), E.wants_cover(s), E.holds_thumb(s)
    E.pick_subtitles(s, ["en", "ja"])
    s.copy()
    json.dumps(to_dict(it))
    if it.cut is not None:
        it.cut.describe()
    if it.info is not None:
        E.fmt_duration(it.info.duration)
        _ = it.info.gif
        list(it.info.heights)


BAD_VALUES = [None, 0, -1, 1.5, "", "x", [], {}, [1, 2], {"a": 1}, True, "💥", float("nan"), 10 ** 30, "\x00"]


def queue_rows(rounds, seed):
    """Rows of queue.json with wrong types and odd values: from_dict either refuses the row or gives a card the app
    can use."""
    from ytdown.queue_store import from_dict

    rng = random.Random(seed + 2)
    refused = 0
    for k in range(rounds):
        row = _good_row(k)
        for _ in range(rng.randint(1, 4)):
            target = row
            key = rng.choice(list(row))
            if key in ("settings", "info", "cut") and isinstance(row[key], dict) and rng.random() < 0.7:
                target = row[key]
                key = rng.choice(list(target) or ["x"])
            target[key] = rng.choice(BAD_VALUES)
        if rng.random() < 0.2:
            row["cut"] = {"start": rng.choice(BAD_VALUES + [5]), "end": rng.choice(BAD_VALUES + [3]),
                          "exact": rng.choice(BAD_VALUES)}
        try:
            it = from_dict(row)
        except Exception:
            refused += 1
            continue
        try:
            _use(it)
        except Exception as ex:
            raise C.Fail(f"a card restored from a broken row crashes when used ({type(ex).__name__}: {ex}); "
                         f"row {C.dump(row)[:600]}")
    return f"{rounds} rows, {refused} refused"


def queue_files(workdir):
    """Whole queue.json files: broken ones are set aside (not overwritten), readable rows kept."""
    from ytdown.queue_store import QueueStore

    good = {"version": 1, "items": [_good_row(1), _good_row(2)]}
    text = json.dumps(good)
    cases = {
        "cut off": text[:len(text) // 2],
        "empty": "",
        "nul bytes": "\x00" * 100,
        "not json": "hello",
        "list": "[1, 2, 3]",
        "items is a dict": json.dumps({"items": {"a": 1}}),
        "items is null": json.dumps({"items": None}),
        "no items": json.dumps({"version": 1}),
        "one bad row": json.dumps({"version": 1, "items": [_good_row(1), "garbage", {"url": None}, _good_row(2)]}),
        "BOM": "\ufeff" + text,
        "future version": json.dumps({"version": 99, "items": [_good_row(1), _good_row(2)], "new_field": [1]}),
        "duplicate uids": json.dumps({"items": [_good_row(1), _good_row(1), _good_row(2)]}),
        "huge": json.dumps({"items": [_good_row(k) for k in range(3000)]}),
    }
    want_items = {"one bad row": 2, "BOM": 2, "future version": 2, "duplicate uids": 2, "huge": 3000}
    for label, content in cases.items():
        folder = C.fresh(os.path.join(workdir, "store", label.replace(" ", "_")))
        path = os.path.join(folder, "queue.json")
        with open(path, "w", encoding="utf-8", newline="") as f:
            f.write(content)
        store = QueueStore(folder)
        try:
            items = store.load()
        except Exception as ex:
            raise C.Fail(f"queue.json '{label}': load crashed ({type(ex).__name__}: {ex})")
        finally:
            store.release()
        n = want_items.get(label, 0)
        need(len(items) == n, f"queue.json '{label}': {len(items)} videos restored, want {n}")
        if n == 0 and content.strip():
            need(os.path.exists(path + ".bad") or os.path.exists(path),
                 f"queue.json '{label}': the unreadable file is gone (should be kept as .bad)")
        for it in items:
            _use(it)
    # a second window while the first owns the queue: starts empty, its own file, picked up next time
    folder = C.fresh(os.path.join(workdir, "store", "two_windows"))
    first = QueueStore(folder)
    second = QueueStore(folder)
    need(first.owner and not second.owner, "two windows: both own the queue")
    from ytdown.queue_store import from_dict

    second.save([from_dict(_good_row(5))])
    first.release()
    second.release()
    third = QueueStore(folder)
    try:
        got = third.load()
    finally:
        third.release()
    need(len(got) == 1, f"two windows: the second window's video wasn't picked up ({len(got)})")
    # a read-only queue file: saving fails without crashing, says False
    folder = C.fresh(os.path.join(workdir, "store", "readonly"))
    store = QueueStore(folder)
    ok1 = store.save([from_dict(_good_row(1))])
    path = os.path.join(folder, "queue.json")
    os.chmod(path, 0o444)
    try:
        ok2 = store.save([from_dict(_good_row(1)), from_dict(_good_row(2))])
    finally:
        os.chmod(path, 0o666)
        store.release()
    need(ok1 and ok2 is False, f"read-only queue.json: save said {ok1}, {ok2}")
    return f"{len(cases)} files"


def settings_files(workdir):
    """settings.json read the way the app does: broken files give the defaults, wrong types don't crash."""
    from ytdown import ui

    cases = {
        "cut off": '{"outdir": "C:\\\\x", "defaults": {"mode": "Audio o',
        "empty": "", "list": "[]", "string": '"x"', "null": "null", "BOM": '\ufeff{"dark": false}',
        "wrong types": json.dumps({"defaults": {"mode": 5, "quality": 720, "subs_prefs": "en", "tags": "yes",
                                                "audio_format": None, "cover": [], "chapters_file": 3},
                                   "site_defaults": {"x": "bad", "instagram": {"quality": None}},
                                   "defaults_site": [], "outdir": 12, "dark": "no", "log_height": "big",
                                   "preview_volume": "loud", "logins": "x", "x_bird": {}, "preview_loop": None}),
        "unknown values": json.dumps({"defaults": {"mode": "Hologram", "video_format": "AVI", "quality": "9999p",
                                                   "audio_format": "WMA", "subs_format": "SUB",
                                                   "chapters_format": "PDF", "cover": "Round"}}),
    }
    for label, content in cases.items():
        path = os.path.join(workdir, "settings_" + label.replace(" ", "_") + ".json")
        with open(path, "w", encoding="utf-8", newline="") as f:
            f.write(content)
        old = ui.SETTINGS_FILE
        ui.SETTINGS_FILE = path
        try:
            data = ui.load_settings()
        finally:
            ui.SETTINGS_FILE = old
        need(isinstance(data, dict), f"settings.json '{label}': load_settings gave {type(data).__name__}")
        if label == "BOM":
            need(data.get("dark") is False, "settings.json with a BOM: its settings were lost")
        try:
            st = ui.settings_from(data)
        except Exception as ex:
            raise C.Fail(f"settings.json '{label}': reading the settings crashed ({type(ex).__name__}: {ex})")
        for s in st["site_defaults"].values():
            need(s.mode in E.MODES and s.video_format in E.VIDEO_FORMATS and s.audio_format in E.AUDIO_FORMATS,
                 f"settings.json '{label}': kept an unknown choice {s}")
            E.build_options(s, "C:\\x", "media") if s.mode != E.CHAPTERS_ONLY else None
    return f"{len(cases)} files"


def main():
    args = sys.argv[1:]
    rounds, seed = 3000, 1234
    if "--rounds" in args:
        rounds = int(args[args.index("--rounds") + 1])
    if "--seed" in args:
        seed = int(args[args.index("--seed") + 1])
    workdir = args[0] if args and not args[0].startswith("--") else os.path.join(os.environ.get("TEMP", "."),
                                                                                    "ytd_fuzz")
    r = C.Results(workdir, "fuzz")
    r.case("text inputs", text_inputs, rounds, seed)
    r.case("chapters and subtitles", chapters_and_subs, rounds // 3, seed, workdir)
    r.case("queue rows", queue_rows, rounds, seed)
    r.case("queue files", queue_files, workdir)
    r.case("settings files", settings_files, workdir)
    r.finish()


if __name__ == "__main__":
    main()
