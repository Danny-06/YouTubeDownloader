"""Robustness: what happens around a download when things go wrong. All against the local test server.

    .venv\\Scripts\\python.exe tests\\test_robust.py WORKDIR [section,...]

Sections (all when none is given):
  net      the server drops the connection, answers 429/403/404/500, is slow, sends the wrong size, garbage or
           nothing; one subtitle language or the thumbnail failing; encrypted HLS streams with the key withheld, a
           wrong key, a Referer needed. Each: a clear error (or a correct file), nothing half-written under the final
           name, and the same download then works (Retry continues).
  cancel   cancelling while downloading, cutting, converting to WebM, adding subtitles, and before the download
           starts: no ffmpeg left running, no final file, and the same download then works and leaves the folder
           clean.
  folders  a save folder that's missing, a file, read-only, deep (long paths), with odd characters, deleted
           mid-download; a name already taken by a folder or a locked file.

Writes WORKDIR/robust.txt; exit code 1 when anything failed.
"""

import os
import shutil
import subprocess
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common as C  # noqa: E402

from ytdown import engine as E  # noqa: E402

need = C.need


class Ctx:
    def __init__(self, workdir, base, faults, samples):
        self.workdir, self.base, self.faults, self.samples, self.n = workdir, base, faults, samples, 0

    def out(self, label):
        self.n += 1
        return C.fresh(os.path.join(self.workdir, "out", f"{self.n:03d}-{label}"))


def finals(out):
    """Files in the save folder that look like finished downloads (not the hidden work folder)."""
    return [f for f in C.files_in(out) if not f.startswith(".ytdl-")]


def no_final(out, what):
    need(not finals(out), f"{what}: left in the save folder: {finals(out)}")


def good_file(path, length=C.LENGTH, audio=True):
    p = C.probe(path)
    need(p["video"] and (p["audio"] or not audio), f"bad result {p['video']} {p['audio']}")
    need(p["duration"] and abs(p["duration"] - length) < 0.4, f"duration {p['duration']} (want {length})")
    return p


def clean_after(out, path):
    left = [f for f in C.files_in(out) if f != os.path.basename(path)]
    need(not left, f"left after a good download: {left}")


# ---- net --------------------------------------------------------------------------------------------------------
def net_fault(ctx, target, mode, recovers_alone):
    """target: which file misbehaves; recovers_alone: yt-dlp's own retries should get it right."""
    out = ctx.out(f"{mode}")
    url, _raw = C.fake_video(ctx.base)
    ctx.faults.set(**{target.replace(".", "__"): mode})
    s = E.Settings()
    try:
        path = E.download(url, s, out, "Song", key="k")
        err = None
    except E.DownloadCancelled:
        raise
    except Exception as ex:
        err, path = ex, None
    ctx.faults.set()
    if err is None:
        need(recovers_alone or mode in ("slow", "wronglen"), f"{mode}: no error, yet the file was bad all along")
        good_file(path)
        clean_after(out, path)
        return "recovered by itself"
    need(not recovers_alone, f"{mode}: failed though it should recover: {E.clean_error(err)}")
    msg = E.clean_error(err)
    need(msg and msg != "Unknown error", f"{mode}: no readable error ({err!r})")
    no_final(out, mode)
    if mode == "429":
        need(E.block_reason(err), f"429 not taken as a block: {msg}")
    E.forget_read(url)
    C.fake_video(ctx.base, vid=url.split("=")[-1])  # (Retry reads the video again)
    path = E.download(url, s, out, "Song", key="k")  # Retry: same key, same work folder
    good_file(path)
    clean_after(out, path)
    return f"error: {msg[:70]}"


def net_subtitle_fails(ctx):
    out = ctx.out("subfail")
    url, _raw = C.fake_video(ctx.base)
    ctx.faults.set(ja__vtt="429")
    try:
        f = E.fetch(url, E.Settings(subs_prefs=["en", "ja"], subs_file=True), out, "k")
        path = E.finish(f, "Song")
    finally:
        ctx.faults.set()
    p = good_file(path)
    need(len(p["subs"]) == 1, f"the language that worked should be in the file: {p['subs']}")
    need(any("ja" in n for n in f.notes or []), f"no note about the failed language: {f.notes}")
    need(os.path.isfile(os.path.splitext(path)[0] + ".en.srt"), f"en.srt missing: {C.files_in(out)}")
    return "; ".join(f.notes)


def net_thumbnail_fails(ctx):
    for mode in ("404", "garbage", "empty"):
        out = ctx.out(f"thumb{mode}")
        url, _raw = C.fake_video(ctx.base)
        ctx.faults.set(thumb__jpg=mode)
        try:
            path = E.download(url, E.Settings(mode="Audio only", audio_format="MP3"), out, "Song", key="k")
        except Exception as ex:
            raise C.Fail(f"thumbnail {mode}: the audio wasn't saved ({E.clean_error(ex)})")
        finally:
            ctx.faults.set()
        p = C.probe(path)
        need(p["audio"] == ["mp3"], f"thumbnail {mode}: {p['audio']}")
        clean_after(out, path)


def hls_case(ctx, label, opts, faults, want_error):
    """The real read (yt-dlp's generic extractor on the local m3u8), then the download."""
    url = f"{ctx.base}/hls/index.m3u8?case={label}"  # (a different link each time: nothing kept from before)
    E.set_stream(url, opts)
    ctx.faults.set(**faults)
    out = ctx.out(f"hls-{label}")
    try:
        try:
            path = E.download(url, E.Settings(mode="Video + audio", video_format="MKV · Best"), out, "Stream",
                              key="k")
            err = None
        except Exception as ex:
            err, path = ex, None
    finally:
        ctx.faults.set()
    if want_error:
        need(err is not None, f"{label}: no error")
        msg = E.clean_error(err)
        need(want_error.lower() in msg.lower(), f"{label}: error '{msg}' (want '{want_error}')")
        no_final(out, label)
        return msg[:90]
    need(err is None, f"{label}: {err and E.clean_error(err)}")
    good_file(path)
    clean_after(out, path)
    return ""


def net_hls(ctx):
    key = C.make_hls(ctx.samples)
    rows = []
    rows.append(hls_case(ctx, "plain", {}, {}, None))
    rows.append(hls_case(ctx, "key-withheld", {}, {"hls/key__bin": "404"}, "encrypted"))
    rows.append(hls_case(ctx, "key-given", {"key": key}, {"hls/key__bin": "404"}, None))
    rows.append(hls_case(ctx, "wrong-key", {"key": "f" * 32}, {"hls/key__bin": "404"}, "key"))
    rows.append(hls_case(ctx, "referer-needed", {}, {"hls/index__m3u8": "needref"}, "Referer"))
    rows.append(hls_case(ctx, "referer-given", {"referer": "https://site.example/page"},
                         {"hls/index__m3u8": "needref"}, None))
    return " | ".join(r for r in rows if r)


# ---- cancel -----------------------------------------------------------------------------------------------------
def long_samples(ctx):
    """A 90 s video (and its sound) for the cancel tests: long enough to stop in the middle of each step."""
    folder = os.path.join(ctx.samples, "long")
    os.makedirs(folder, exist_ok=True)
    v, a = os.path.join(folder, "v.mp4"), os.path.join(folder, "a.m4a")
    if not os.path.isfile(v):
        C.ff("-f", "lavfi", "-i", "testsrc2=size=1920x1080:rate=30:duration=90", "-c:v", "libx264", "-preset",
             "ultrafast", "-crf", "34", "-g", "60", "-pix_fmt", "yuv420p", "-movflags", "+faststart", v)
    if not os.path.isfile(a):
        C.ff("-f", "lavfi", "-i", "sine=frequency=440:duration=90", "-c:a", "aac", a)
    return "long/v.mp4", "long/a.m4a"


def long_video(ctx):
    vname, aname = long_samples(ctx)
    url, raw = C.fake_video(ctx.base, duration=90, chapters=False)
    raw["formats"] = [
        {"format_id": "137", "url": f"{ctx.base}/{vname}", "ext": "mp4", "vcodec": "avc1.640028", "acodec": "none",
         "width": 1920, "height": 1080, "protocol": "http", "tbr": 3000},
        {"format_id": "140", "url": f"{ctx.base}/{aname}", "ext": "m4a", "vcodec": "none", "acodec": "mp4a.40.2",
         "protocol": "http", "tbr": 128}]
    return url


def cancel_case(ctx, label, s, cut, when, slow):
    """Cancel at `when`: 'download' (while the video downloads), 'process' (at the start of finish), or seconds
    after finish started; then download again with the same key."""
    url = long_video(ctx)
    out = ctx.out(f"cancel-{label}")
    flag = threading.Event()
    if slow:
        ctx.faults.set(**{"long/v__mp4": "slow"})

    def hook(d):
        if flag.is_set():
            raise E.DownloadCancelled("Cancelled")
        if when == "download" and d.get("status") == "downloading" and (d.get("downloaded_bytes") or 0) > 300000:
            flag.set()
    stage = "fetch"
    try:
        f = E.fetch(url, s, out, "k", progress_hook=hook, cut=cut, cancelled=flag.is_set)
        stage = "finish"
        if when == "process":
            flag.set()
        elif isinstance(when, (int, float)):
            threading.Timer(when, flag.set).start()
        E.finish(f, "Song", cut_progress=lambda *a: None, cancelled=flag.is_set)
        need(False, f"{label}: not cancelled (finished before the cancel)")
    except E.DownloadCancelled:
        pass
    finally:
        ctx.faults.set()
    left = C.wait_no_children()
    need(not left, f"{label}: ffmpeg still running after cancel: {left}")
    no_final(out, label)
    t = time.time()
    flag.clear()
    path = E.download(url, s, out, "Song", key="k", cut=cut)
    p = C.probe(path)
    want = cut.length if cut else 90
    need(p["duration"] and abs(p["duration"] - want) < 0.5, f"{label}: after cancel, duration {p['duration']}")
    need(p["video"], f"{label}: after cancel, no picture")
    clean_after(out, path)
    return f"stopped in {stage}, then done in {time.time() - t:.1f}s"


def cancel_before(ctx):
    """Cancelled while waiting for its turn to read: nothing created at all."""
    url = "https://www.youtube.com/watch?v=NEVERREAD01"
    out = ctx.out("cancel-before")
    try:
        E.fetch(url, E.Settings(), out, "k", cancelled=lambda: True)
        raise C.Fail("not cancelled")
    except E.DownloadCancelled:
        pass
    need(not C.files_in(out), f"cancel before the read left {C.files_in(out)}")


# ---- folders ----------------------------------------------------------------------------------------------------
def folder_missing(ctx):
    out = os.path.join(ctx.out("missing"), "does", "not", "exist")
    url, _ = C.fake_video(ctx.base)
    path = E.download(url, E.Settings(mode="Audio only"), out, "Song", key="k")
    need(os.path.isfile(path), "not saved into a new folder")


def folder_is_file(ctx):
    base = ctx.out("isfile")
    out = os.path.join(base, "file.txt")
    with open(out, "w") as f:
        f.write("x")
    url, _ = C.fake_video(ctx.base)
    try:
        E.download(url, E.Settings(mode="Audio only"), out, "Song", key="k")
        raise C.Fail("saved into a file")
    except (OSError, RuntimeError) as ex:
        need(E.clean_error(ex), "no message")
        return E.clean_error(ex)[:80]


def folder_read_only(ctx):
    out = ctx.out("readonly")
    who = "*S-1-1-0"  # Everyone
    r = subprocess.run(["icacls", out, "/deny", f"{who}:(OI)(CI)(W,AD,WD)"], capture_output=True, text=True)
    need(r.returncode == 0, f"icacls failed: {r.stdout} {r.stderr}")
    url, _ = C.fake_video(ctx.base)
    try:
        try:
            E.download(url, E.Settings(mode="Audio only"), out, "Song", key="k")
            raise C.Fail("saved into a read-only folder")
        except (OSError, RuntimeError, Exception) as ex:
            if isinstance(ex, C.Fail):
                raise
            msg = E.clean_error(ex)
            need(msg and msg != "Unknown error", f"no message: {ex!r}")
            return msg[:80]
    finally:
        subprocess.run(["icacls", out, "/remove:d", who], capture_output=True)


def folder_deep(ctx):
    """A folder as deep as the app lets you pick (names.MAX_FOLDER characters) and the longest name it allows."""
    from ytdown import names as N

    base = ctx.out("deep")
    out = base
    while N.length(out) < N.MAX_FOLDER - 12:
        out = os.path.join(out, "d" * min(40, N.MAX_FOLDER - N.length(out) - 2))
    os.makedirs(out, exist_ok=True)
    name = N.check("Ü" * 300, max_len=N.room(out))[0]
    rows = []
    for s in (E.Settings(), E.Settings(mode="Audio only", audio_format="MP3"),
              E.Settings(video_format="WebM · VP9/AV1", subs_prefs=["en"], subs_file=True),
              E.Settings(mode="Audio only", audio_format="FLAC", chapters_file="CUE")):
        url, _ = C.fake_video(ctx.base)
        path = E.download(url, s, out, name, key=f"key{len(rows)}abcdef", cut=E.Cut(1, 8))
        need(os.path.isfile(path), "not saved")
        rows.append(len(path))
    return f"folder {N.length(out)} chars, paths up to {max(rows)} chars"


def folder_odd_names(ctx):
    for label in ("spaces  and  dots. .", "ünïcödé 中文 😀", "semi;colon,comma'quote", "#hash%percent&amp"):
        out = os.path.join(ctx.out("odd"), label.rstrip(". ") or "x")
        url, _ = C.fake_video(ctx.base)
        path = E.download(url, E.Settings(subs_prefs=["en"], chapters_file="YouTube"), out, "Söng 😀", key="k",
                          cut=E.Cut(1, 6))
        good_file(path, 5)


def folder_deleted_midway(ctx):
    url = long_video(ctx)
    out = ctx.out("deleted")
    ctx.faults.set(**{"long/v__mp4": "slow"})
    done = threading.Event()

    def hook(d):
        if d.get("status") == "downloading" and (d.get("downloaded_bytes") or 0) > 300000 and not done.is_set():
            done.set()
            shutil.rmtree(out, ignore_errors=True)  # (Windows: files open for writing stay; the rest goes)
            ctx.faults.set()  # (the rest at full speed)
    try:
        E.download(url, E.Settings(), out, "Song", key="k", progress_hook=hook)
        err = None
    except Exception as ex:
        err = ex
    finally:
        ctx.faults.set()
    need(done.is_set(), "the folder wasn't deleted (download too fast?)")
    if err is not None:
        need(E.clean_error(err), "no message")
    left = C.wait_no_children()
    need(not left, f"ffmpeg still running: {left}")
    path = E.download(url, E.Settings(), out, "Song", key="k")  # and it works again
    good_file(path, 90)
    return f"error: {E.clean_error(err)[:70]}" if err else "finished anyway"


def name_taken(ctx):
    out = ctx.out("taken")
    os.makedirs(os.path.join(out, "Song.mp3"))  # a folder with the file's name
    locked = os.path.join(out, "Song (2).mp3")
    with open(locked, "wb") as f:
        f.write(b"x")
    import msvcrt

    h = open(locked, "rb")
    msvcrt.locking(h.fileno(), msvcrt.LK_NBLCK, 1)
    try:
        url, _ = C.fake_video(ctx.base)
        path = E.download(url, E.Settings(mode="Audio only", audio_format="MP3"), out, "Song", key="k")
    finally:
        h.close()
    need(os.path.basename(path) == "Song (3).mp3", f"saved as {os.path.basename(path)}")


SECTIONS = ("net", "cancel", "folders")


def main():
    args = sys.argv[1:]
    workdir = next((a for a in args if not a.startswith("--") and "," not in a and a not in SECTIONS),
                   os.path.join(os.environ.get("TEMP", "."), "ytd_robust"))
    chosen = [s for a in args for s in a.split(",") if s in SECTIONS] or list(SECTIONS)
    r = C.Results(workdir, "robust")
    samples = C.make_samples(os.path.join(workdir, "samples"))
    _srv, base, faults = C.serve(samples)
    ctx = Ctx(workdir, base, faults, samples)
    if "net" in chosen:
        for target in ("v720.mp4", "a.m4a"):
            r.case(f"net / {target} drops once", net_fault, ctx, target, "drop1", True)
            for mode in ("drop", "429", "403", "404", "500", "garbage", "empty", "wronglen"):
                r.case(f"net / {target} {mode}", net_fault, ctx, target, mode, False)
        r.case("net / a.m4a slow", net_fault, ctx, "a.m4a", "slow", True)
        r.case("net / one subtitle language fails", net_subtitle_fails, ctx)
        r.case("net / thumbnail fails", net_thumbnail_fails, ctx)
        r.case("net / HLS streams", net_hls, ctx)
    if "cancel" in chosen:
        r.case("cancel / before the read", cancel_before, ctx)
        r.case("cancel / while downloading", cancel_case, ctx, "download", E.Settings(), None, "download", True)
        r.case("cancel / before processing", cancel_case, ctx, "process", E.Settings(), E.Cut(5, 60), "process",
               False)
        r.case("cancel / while cutting", cancel_case, ctx, "cutting", E.Settings(), E.Cut(5, 85), 0.8, False)
        E._hw_ok.update({"av1_nvenc": False, "h264_nvenc": False})  # (the processor's encoders: slow enough)
        r.case("cancel / while cutting (CPU)", cancel_case, ctx, "cutting-cpu", E.Settings(), E.Cut(5, 85), 1.0,
               False)
        r.case("cancel / while converting to WebM (CPU)", cancel_case, ctx, "webm",
               E.Settings(video_format="WebM · VP9/AV1"), None, 1.5, False)
        E._hw_ok.clear()
    if "folders" in chosen:
        r.case("folders / missing", folder_missing, ctx)
        r.case("folders / a file", folder_is_file, ctx)
        r.case("folders / read-only", folder_read_only, ctx)
        r.case("folders / deep", folder_deep, ctx)
        r.case("folders / odd names", folder_odd_names, ctx)
        r.case("folders / deleted mid-download", folder_deleted_midway, ctx)
        r.case("folders / name taken", name_taken, ctx)
    left = C.wait_no_children()
    r.case("no ffmpeg left running", lambda: C.need(not left, f"left running: {left}"))
    r.finish()


if __name__ == "__main__":
    main()
