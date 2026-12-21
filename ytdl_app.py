"""YouTube Downloader: entry point.

    YouTubeDownloader.exe                         opens the app
    YouTubeDownloader.exe --private               a private window: its videos and settings aren't saved
    YouTubeDownloader.exe --selftest URL OUTDIR   headless check of the download engine (writes selftest.txt)
    YouTubeDownloader.exe --selftest-ui OUTDIR    check of the real window, kept hidden, against a local test
                                                  server (writes selftest-ui.txt; exit code 1 when it failed)
"""

import os
import sys

# A --windowed exe has no console: give libraries somewhere to write.
if sys.stdout is None:
    sys.stdout = open(os.devnull, "w", encoding="utf-8")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w", encoding="utf-8")

# Something may delete the files the exe unpacked while it runs: put them back (see ytdown/selfrepair.py).
from ytdown import selfrepair  # noqa: E402

selfrepair.start()

# yt-dlp is a separate file next to the exe (replaceable/updatable); put it on the path before anything
# imports it. From source without that file, the yt-dlp installed in the venv is used.
from ytdown import ytdlp_loader  # noqa: E402

ytdlp_loader.setup()
try:  # only here so PyInstaller bundles what yt-dlp needs (see make_ytdlp_deps.py); nothing runs
    from ytdown import _ytdlp_deps  # noqa: F401,E402
except ImportError:
    pass


def selftest(url, outdir):
    from ytdown import engine as E

    report = []
    cases = [
        E.Settings(mode="Video + audio", quality="720p", video_format="MP4 · H.264"),
        E.Settings(mode="Video only", quality="1080p", video_format="MKV · Best"),
        E.Settings(mode="Audio only", audio_format="MP3"),
        E.Settings(mode="Audio only", audio_format="M4A"),
    ]
    for i, s in enumerate(cases):
        d = os.path.join(outdir, str(i))
        try:
            path = E.download(url, s, d, "test", key=f"selftest{i}")
            report.append(f"{s.mode} / {s.video_format if s.mode != 'Audio only' else s.audio_format}: "
                          f"OK {os.path.basename(path)} {os.path.getsize(path)} bytes")
        except Exception as e:
            report.append(f"{s.mode}: ERROR {E.clean_error(e)}")
    try:
        pl = E.fetch_playlist("https://www.youtube.com/playlist?list=PLYwq8WOe86_xGmR7FrcJq8Sb7VW8K3Tt2")
        report.append(f"playlist: {len(pl.entries)} entries, {len(pl.entries) - len(pl.available)} unavailable")
    except Exception as e:
        report.append(f"playlist: ERROR {E.clean_error(e)}")
    report.append(f"ffmpeg: {E.find_ffmpeg()}")
    import yt_dlp

    from ytdown.version import VERSION

    report.append(f"app: v{VERSION}")
    report.append(f"yt-dlp: {yt_dlp.version.__version__} from {os.path.dirname(os.path.dirname(yt_dlp.__file__))}")
    os.makedirs(outdir, exist_ok=True)
    with open(os.path.join(outdir, "selftest.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(report))


def main():
    from ytdown import opening_window

    if sys.argv[1:] not in ([], ["--private"]):  # a test or a command: no "Opening…" window
        opening_window.close_now()
    if ytdlp_loader.needed():
        if sys.argv[1:] not in ([], ["--private"]) or not ytdlp_loader.first_run_window():
            opening_window.close_now()
            return
        ytdlp_loader.setup()
    if len(sys.argv) == 4 and sys.argv[1] == "--selftest":
        selftest(sys.argv[2], sys.argv[3])
        return
    if len(sys.argv) == 3 and sys.argv[1] == "--selftest-ui":
        from ytdown import uitest

        ok = uitest.run(sys.argv[2])
        sys.stdout.flush()
        os._exit(0 if ok else 1)  # (no waiting for the test server's threads)
    if sys.platform == "win32":
        try:  # own taskbar entry/icon instead of Python's when run from source
            import ctypes

            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("YouTubeDownloader.App")
        except Exception:
            pass
    from ytdown.ui import run

    run(private="--private" in sys.argv[1:])


if __name__ == "__main__":
    main()
