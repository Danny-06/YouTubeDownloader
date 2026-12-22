"""Check of the real app window (kept hidden), driven through the UI's own code. Nothing goes to YouTube: the
downloads come from a local test server (see testkit).

    YouTubeDownloader.exe --selftest-ui OUTDIR      (or tests/test_ui.py OUTDIR from source)

Uses its own settings folder inside OUTDIR (never the user's). Scenarios:
  damaged    settings.json and queue.json missing, empty, cut off, not JSON, the wrong shape, values of the wrong
             types, with a BOM: the app opens (keeping what can be read) and closes cleanly
  many       500 cards: how long opening takes, and the longest freeze while scrolling, switching the theme, changing
             the screen scaling, applying the defaults to every card and removing them all
  roundtrip  a card's name, settings and cut survive closing and opening the app; settings.json survives too
  download   cards downloaded with "Download all" (audio with cover, a cut video with subtitles): files written,
             cards done, folder clean
  failure    a card whose file the server refuses: "failed" with a readable message; Retry then downloads it
  close      closing the app while a long video is being processed: no ffmpeg left running, no half-written file;
             the card continues after reopening
  dialogs    every dialog opened and closed (About, guide, sign-ins, stream link, subtitles, cutter, name problems,
             questions): no errors
Writes OUTDIR/selftest-ui.txt; returns True when everything passed.
"""

import json
import os
import shutil
import sys
import threading
import time
import traceback


class Failed(Exception):
    pass


def need(cond, msg):
    if not cond:
        raise Failed(msg)


def run(outdir):
    outdir = os.path.abspath(outdir)
    shutil.rmtree(outdir, ignore_errors=True)
    os.makedirs(outdir)
    settings = os.path.join(outdir, "settings")
    os.makedirs(settings)
    from . import ui
    ui.SETTINGS_DIR = settings
    ui.SETTINGS_FILE = os.path.join(settings, "settings.json")
    ui.PAUSE = (0.0, 0.0)  # (no waiting between downloads: the server is local)
    import customtkinter as ctk

    from . import engine as E
    from . import testkit as K

    samples = K.make_samples(os.path.join(outdir, "samples"))
    _srv, base, faults = K.serve(samples)
    save_dir = os.path.join(outdir, "saved")
    os.makedirs(save_dir)

    errors = []
    thread_hook = threading.excepthook
    threading.excepthook = lambda a: errors.append(f"thread {a.thread.name}: {a.exc_type.__name__}: {a.exc_value}")
    report, ok = [], True
    windows = []  # every window opened: (root, app)
    answers = {"choice": None}  # what the questions (ChoiceDialog) are answered
    real_ask = ui.ChoiceDialog.ask

    def auto_ask(parent, title, message, choices, width=440):
        want = answers["choice"]
        values = [c[1] for c in choices]
        return want if want in values else None
    ui.ChoiceDialog.ask = staticmethod(auto_ask)

    def write_settings(data):
        with open(ui.SETTINGS_FILE, "w", encoding="utf-8") as fh:
            fh.write(data if isinstance(data, str) else json.dumps(data))

    def write_queue(text):
        with open(os.path.join(settings, "queue.json"), "w", encoding="utf-8") as fh:
            fh.write(text if isinstance(text, str) else json.dumps(text))

    def open_app():
        # (images are kept for the app's one window; a second window in the same process needs its own)
        from . import widgets
        widgets._icon_cache.clear()
        widgets.Dropdown._chevron = None
        root = ctk.CTk()
        root.withdraw()
        root.yt_open = True
        # (Tcl has one event loop per thread: a closed window's leftover timers still fire while the next one is
        # driven here, on widgets that are gone. The app has one window per process, so those don't count.)
        root.report_callback_exception = lambda et, ev, tb: errors.append(
            "Tk: " + "".join(traceback.format_exception(et, ev, tb))[-700:]) if root.yt_open else None
        app = ui.App(root)
        root.withdraw()
        windows.append((root, app))
        return root, app

    def pump(root, cond, timeout=30.0):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            root.update()
            if cond():
                return True
            time.sleep(0.02)
        return False

    def idle(root, seconds):
        pump(root, lambda: False, seconds)

    def close(root, app, answer="close"):
        answers["choice"] = answer
        root.yt_open = False  # (what its leftover timers do once it's closed doesn't count)
        try:
            app.on_close()
        finally:
            answers["choice"] = None

    def clear_settings():
        """A fresh settings folder (the queue.lock of a window still open stays)."""
        for root, app in windows:  # (a scenario that failed left its window open)
            if root.yt_open:
                try:
                    app.items.clear()
                    close(root, app)
                except Exception:
                    pass
        windows.clear()
        for f in os.listdir(settings):
            try:
                os.remove(os.path.join(settings, f))
            except OSError:
                pass

    def row(k, **kw):
        info = E.VideoInfo(f"vid{k:08d}", f"https://www.youtube.com/watch?v=vid{k:08d}", f"Video {k}", "Ch", 61,
                           [1080, 720, 360], [(None, "Default")])
        d = {"uid": f"uid{k:06d}", "url": info.url, "title": info.title, "channel": "Ch", "duration": 61,
             "video_id": info.video_id, "filename": f"Video {k}", "status": "", "error": "", "detail": "",
             "settings": dict(E.Settings().__dict__), "info": dict(info.__dict__), "cut": None, "stream": None}
        d.update(kw)
        return d

    def stall_meter(root):
        """The longest gap between two 20 ms timer ticks while it runs: how long the window froze."""
        state = {"last": time.perf_counter(), "worst": 0.0, "on": True}

        def tick():
            now = time.perf_counter()
            state["worst"] = max(state["worst"], now - state["last"])
            state["last"] = now
            if state["on"]:
                root.after(20, tick)
        root.after(20, tick)
        return state

    def fake_card(app, name="Song", **kw):
        url, raw = K.fake_video(base, **kw)
        info = E.video_info(raw, url)
        it = app.add_video(url, raw["title"], raw["channel"], raw["duration"], raw["id"], info=info)
        it.filename = E.safe_filename(name)
        return it, url

    # ---- scenarios ------------------------------------------------------------------------------------------
    def damaged():
        good = row(1)
        settings_variants = {
            "missing": None, "empty": "", "cut off": '{"dark": tr', "a list": "[1]", "null": "null",
            "BOM": '\ufeff{"dark": false, "outdir": ' + json.dumps(save_dir) + "}",
            "wrong types": {"defaults": {"mode": 5, "quality": 720, "subs_prefs": "en", "tags": "yes",
                                         "audio_format": None, "cover": [], "chapters_file": 3},
                            "site_defaults": {"x": "bad", "instagram": {"quality": None}}, "defaults_site": [],
                            "outdir": 12, "dark": "no", "log_height": "big", "preview_volume": "loud",
                            "logins": "x", "x_bird": {}, "preview_loop": None, "log_open": 3},
            "unknown choices": {"defaults": {"mode": "Hologram", "video_format": "AVI", "quality": "9999p",
                                             "audio_format": "WMA", "subs_format": "SUB", "cover": "Round"},
                                "outdir": "Z:\\no\\such\\folder"},
        }
        queue_variants = {
            "missing": (None, 0), "empty": ("", 0), "cut off": ('{"items": [{"url": "x"', 0),
            "a list": ("[1, 2]", 0), "items not a list": ('{"items": "x"}', 0), "items null": ('{"items": null}', 0),
            "BOM": ("\ufeff" + json.dumps({"items": [good]}), 1),
            "bad rows": (json.dumps({"items": [good, "x", 5, None, {"url": 3}, row(2, settings="bad", info=[1],
                                                                                      cut={"start": "a"}),
                                               row(3, info={"url": "u", "heights": "x", "audio_tracks": 7},
                                                   duration="long", filename=None, status=["x"])]}), 3),
        }
        notes = []
        for label, content in settings_variants.items():
            clear_settings()
            if content is not None:
                write_settings(content)
            root, app = open_app()
            idle(root, 0.3)
            if label == "BOM":
                need(app.dark.get() is False and app.outdir == save_dir, "settings.json with a BOM: settings lost")
            close(root, app)
            with open(ui.SETTINGS_FILE, encoding="utf-8") as fh:
                json.load(fh)  # what it wrote back is readable
        for label, (content, want) in queue_variants.items():
            clear_settings()
            if content is not None:
                write_queue(content)
            root, app = open_app()
            idle(root, 0.3)
            got = len(app.items)
            need(got == want, f"queue.json '{label}': {got} cards (want {want})")
            app.items.clear()
            close(root, app)
            if want == 0 and content:
                kept = os.path.exists(os.path.join(settings, "queue.json.bad")) or not content.strip()
                notes.append(f"{label}: {'kept as .bad' if kept else 'dropped'}")
        return f"{len(settings_variants)} settings files, {len(queue_variants)} queue files"

    def many():
        clear_settings()
        write_settings({"outdir": save_dir})
        write_queue({"items": [row(k) for k in range(500)]})
        t = time.perf_counter()
        root, app = open_app()  # (kept hidden: never shown on any screen)
        pump(root, lambda: len(app.items) == 500, 20)
        idle(root, 0.5)
        opened = time.perf_counter() - t
        need(len(app.items) == 500, f"{len(app.items)} cards restored")
        meter = stall_meter(root)
        steps = {}

        def step(name, fn):
            meter["last"] = time.perf_counter()
            meter["worst"] = 0.0
            fn()
            idle(root, 0.4)
            steps[name] = meter["worst"]
        q = app.queue
        step("scroll", lambda: [q.scroll_to(k * 400) or root.update() for k in range(60)])
        step("theme", lambda: (app.toggle_dark(), idle(root, 0.3), app.toggle_dark()))
        step("scaling", lambda: (ctk.set_widget_scaling(1.5), idle(root, 0.5), ctk.set_widget_scaling(1.0)))
        answers["choice"] = "apply"
        step("apply defaults", app.apply_defaults_to_all)
        answers["choice"] = "remove"
        step("remove all", app.remove_all)
        answers["choice"] = None
        meter["on"] = False
        need(not app.items, f"{len(app.items)} cards left after Remove all")
        worst = max(steps.values())
        need(worst < 3.0, f"the window froze for {worst:.1f} s: {steps}")
        close(root, app)
        return f"opened in {opened:.1f}s; longest freeze " + ", ".join(f"{k} {v * 1000:.0f} ms"
                                                                       for k, v in steps.items())

    def roundtrip():
        clear_settings()
        write_settings({"outdir": save_dir})
        root, app = open_app()
        it, url = fake_card(app, name="Kept name")
        it.settings.mode = "Audio only"
        it.settings.audio_format = "FLAC"
        it.settings.subs_prefs = ["ja"]
        it.cut = E.Cut(1.5, 9.25, False)
        app.site_defaults["youtube"].video_format = "MKV · Best"
        app.save()
        close(root, app)
        root, app = open_app()
        idle(root, 0.3)
        need(len(app.items) == 1, f"{len(app.items)} cards after reopening")
        back = app.items[0]
        need(back.filename == "Kept name", f"name {back.filename!r}")
        need(back.settings.mode == "Audio only" and back.settings.audio_format == "FLAC", f"settings {back.settings}")
        need(back.settings.subs_prefs == ["ja"], f"subtitles {back.settings.subs_prefs}")
        need(back.cut == E.Cut(1.5, 9.25, False), f"cut {back.cut}")
        need(app.site_defaults["youtube"].video_format == "MKV · Best", "defaults not kept")
        need(back.status == "ready", f"status {back.status}")
        app.items.clear()
        close(root, app)
        return ""

    def download():
        clear_settings()
        out = K.fresh(os.path.join(outdir, "dl"))
        write_settings({"outdir": out})
        root, app = open_app()
        a, _ = fake_card(app, name="Audio one")
        a.settings.mode, a.settings.audio_format = "Audio only", "MP3"
        v, _ = fake_card(app, name="Video one")
        v.settings.subs_prefs, v.settings.subs_file = ["en"], True
        v.cut = E.Cut(2, 9, True)
        app.download_all()
        done = pump(root, lambda: all(it.status in ("done", "failed") for it in (a, v)), 300)
        need(done, f"not finished: {a.status} {v.status} ({a.detail} / {v.detail})")
        need(a.status == v.status == "done", f"{a.status}: {a.error or a.detail} / {v.status}: {v.error or v.detail}")
        pa, pv = K.probe(a.path), K.probe(v.path)
        need(pa["audio"] == ["mp3"] and pa["cover"], f"audio file {pa['audio']} cover={pa['cover']}")
        need(pv["video"] and pv["subs"] and abs(pv["duration"] - 7) < 0.2, f"video file {pv['video']} {pv['subs']} "
                                                                         f"{pv['duration']}")
        names = sorted(K.files_in(out))
        need(names == ["Audio one.mp3", "Video one.en.srt", "Video one.mp4"], f"folder: {names}")
        app.clear_finished()
        close(root, app)
        return ", ".join(names)

    def failure():
        clear_settings()
        out = K.fresh(os.path.join(outdir, "fail"))
        write_settings({"outdir": out})
        root, app = open_app()
        it, url = fake_card(app, name="Refused")
        faults.set(v720__mp4="403", a__m4a="403")
        try:
            app.download_all()
            need(pump(root, lambda: it.status in ("done", "failed"), 300), f"stuck at {it.status}")
        finally:
            faults.set()
        need(it.status == "failed", f"status {it.status}")
        msg = it.error or it.detail
        need("403" in msg or "Forbidden" in msg, f"message {msg!r}")
        K.fake_video(base, vid=it.info.video_id)  # (the retry reads it again)
        app.retry_item(it)
        if it.status != "queued":
            app.download_now(it)
        need(pump(root, lambda: it.status in ("done", "failed"), 300) and it.status == "done",
             f"retry: {it.status} {it.error}")
        app.clear_finished()
        close(root, app)
        return f"failed with: {msg[:60]}"

    def close_while_processing():
        clear_settings()
        out = K.fresh(os.path.join(outdir, "close"))
        write_settings({"outdir": out})
        long = os.path.join(samples, "long90.m4a")
        if not os.path.isfile(long):
            K.ff("-f", "lavfi", "-i", "sine=frequency=440:duration=600", "-c:a", "aac", "-b:a", "128k", long)
        root, app = open_app()
        it, url = fake_card(app, name="Long", duration=600, chapters=False, subs=())
        raw = E.cached_read(url)
        raw["formats"] = [{"format_id": "140", "url": f"{base}/long90.m4a", "ext": "m4a", "vcodec": "none",
                           "acodec": "mp4a.40.2", "protocol": "http", "tbr": 128}]
        it.settings.mode, it.settings.audio_format = "Audio only", "FLAC"  # (yt-dlp's own converter: slow enough)
        app.download_all()
        need(pump(root, lambda: it.status == "processing" or it.status in ("done", "failed"), 60), "never processed")
        need(it.status == "processing", f"status {it.status}: {it.error}")
        idle(root, 0.5)
        close(root, app)
        left = K.wait_no_children(timeout=8)
        need(not left, f"ffmpeg still running after closing: {left}")
        finals = [f for f in K.files_in(out) if not f.startswith(".ytdl-")]
        need(not finals, f"half-written files: {finals}")
        root, app = open_app()
        idle(root, 0.3)
        need(len(app.items) == 1 and app.items[0].status == "cancelled", f"after reopening: "
                                                                           f"{[i.status for i in app.items]}")
        back = app.items[0]
        # (stopped while processing: it can't continue half-way, the card says it downloads again)
        need(ui.STOPPED_PROCESSING in (back.detail, back.error), f"detail {back.detail!r}")
        app.download_now(back)
        need(pump(root, lambda: back.status in ("done", "failed"), 180) and back.status == "done",
             f"continued: {back.status} {back.error}")
        app.clear_finished()
        close(root, app)
        return "stopped cleanly, continued after reopening"

    def dialogs():
        clear_settings()
        write_settings({"outdir": save_dir})
        root, app = open_app()
        it, url = fake_card(app, name="Dialogs")
        opened = []

        seen = {}

        def closer():
            """Closes a dialog once it has been open a moment, as a person would (a modal one waits in
            wait_window until it's gone)."""
            for w in root.winfo_children():
                if isinstance(w, (ctk.CTkToplevel,)) or w.winfo_class() == "Toplevel":
                    try:
                        if not w.winfo_exists():
                            continue
                        first = seen.setdefault(str(w), time.monotonic())
                        if time.monotonic() - first > 0.8:
                            opened.append(type(w).__name__)
                            w.destroy()
                    except Exception:
                        pass
            if root.yt_open:
                root.after(150, closer)
        root.after(150, closer)
        ui.ChoiceDialog.ask = real_ask
        try:
            for name, fn in (("about", app.about), ("guide", app.show_guide), ("sign-ins", app.choose_logins),
                             ("subtitles", lambda: app.open_subtitles(it)),
                             ("defaults subtitles", app._defaults_subtitles),
                             ("stream link", app.add_stream), ("cutter", lambda: app.open_cutter(it)),
                             ("remove question", app.remove_all),
                             # Help > Download deno's three answers (versions made up: no network)
                             ("deno download", lambda: app._deno_checked(None, "2.9.9")),
                             ("deno update", lambda: app._deno_checked("2.9.8", "2.9.9")),
                             ("deno up to date", lambda: app._deno_checked("2.9.9", "2.9.9"))):
                before = len(opened)
                fn()
                idle(root, 1.5)
                need(len(opened) > before or name in ("guide",), f"{name}: no dialog opened")
            it.filename = 'Bad: name?'
            app.update_names()
            app.download_now(it)  # (name problems: the dialog asks first)
            idle(root, 1.0)
        finally:
            ui.ChoiceDialog.ask = staticmethod(auto_ask)
        app.items.clear()
        close(root, app)
        return f"{len(opened)} dialogs: {', '.join(sorted(set(opened)))}"

    for name, fn in (("damaged", damaged), ("many", many), ("roundtrip", roundtrip), ("download", download),
                     ("failure", failure), ("close", close_while_processing), ("dialogs", dialogs)):
        t = time.monotonic()
        before = len(errors)
        try:
            text = fn()
            new = errors[before:]
            if new:
                raise Failed("errors: " + " | ".join(new)[:1500])
            report.append(f"ok   {name:10} {time.monotonic() - t:5.1f}s  {text}")
        except Exception as ex:  # noqa: BLE001
            ok = False
            detail = f"{type(ex).__name__}: {ex}"
            if not isinstance(ex, Failed):
                detail += " " + traceback.format_exc(limit=6).replace("\n", " | ")
            new = errors[before:]
            if new:
                detail += " | errors: " + " | ".join(new)[:1500]
            report.append(f"FAIL {name:10} {time.monotonic() - t:5.1f}s  {detail}")
        print(report[-1], flush=True)
    threading.excepthook = thread_hook
    ui.ChoiceDialog.ask = real_ask
    left = K.wait_no_children(timeout=5)
    if left:
        ok = False
        report.append(f"FAIL leftovers: still running {left}")
    report.append("result: " + ("all OK" if ok else "FAILED"))
    with open(os.path.join(outdir, "selftest-ui.txt"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(report) + "\n")
    return ok


if __name__ == "__main__":
    sys.exit(0 if run(sys.argv[1]) else 1)
