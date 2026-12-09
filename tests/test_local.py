"""Every download choice, run for real against a local web server (no YouTube, no network): made-up video info
points yt-dlp at test files, so the whole path runs (format choice, download, merge, cut, convert, subtitles,
chapters, tags, cover, final name). Each result is checked with ffmpeg.

    .venv\\Scripts\\python.exe tests\\test_local.py WORKDIR [--quick] [--cpu]

--quick  one quality per format (about a third of the cases)
--cpu    also run the re-encoding cases with the graphics card encoders hidden (a PC without NVIDIA)
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common as C  # noqa: E402

from ytdown import engine as E  # noqa: E402

need = C.need
L = C.LENGTH


def close(a, b, tol, what):
    need(a is not None and abs(a - b) <= tol, f"{what}: {a} (want {b} ± {tol})")


def clean_folder(out, keep):
    """Only the expected files are left: no work folder, no .part / .tmp / .ytdl files."""
    left = [f for f in C.files_in(out) if f not in keep]
    need(not left, f"left in the save folder: {left}")


class Ctx:
    def __init__(self, workdir, base):
        self.workdir, self.base, self.n = workdir, base, 0

    def run(self, s, *, formats="youtube", cut=None, name="Song", title=None, chapters=True, subs=("en", "ja"),
            thumb="thumb.jpg", out=None):
        self.n += 1
        kw = {"formats": formats, "chapters": chapters, "subs": subs, "thumb": thumb}
        if title:
            kw["title"] = title
        url, raw = C.fake_video(self.base, **kw)
        out = out or C.fresh(os.path.join(self.workdir, "out", f"{self.n:03d}"))
        path = E.download(url, s, out, name, key=f"k{self.n}", cut=cut)
        return path, out, raw


VIDEO_EXT = {"MP4 · H.264": "mp4", "MP4 · Best": "mp4", "MKV · Best": "mkv", "WebM · VP9/AV1": "webm"}


def video_case(ctx, mode, vf, quality):
    s = E.Settings(mode=mode, video_format=vf, quality=quality)
    path, out, _raw = ctx.run(s)
    p = C.probe(path)
    need(path.endswith("." + VIDEO_EXT[vf]), f"extension {path}")
    need(len(p["video"]) == 1, f"video streams {p['video']}")
    want_h = 360 if quality == "360p" else 720
    need(p["h"] == want_h, f"height {p['h']} (want {want_h})")
    if vf == "MP4 · H.264":
        need(p["video"][0] == "h264", f"codec {p['video']}")
    if vf == "WebM · VP9/AV1":
        need(p["video"][0] in ("vp9", "av1"), f"codec {p['video']}")
    if mode == "Video + audio":
        need(len(p["audio"]) == 1, f"audio streams {p['audio']}")
        if vf == "WebM · VP9/AV1":
            need(p["audio"][0] in ("opus", "vorbis"), f"webm audio {p['audio']}")
    else:
        need(not p["audio"], f"Video only has sound: {p['audio']}")
    close(p["duration"], L, 0.3, "duration")
    need(len(p["chapters"]) == 3, f"chapters {p['chapters']}")
    need([c[2] for c in p["chapters"]] == ["Intro", "Middle part", "End"], f"chapter titles {p['chapters']}")
    need("title" in p["tags"], f"no title tag: {p['tags']}")
    clean_folder(out, {os.path.basename(path)})
    return f"{p['video'][0]} {p['w']}x{p['h']} {'+'.join(p['audio'])}"


AUDIO_CODEC = {"MP3": "mp3", "M4A": "aac", "Opus": "opus", "WAV": "pcm_s16le", "FLAC": "flac"}


def audio_case(ctx, af, quality, cover):
    s = E.Settings(mode="Audio only", audio_format=af, audio_quality=quality, cover=cover)
    path, out, _raw = ctx.run(s)
    p = C.probe(path)
    need(path.endswith("." + af.lower()), f"extension {path}")
    need(p["audio"] == [AUDIO_CODEC[af]], f"audio {p['audio']}")
    need(not p["video"], f"audio file has a picture stream {p['video']}")
    close(p["duration"], L, 0.15, "duration")
    has_cover = af not in E.NO_COVER_FORMATS and cover != "Off"
    if af != "Opus":  # (ffmpeg doesn't list an Ogg's cover as a stream)
        need(p["cover"] == has_cover, f"cover {p['cover']} (want {has_cover})")
    if has_cover and cover == "Square" and p.get("cover_size"):
        w, h = p["cover_size"]
        need(w == h, f"square cover is {w}x{h}")
    if has_cover and cover == "Full frame" and p.get("cover_size"):
        w, h = p["cover_size"]
        need(abs(w / h - 16 / 9) < 0.02, f"16:9 cover is {w}x{h}")
    if af in ("MP3", "M4A", "FLAC"):
        need(len(p["chapters"]) == 3, f"chapters {p['chapters']}")
    if af != "WAV":
        need(any(k in p["tags"] for k in ("title", "TITLE")), f"no title tag: {sorted(p['tags'])}")
    clean_folder(out, {os.path.basename(path)})
    return f"{p['audio'][0]} cover={p['cover']} chapters={len(p['chapters'])}"


def chapters_only(ctx, fmt):
    s = E.Settings(mode=E.CHAPTERS_ONLY, chapters_format=fmt)
    path, out, _raw = ctx.run(s)
    need(path.endswith("." + E.CHAPTER_EXT[fmt]), f"extension {path}")
    with open(path, encoding="utf-8") as f:
        text = f.read()
    for t in ("Intro", "Middle part", "End"):
        need(t in text, f"{t} missing from {fmt}: {text[:200]}")
    clean_folder(out, {os.path.basename(path)})
    # a cut keeps only its chapters
    path2, _o, _r = ctx.run(s, cut=E.Cut(4.5, 11), out=out)
    with open(path2, encoding="utf-8") as f:
        text2 = f.read()
    need("Intro" not in text2 and "End" in text2, f"cut chapters {fmt}: {text2[:200]}")
    # a video without chapters says so
    try:
        ctx.run(s, chapters=False)
        raise C.Fail("Chapters only on a video without chapters made a file")
    except RuntimeError as ex:
        need("no chapters" in str(ex), f"error: {ex}")


def chapters_file(ctx, fmt):
    s = E.Settings(mode="Audio only", audio_format="MP3", chapters_file=fmt)
    path, out, _raw = ctx.run(s)
    side = os.path.splitext(path)[0] + "." + E.CHAPTER_EXT[fmt]
    need(os.path.isfile(side), f"no chapters file next to it: {C.files_in(out)}")
    if fmt == "CUE":
        with open(side, encoding="utf-8") as f:
            need(f'FILE "{os.path.basename(path)}"' in f.read(), "CUE points to another file")


def subtitles(ctx, vf, fmt, embed, files, cut):
    s = E.Settings(video_format=vf, subs_prefs=["ja", "en"], subs_embed=embed, subs_file=files, subs_format=fmt)
    path, out, _raw = ctx.run(s, cut=cut)
    p = C.probe(path)
    if embed:
        need(len(p["subs"]) == 2, f"embedded subtitles {p['subs']}")
        if vf.startswith("MP4"):
            need(set(p["subs"]) == {"mov_text"}, f"mp4 subtitle codec {p['subs']}")
        if vf.startswith("WebM"):
            need(set(p["subs"]) == {"webvtt"}, f"webm subtitle codec {p['subs']}")
    else:
        need(not p["subs"], f"subtitles embedded though off: {p['subs']}")
    base = os.path.splitext(path)[0]
    side = [f"{base}.{lang}.{fmt.lower()}" for lang in ("ja", "en")]
    for f in side:
        need(os.path.isfile(f) == files, f"subtitle file {os.path.basename(f)}: {C.files_in(out)}")
    if files:
        with open(side[1], encoding="utf-8-sig") as f:
            text = f.read()
        need("Hello from the test" in text and "Second line" in text, f"subtitle text: {text[:200]}")
        if cut is not None:
            need("Last line" not in text, f"a cut left a cue after its end: {text[:300]}")
    keep = {os.path.basename(path)} | ({os.path.basename(f) for f in side} if files else set())
    clean_folder(out, keep)


def cuts(ctx, mode, fmt, exact):
    s = (E.Settings(mode="Audio only", audio_format=fmt) if mode == "Audio only" else
         E.Settings(mode=mode, video_format=fmt))
    cut = E.Cut(2.5, 9.25, exact)
    path, out, _raw = ctx.run(s, cut=cut)
    p = C.probe(path)
    if mode == "Audio only" or exact:
        close(p["duration"], cut.length, 0.15, "cut length")
    else:  # a fast cut starts at the keyframe before (every 2 s in the samples)
        need(cut.length - 0.1 <= p["duration"] <= cut.length + 2.2, f"fast cut length {p['duration']}")
    if mode != "Audio only":
        need(p["video"], "the cut lost the picture")
        if mode == "Video + audio":
            need(p["audio"], "the cut lost the sound")
    if fmt not in E.NO_CHAPTER_FORMATS and fmt != "Opus":
        titles = [c[2] for c in p["chapters"]]
        need(titles == ["Intro", "Middle part", "End"], f"cut chapters {p['chapters']}")
        need(p["chapters"][0][0] < 0.05, f"first chapter starts at {p['chapters'][0][0]}")
    clean_folder(out, {os.path.basename(path)})
    return f"{p['duration']:.2f}s"


def webm_conversion(ctx, cut):
    """WebM wanted but the video is only in H.264: converted (AV1 on the graphics card, else VP9)."""
    s = E.Settings(video_format="WebM · VP9/AV1")
    path, out, _raw = ctx.run(s, formats="h264only", cut=E.Cut(1, 7) if cut else None)
    p = C.probe(path)
    need(path.endswith(".webm"), f"extension {path}")
    need(p["video"] and p["video"][0] in ("vp9", "av1"), f"codec {p['video']}")
    need(p["audio"] and p["audio"][0] in ("opus", "vorbis"), f"audio {p['audio']}")
    need(p["h"] == 720, f"height {p['h']}: it settled for a lower quality")
    close(p["duration"], 6 if cut else L, 0.3, "duration")
    clean_folder(out, {os.path.basename(path)})
    return p["video"][0]


def special(ctx):
    # Video only from a site with only combined streams: the sound is taken out
    path, out, _ = ctx.run(E.Settings(mode="Video only"), formats="combined")
    p = C.probe(path)
    need(p["video"] and not p["audio"], f"Video only from combined: {p['video']} {p['audio']}")
    # Audio only from a silent video: a clear error, nothing left behind
    try:
        ctx.run(E.Settings(mode="Audio only"), formats="silent")
        raise C.Fail("audio from a silent video made a file")
    except Exception as ex:
        need("no sound" in E.clean_error(ex) or "audio" in E.clean_error(ex).lower(), f"error: {E.clean_error(ex)}")
    # no tags when tags are off
    path, out, _ = ctx.run(E.Settings(mode="Audio only", audio_format="M4A", tags=False, chapters=False))
    p = C.probe(path)
    need("video_url" not in {k.lower() for k in p["tags"]}, f"tags written though off: {p['tags']}")
    need(not p["chapters"], "chapters written though off")
    # a title full of forbidden characters, and the same name twice: (2)
    s = E.Settings(mode="Audio only", audio_format="MP3")
    out = C.fresh(os.path.join(ctx.workdir, "out", "twice"))
    p1, _, _ = ctx.run(s, name=E.safe_filename('A: "B" / C? <D>'), out=out)
    p2, _, _ = ctx.run(s, name=E.safe_filename('A: "B" / C? <D>'), out=out)
    need(os.path.basename(p2) == os.path.splitext(os.path.basename(p1))[0] + " (2).mp3", f"second name {p2}")
    # an own picture as cover (audio) and in the video, and a broken own picture refused before downloading
    samples = os.path.join(ctx.workdir, "samples")
    path, _, _ = ctx.run(E.Settings(mode="Audio only", audio_format="MP3", thumb=os.path.join(samples, "tall.png")))
    need(C.probe(path)["cover"], "own picture not used as cover")
    path, _, _ = ctx.run(E.Settings(thumb=os.path.join(samples, "thumb.webp")))
    need(C.probe(path)["cover"], "own picture not put in the MP4")
    bad = os.path.join(ctx.workdir, "bad.jpg")
    with open(bad, "wb") as f:
        f.write(b"not a picture" * 10)
    out = C.fresh(os.path.join(ctx.workdir, "out", "badthumb"))
    try:
        ctx.run(E.Settings(thumb=bad), out=out)
        raise C.Fail("a broken own picture was accepted")
    except Exception:
        need(not C.files_in(out), f"a refused download left files: {C.files_in(out)}")
    # a webp YouTube thumbnail becomes a JPEG cover
    path, _, _ = ctx.run(E.Settings(mode="Audio only", audio_format="M4A"), thumb="thumb.webp")
    need(C.probe(path)["cover"], "webp thumbnail not used as cover")
    # no thumbnail at all: the audio is still saved
    path, _, _ = ctx.run(E.Settings(mode="Audio only", audio_format="MP3"), thumb=None)
    need(os.path.isfile(path), "no file without a thumbnail")


def main():
    args = sys.argv[1:]
    quick, cpu = "--quick" in args, "--cpu" in args
    workdir = next((a for a in args if not a.startswith("--")), os.path.join(os.environ.get("TEMP", "."),
                                                                                 "ytd_local"))
    r = C.Results(workdir, "local")
    samples = C.make_samples(os.path.join(workdir, "samples"))
    _srv, base, _faults = C.serve(samples)
    ctx = Ctx(workdir, base)
    qualities = ["Best"] if quick else ["Best", "720p", "360p"]
    for mode in ("Video + audio", "Video only"):
        for vf in E.VIDEO_FORMATS:
            for q in qualities:
                r.case(f"{mode} / {vf} / {q}", video_case, ctx, mode, vf, q)
    for af in E.AUDIO_FORMATS:
        for q in (["Best"] if quick or af in E.LOSSLESS else ["Best", "128 kbps"]):
            for cover, _label in E.COVER_STYLES:
                if quick and cover not in ("Square", "Off"):
                    continue
                r.case(f"Audio only / {af} / {q} / cover {cover}", audio_case, ctx, af, q, cover)
    for fmt, _label in E.CHAPTER_FORMATS:
        r.case(f"Chapters only / {fmt}", chapters_only, ctx, fmt)
        r.case(f"chapters file / {fmt}", chapters_file, ctx, fmt)
    for vf in E.VIDEO_FORMATS:
        for fmt, _label in E.SUBTITLE_FORMATS:
            for embed, files in ((True, False), (False, True), (True, True)):
                if quick and (fmt != "SRT" or not (embed and files)):
                    continue
                r.case(f"subtitles / {vf} / {fmt} / embed={embed} files={files}", subtitles, ctx, vf, fmt, embed,
                       files, None)
        r.case(f"subtitles / {vf} / cut", subtitles, ctx, vf, "SRT", True, True, E.Cut(0.5, 8))
    for exact in (True, False):
        for vf in E.VIDEO_FORMATS:
            r.case(f"cut / Video + audio / {vf} / exact={exact}", cuts, ctx, "Video + audio", vf, exact)
        r.case(f"cut / Video only / MKV / exact={exact}", cuts, ctx, "Video only", "MKV · Best", exact)
    for af in E.AUDIO_FORMATS:
        r.case(f"cut / Audio only / {af}", cuts, ctx, "Audio only", af, True)
    r.case("WebM from H.264", webm_conversion, ctx, False)
    r.case("WebM from H.264 / cut", webm_conversion, ctx, True)
    r.case("special cases", special, ctx)
    if cpu:  # the graphics card encoders hidden: the processor's are used
        E._hw_ok.update({"av1_nvenc": False, "h264_nvenc": False})
        r.case("CPU / WebM from H.264", webm_conversion, ctx, False)
        r.case("CPU / WebM from H.264 / cut", webm_conversion, ctx, True)
        for vf in E.VIDEO_FORMATS:
            r.case(f"CPU / cut / {vf}", cuts, ctx, "Video + audio", vf, True)
    left = C.wait_no_children()
    r.case("no ffmpeg left running", lambda: C.need(not left, f"left running: {left}"))
    r.finish()


if __name__ == "__main__":
    main()
