"""The built exe, run as the user runs it (a staged copy with yt-dlp next to it), in odd situations:

    .venv\\Scripts\\python.exe tests\\test_exe.py WORKDIR [EXE] [--live] [--x URL] [--ig URL]

  window      --selftest-ui in the exe (the window test, against a local server)
  two         two copies running the window test at the same time
  repair      files the exe unpacked deleted while it runs (as temp cleaners do): put back, the test still passes
  ytdlp       the yt-dlp file missing, damaged, or not a yt-dlp release: the exe exits at once (no hang, no crash
              window) instead of running without it; a valid yt-dlp.new is taken at start, a bad one deleted
  live        (only with --live; uses the internet) the exe's --selftest on a real YouTube video and playlist, and
              the engine on public HLS test streams; --x / --ig add a public X post / Instagram reel (read only)

EXE defaults to dist\\YouTubeDownloader.exe; dist\\yt-dlp is copied next to the staged copy.
Writes WORKDIR/exe.txt; exit code 1 when anything failed.
"""

import glob
import os
import shutil
import subprocess
import sys
import threading
import time
import zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common as C  # noqa: E402

need = C.need
RUNTIME = os.path.join(os.environ.get("LOCALAPPDATA", ""), "YouTubeDownloader", "runtime")


def stage(workdir, exe, label, ytdlp=True):
    folder = C.fresh(os.path.join(workdir, "stage", label))
    shutil.copy2(exe, os.path.join(folder, "YouTubeDownloader.exe"))
    src = os.path.join(os.path.dirname(exe), "yt-dlp")
    if ytdlp:
        need(os.path.isfile(src), f"no yt-dlp next to {exe}")
        shutil.copy2(src, os.path.join(folder, "yt-dlp"))
    return os.path.join(folder, "YouTubeDownloader.exe")


def run_exe(exe, args, timeout, env_extra=None):
    env = dict(os.environ)
    env.update(env_extra or {})
    t = time.time()
    p = subprocess.run([exe, *args], capture_output=True, timeout=timeout, env=env)
    return p.returncode, time.time() - t


def report_of(outdir, name="selftest-ui.txt"):
    path = os.path.join(outdir, name)
    if not os.path.isfile(path):
        return None
    with open(path, encoding="utf-8") as f:
        return f.read()


def window(workdir, exe):
    staged = stage(workdir, exe, "window")
    out = os.path.join(workdir, "ui-exe")
    code, secs = run_exe(staged, ["--selftest-ui", out], 900)
    text = report_of(out)
    need(text is not None, f"no report (exit code {code})")
    need(code == 0 and "result: all OK" in text, f"exit code {code}:\n{text}")
    return f"{secs:.0f}s"


def two(workdir, exe):
    staged = [stage(workdir, exe, f"two{k}") for k in (1, 2)]
    outs = [os.path.join(workdir, f"ui-two{k}") for k in (1, 2)]
    results = [None, None]

    def go(k):
        results[k] = run_exe(staged[k], ["--selftest-ui", outs[k]], 1200)
    threads = [threading.Thread(target=go, args=(k,)) for k in (0, 1)]
    for th in threads:
        th.start()
        time.sleep(1.0)
    for th in threads:
        th.join()
    for k in (0, 1):
        text = report_of(outs[k])
        need(text is not None and results[k][0] == 0 and "result: all OK" in text,
             f"copy {k + 1}: exit code {results[k][0]}:\n{text}")
    return f"{results[0][1]:.0f}s and {results[1][1]:.0f}s"


def repair(workdir, exe):
    staged = stage(workdir, exe, "repair")
    out = os.path.join(workdir, "ui-repair")
    before = set(glob.glob(os.path.join(RUNTIME, "_MEI*")))
    result = {}
    proc_done = threading.Event()

    def go():
        result["r"] = run_exe(staged, ["--selftest-ui", out], 900)
        proc_done.set()
    th = threading.Thread(target=go)
    th.start()
    folder, deleted = None, []
    end = time.time() + 60
    while time.time() < end and not folder:
        new = set(glob.glob(os.path.join(RUNTIME, "_MEI*"))) - before
        if new:
            folder = max(new, key=os.path.getctime)
        time.sleep(0.2)
    need(folder, "the exe's unpack folder never appeared")
    time.sleep(8)  # (its window test is running by now)
    for rel in ("ffmpeg.exe", os.path.join("certifi", "cacert.pem"), "icon.png", "_ssl.pyd", "libcrypto-3.dll"):
        path = os.path.join(folder, rel)
        try:
            os.remove(path)
            deleted.append(rel)
        except OSError:
            pass  # in use (loaded): a cleaner can't delete those either
    th.join()
    code, secs = result["r"]
    text = report_of(out)
    need(deleted, "nothing could be deleted")
    need(text is not None and code == 0 and "result: all OK" in text,
         f"after deleting {deleted}: exit code {code}:\n{text}")
    return f"deleted {', '.join(deleted)} mid-run; all OK in {secs:.0f}s"


def ytdlp(workdir, exe):
    rows = []
    src = os.path.join(os.path.dirname(exe), "yt-dlp")
    junk_zip = os.path.join(workdir, "junk.zip")
    with zipfile.ZipFile(junk_zip, "w") as z:
        z.writestr("hello.txt", "not yt-dlp")
    cases = {"missing": None, "empty": b"", "garbage": os.urandom(5000), "other zip": junk_zip,
             "cut off": ("cut", src)}
    for label, content in cases.items():
        staged = stage(workdir, exe, f"ytdlp-{label.replace(' ', '')}", ytdlp=False)
        target = os.path.join(os.path.dirname(staged), "yt-dlp")
        if isinstance(content, bytes):
            with open(target, "wb") as f:
                f.write(content)
        elif isinstance(content, tuple):
            with open(content[1], "rb") as f:
                data = f.read()
            with open(target, "wb") as f:
                f.write(data[:len(data) // 2])
        elif content:
            shutil.copy2(content, target)
        out = os.path.join(workdir, f"ytdlp-{label.replace(' ', '')}")
        try:
            code, secs = run_exe(staged, ["--selftest-ui", out], 60)
        except subprocess.TimeoutExpired:
            raise C.Fail(f"yt-dlp {label}: the exe hung (no window may be shown in a test run)")
        need(report_of(out) is None, f"yt-dlp {label}: the window test ran without yt-dlp")
        rows.append(f"{label}: exit {code} in {secs:.1f}s")
    # a pending update: a valid yt-dlp.new replaces yt-dlp at start, a bad one is deleted
    staged = stage(workdir, exe, "ytdlp-new")
    folder = os.path.dirname(staged)
    shutil.copy2(src, os.path.join(folder, "yt-dlp.new"))
    with open(os.path.join(folder, "yt-dlp"), "wb") as f:
        f.write(b"old and broken")
    out = os.path.join(workdir, "ytdlp-new-out")
    code, _ = run_exe(staged, ["--selftest", "http://127.0.0.1:9/none", out], 120)
    need(not os.path.exists(os.path.join(folder, "yt-dlp.new")), "yt-dlp.new was not taken")
    with zipfile.ZipFile(os.path.join(folder, "yt-dlp")) as z:
        need("yt_dlp/version.py" in z.namelist(), "yt-dlp is not the new one")
    with open(os.path.join(folder, "yt-dlp.new"), "wb") as f:
        f.write(b"bad update")
    run_exe(staged, ["--selftest", "http://127.0.0.1:9/none", out], 120)
    need(not os.path.exists(os.path.join(folder, "yt-dlp.new")), "a bad yt-dlp.new was kept")
    need(zipfile.is_zipfile(os.path.join(folder, "yt-dlp")), "a bad yt-dlp.new replaced the good one")
    rows.append("yt-dlp.new taken / bad one deleted")
    return "; ".join(rows)


LIVE_VIDEO = "https://www.youtube.com/watch?v=jNQXAC9IVRw"  # "Me at the zoo", 19 s
HLS_STREAMS = ["https://test-streams.mux.dev/x36xhzz/x36xhzz.m3u8",
               "https://playertest.longtailvideo.com/adaptive/oceans_aes/oceans_aes.m3u8"]


def live(workdir, exe, extra):
    staged = stage(workdir, exe, "live")
    out = C.fresh(os.path.join(workdir, "live"))
    code, secs = run_exe(staged, ["--selftest", LIVE_VIDEO, out], 600)
    text = report_of(out, "selftest.txt")
    need(text is not None, f"no selftest.txt (exit {code})")
    bad = [ln for ln in text.splitlines() if "ERROR" in ln]
    need(not bad, "live selftest:\n" + text)
    rows = [f"YouTube selftest OK in {secs:.0f}s"]
    from ytdown import engine as E

    for url in HLS_STREAMS:
        o = C.fresh(os.path.join(workdir, "live-hls", str(len(rows))))
        path = E.download(url, E.Settings(video_format="MKV · Best", quality="360p"), o, "hls", key="k",
                          cut=E.Cut(2, 8, False))
        p = C.probe(path)
        need(p["video"] and p["duration"], f"{url}: {p['video']} {p['duration']}")
        rows.append(f"HLS {url.split('/')[2]} OK")
    for label, url in extra:
        info = E.fetch_video(url)
        need(info.heights, f"{label}: no video formats")
        rows.append(f"{label} read: {info.title[:40]}")
    return "; ".join(rows)


def main():
    args = sys.argv[1:]
    extra = []
    for flag, label in (("--x", "X post"), ("--ig", "Instagram reel")):
        if flag in args:
            k = args.index(flag)
            extra.append((label, args[k + 1]))
            del args[k:k + 2]
    want_live = "--live" in args
    plain = [a for a in args if not a.startswith("--")]
    workdir = plain[0] if plain else os.path.join(os.environ.get("TEMP", "."), "ytd_exe")
    exe = os.path.abspath(plain[1] if len(plain) > 1 else os.path.join(C.ROOT, "dist", "YouTubeDownloader.exe"))
    r = C.Results(workdir, "exe")
    if not os.path.isfile(exe):
        r.case("exe exists", lambda: C.need(False, f"no exe at {exe}"))
        r.finish()
    r.case("window test in the exe", window, workdir, exe)
    r.case("two copies at once", two, workdir, exe)
    r.case("unpacked files deleted mid-run", repair, workdir, exe)
    r.case("yt-dlp missing or damaged", ytdlp, workdir, exe)
    if want_live:
        r.case("live sites", live, workdir, exe, extra)
    r.finish()


if __name__ == "__main__":
    main()
