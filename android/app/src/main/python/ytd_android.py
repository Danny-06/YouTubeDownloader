"""The Android app's side of the shared Python core (step 0 of docs/ANDROID_PLAN.md: the trial).

setup() puts ffmpeg, ffprobe and QuickJS where the core finds them and yt-dlp on the path; check() says what works;
download() runs one download with the desktop app's own engine and reports progress lines to the screen.
"""

import os
import shutil
import sys
import time
import zipfile

_ready = None


def setup(files_dir, native_dir, cache_dir, extra_zip):
    """files_dir: the app's files folder; native_dir: where Android unpacked the native libraries (the only folder
    programs may run from). Returns a short report of the steps and their times."""
    global _ready
    t0 = time.perf_counter()
    report = []
    tools = os.path.join(files_dir, "tools")
    os.makedirs(tools, exist_ok=True)
    # yt-dlp looks for "ffmpeg" and "ffprobe" side by side: links named so, to the unpacked programs
    for name, lib in (("ffmpeg", "libffmpeg.so"), ("ffprobe", "libffprobe.so"), ("qjs", "libqjs.so")):
        link = os.path.join(tools, name)
        target = os.path.join(native_dir, lib)
        if os.path.islink(link) and os.readlink(link) == target:
            continue
        if os.path.lexists(link):
            os.remove(link)
        os.symlink(target, link)
    # ffmpeg's own libraries come as a zip (libffmpeg.zip.so): unpacked once per app version
    libs = os.path.join(files_dir, "ffmpeg")
    packed = os.path.join(native_dir, "libffmpeg.zip.so")
    stamp = os.path.join(libs, ".from")
    # (the install folder is new with every install or update; "2" = unpacked with links)
    mark = f"3:{native_dir}:{os.path.getsize(packed)}"
    def stamped():
        with open(stamp) as f:
            return f.read() == mark
    if not (os.path.isfile(stamp) and stamped()):
        shutil.rmtree(libs, ignore_errors=True)
        _unzip_with_links(packed, libs)
        _unzip_with_links(extra_zip, libs)  # the four libraries ffmpeg's zip lacks (build.gradle.kts)
        with open(stamp, "w") as f:
            f.write(mark)
        report.append(f"ffmpeg libraries unpacked ({time.perf_counter() - t0:.1f} s)")
    # (native_dir for libc++_shared.so, which the app ships beside the programs)
    os.environ["LD_LIBRARY_PATH"] = os.path.join(libs, "usr", "lib") + ":" + native_dir
    os.environ["YTD_FFMPEG"] = os.path.join(tools, "ffmpeg")
    os.environ["YTD_QUICKJS"] = os.path.join(tools, "qjs")
    os.environ.setdefault("TMPDIR", cache_dir)
    # yt-dlp: the same separate zip as on Windows; Menu > Update yt-dlp gets a newer one without updating the app
    zip_path = pick_ytdlp(files_dir, report)
    if zip_path not in sys.path:
        sys.path.insert(0, zip_path)
    t1 = time.perf_counter()
    from ytdown import engine  # noqa: F401  (imports yt-dlp)
    import yt_dlp

    report.append(f"core + yt-dlp {yt_dlp.version.__version__} imported in {time.perf_counter() - t1:.1f} s")
    _ready = True
    return "\n".join(report)


UPDATED = "yt-dlp-updated.zip"  # what Menu > Update yt-dlp got (a finished download waits as .new for the next start)


def zip_version(path):
    """The version a yt-dlp zip says it is ("" when it can't be read)."""
    import re

    try:
        with zipfile.ZipFile(path) as z:
            text = z.read("yt_dlp/version.py").decode("utf-8", "replace")
    except (OSError, KeyError, zipfile.BadZipFile):
        return ""
    m = re.search(r"""^__version__\s*=\s*['"]([^'"]+)""", text, re.M)
    return m.group(1) if m else ""


def pick_ytdlp(files_dir, report=None):
    """The yt-dlp zip to use: the app's own (yt-dlp.zip, copied from the app at each app update) or the one Update
    yt-dlp got, whichever is newer. An updated one that the app has caught up with is deleted, so an app update
    never goes back to an older yt-dlp and an old update never hides a newer app's."""
    from ytdown import ytdlp_loader as L

    own = os.path.join(files_dir, "yt-dlp.zip")
    updated = os.path.join(files_dir, UPDATED)
    new = updated + ".new"
    if os.path.isfile(new):
        if L.is_valid(new):
            os.replace(new, updated)
        else:
            os.remove(new)
    if os.path.isfile(updated):
        mine, theirs = zip_version(own), zip_version(updated)
        if L.is_valid(updated) and L.version_key(theirs) > L.version_key(mine):
            return updated
        os.remove(updated)
        if report is not None:
            report.append(f"updated yt-dlp {theirs or '?'} removed: the app's own {mine} is as new")
    return own


def _unzip_with_links(packed, dest):
    """Like extractall, but entries stored as symbolic links (libavdevice.so.61 -> libavdevice.so) become links:
    extractall writes them as small text files holding the target, which the linker can't load."""
    with zipfile.ZipFile(packed) as z:
        for info in z.infolist():
            path = os.path.join(dest, info.filename)
            if not os.path.realpath(path).startswith(os.path.realpath(dest) + os.sep):
                continue  # (never outside the folder)
            if info.is_dir():
                os.makedirs(path, exist_ok=True)
                continue
            os.makedirs(os.path.dirname(path), exist_ok=True)
            if (info.external_attr >> 16) & 0o170000 == 0o120000:
                os.symlink(z.read(info).decode(), path)
            else:
                with z.open(info) as src, open(path, "wb") as out:
                    shutil.copyfileobj(src, out)


def check():
    """ffmpeg and QuickJS run? One line each."""
    import subprocess
    out = []
    for name, args in (("ffmpeg", ["-hide_banner", "-version"]), ("qjs", ["--help"])):
        exe = os.path.join(os.path.dirname(os.environ["YTD_FFMPEG"]), name)
        t = time.perf_counter()
        try:
            p = subprocess.run([exe] + args, capture_output=True, text=True, timeout=20)
            first = (p.stdout or p.stderr).strip().splitlines()[:1]
            out.append(f"{name}: exit {p.returncode} in {time.perf_counter() - t:.2f} s: {first[0][:70] if first else ''}")
        except Exception as ex:
            out.append(f"{name}: FAILED {type(ex).__name__}: {ex}")
    return "\n".join(out)


def download(url, kind, outdir, say):
    """kind: "video" (1080p MP4 H.264, as the desktop's default) or "mp3". say: a Kotlin object whose line(text)
    gets progress lines. Returns the saved file's path."""
    say = getattr(say, "line", say)
    from ytdown import engine as E
    from ytdown.names import clean

    t0 = time.perf_counter()
    info = E.fetch_video(url)
    say(f"Read in {time.perf_counter() - t0:.1f} s: {info.title} ({info.duration:.0f} s, "
        f"qualities {', '.join(str(h) for h in info.heights[:6]) or 'none'})")
    if kind == "video":
        s = E.Settings(mode="Video + audio", quality="1080p", video_format="MP4 · H.264")
    else:
        s = E.Settings(mode="Audio only", audio_format="MP3")
    last = [0.0]

    def hook(d):
        now = time.perf_counter()
        if d.get("status") == "downloading" and now - last[0] > 0.7:
            last[0] = now
            done, total = d.get("downloaded_bytes") or 0, d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            speed = d.get("speed") or 0
            say(f"{done / 1e6:.1f} of {total / 1e6:.1f} MB · {speed / 1e6:.1f} MB/s" if total else
                f"{done / 1e6:.1f} MB")
        elif d.get("status") == "finished":
            say(f"Stream done: {os.path.basename(d.get('filename') or '')}")

    def pp(d):
        if d.get("status") == "started":
            say(f"Processing: {d.get('postprocessor')}")
    os.makedirs(outdir, exist_ok=True)
    t1 = time.perf_counter()
    path = E.download(url, s, outdir, clean(info.title), key=f"trial{int(time.time())}", progress_hook=hook,
                      pp_hook=pp)
    say(f"Saved in {time.perf_counter() - t1:.1f} s: {os.path.basename(path)} ({os.path.getsize(path) / 1e6:.1f} MB)")
    return path


def profile_read(url, say):
    """Where reading a link spends its time: the slowest calls, and the time spent waiting on QuickJS."""
    import cProfile
    import io
    import pstats
    from ytdown import engine as E
    say = getattr(say, "line", say)
    prof = cProfile.Profile()
    t = time.perf_counter()
    prof.runcall(E.fetch_video, url)
    say(f"Read in {time.perf_counter() - t:.1f} s")
    out = io.StringIO()
    st = pstats.Stats(prof, stream=out)
    st.sort_stats("tottime").print_stats(14)
    for line in out.getvalue().splitlines():
        if line.strip() and ("{" in line or "/" in line or "ncalls" in line):
            say(line.strip()[:150])


def compare_js(url, say):
    """The core's own read (QuickJS only if YouTube holds formats back), then one forced to use QuickJS: qualities
    listed, how many formats, the time, and whether the first read looked for QuickJS at all."""
    from ytdown import engine as E
    say = getattr(say, "line", say)
    plain, lookup = E.base_options, E.js_runtime
    looked = []

    def spy():
        looked.append(1)
        return lookup()
    for label, forced in (("app's read", False), ("forced QuickJS", True)):
        E.base_options = (lambda js=False: plain(True)) if forced else plain
        E.js_runtime = spy
        looked.clear()
        E.forget_read(url)  # (the core keeps reads for a while: each pass must really read)
        t = time.perf_counter()
        try:
            raw = E.read_raw(url)
            info = E.video_info(raw, url)
            fmts = raw.get("formats") or []
            video = [f for f in fmts if f.get("vcodec") not in (None, "none")]
            say(f"{label}: {time.perf_counter() - t:.1f} s, qualities {', '.join(map(str, info.heights)) or 'none'}; "
                f"{len(fmts)} formats ({len(video)} with video)"
                + ("" if forced else f"; QuickJS looked for {len(looked)} times"))
        except Exception as ex:
            say(f"{label}: FAILED after {time.perf_counter() - t:.1f} s: {type(ex).__name__}: {str(ex)[:200]}")
        finally:
            E.base_options, E.js_runtime = plain, lookup


def download_to_cache(url, cache_dir, say):
    """A 1080p download the app's own way into the cache (deleted after): its speed, read included."""
    from ytdown import engine as E
    say = getattr(say, "line", say)
    E.forget_read(url)
    out = os.path.join(cache_dir, "cachedl")
    speeds = []

    def hook(d):
        if d.get("status") == "downloading" and d.get("speed"):
            speeds.append(d["speed"])
    try:
        t = time.perf_counter()
        s = E.Settings(mode="Video + audio", quality="1080p", video_format="MP4 · H.264")
        path = E.download(url, s, out, "cachedl", key=f"cachedl{int(time.time())}", progress_hook=hook)
        took = time.perf_counter() - t
        avg = sum(speeds) / len(speeds) if speeds else 0
        say(f"download: {os.path.getsize(path) / 1e6:.1f} MB in {took:.1f} s (read included), "
            f"average {avg / 1e6:.1f} MB/s, top {max(speeds, default=0) / 1e6:.1f} MB/s; file: {probe(path)}")
    except Exception as ex:
        say(f"download FAILED: {type(ex).__name__}: {str(ex)[:200]}")
    finally:
        shutil.rmtree(out, ignore_errors=True)


def probe(path):
    """What ffprobe says about the file: one line (codecs, size, length)."""
    import json
    import subprocess
    exe = os.path.join(os.path.dirname(os.environ["YTD_FFMPEG"]), "ffprobe")
    p = subprocess.run([exe, "-v", "error", "-show_entries", "stream=codec_name,width,height:format=duration",
                        "-of", "json", path], capture_output=True, text=True, timeout=30)
    try:
        d = json.loads(p.stdout)
        streams = ", ".join(f"{s.get('codec_name')}" + (f" {s['width']}x{s['height']}" if s.get("width") else "")
                            for s in d.get("streams", []))
        return f"{streams}; {float(d.get('format', {}).get('duration', 0)):.1f} s"
    except Exception:
        return (p.stderr or p.stdout).strip()[:200]
