"""The small "Opening…" window shown while a one-file exe starts (the same file in YouTube Downloader, Video Converter,
VRC Bundle Uploader and VRC Ripper; the look and rules of EasySoundBoard's, DECISIONS 75 there).

Most of a start is the exe unpacking itself, before Python runs (1.3-3 s of a 1.6-3.5 s start), so the window can't be
drawn by the app: PyInstaller's loader shows it (its splash screen, a Tcl/Tk script run while it unpacks). build()
gives the loader our own script instead of PyInstaller's picture: the app's icon, its name, "Opening…" and a bar whose
lit part runs across it, in the app's light or dark colors (read from the app's own settings file), centered on the
main screen. It shows only when the start takes longer than 0.4 s, and goes when the app's window is up
(close_when_shown). When it was the active window then, the app's window takes the focus (otherwise the app would open
behind the window the user was in before).

Build:  python opening_window.py --title "App" --icon icon.png --theme pkg.theme --settings "%APPDATA%/App/settings.json:dark" -- <PyInstaller arguments>
App:    opening_window.close_when_shown(root) once the main window is made; close_now() for a start without a window.
Tests:  PYI_OPENING_AFTER_MS=0 shows it on every start; PYI_NO_OPENING_WINDOW=1 never.
"""

import base64
import ctypes
import io
import os
import sys

AFTER_MS = 400  # a start faster than this shows nothing (no flash)
GIVE_UP_MS = 60_000  # gone after a minute however the start went
_closed = False
if getattr(sys, "frozen", False):
    # what the app starts runs as this exe again (the Uploader's helper processes, a restart): never with this window
    os.environ.setdefault("PYINSTALLER_SUPPRESS_SPLASH_SCREEN", "1")


# ---- in the app ------------------------------------------------------------------------------------------------
def _splash():
    try:
        import pyi_splash  # only in an exe built with the opening window
    except ImportError:
        return None
    return pyi_splash


def close_now():
    """The opening window goes (a start that shows no window: a command, a test, an error message)."""
    global _closed
    if _closed:
        return
    _closed = True
    s = _splash()
    if s is not None:
        try:
            s.close()
        except Exception:
            pass


def _ours_in_front():
    """The active window is the opening window (it belongs to the loader, the process that started this one)."""
    if sys.platform != "win32":
        return False
    try:
        user32 = ctypes.windll.user32
        user32.GetForegroundWindow.restype = ctypes.c_void_p
        user32.GetWindowThreadProcessId.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong)]
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return False
        pid = ctypes.c_ulong()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        return pid.value == os.getppid()
    except Exception:
        return False


def close_when_shown(root, tries=3000):
    """Close the opening window once root is on screen and drawn. If the opening window was the active one, root
    takes the focus first (else Windows gives it back to the window the user was in before the start)."""
    if _closed or _splash() is None:
        return

    def check(left):
        try:
            shown = root.winfo_exists() and root.winfo_viewable()
        except Exception:
            shown = True  # (gone: nothing to wait for)
        if not shown and left > 0:
            root.after(20, check, left - 1)
            return
        try:
            if shown and _ours_in_front():
                root.focus_force()
        except Exception:
            pass
        close_now()
    try:
        root.after(0, check, tries)
    except Exception:
        close_now()


# ---- at build time ---------------------------------------------------------------------------------------------
def _colors(theme_module):
    """(light, dark) dicts of bg, border, text, muted, accent from the app's theme module: YouTube Downloader and
    Video Converter keep (light, dark) pairs (BG, BORDER, TEXT, MUTED, ACCENT), the Uploader and Ripper dicts."""
    import importlib
    t = importlib.import_module(theme_module)
    if hasattr(t, "DARK") and hasattr(t, "LIGHT"):
        pick = {"bg": "background", "border": "border", "text": "text", "muted": "muted", "accent": "accent"}
        return tuple({k: d[v] for k, v in pick.items()} for d in (t.LIGHT, t.DARK))
    pairs = {"bg": t.BG, "border": getattr(t, "BORDER_STRONG", t.BORDER), "text": t.TEXT, "muted": t.MUTED,
             "accent": t.ACCENT}
    return tuple({k: v[i] for k, v in pairs.items()} for i in (0, 1))


def _icons(icon_path):
    """The icon at 48 px times the usual display scales, as base64 PNG (Tk 8.6 reads PNG; a photo can't be scaled
    smoothly at run time)."""
    from PIL import Image
    im = Image.open(icon_path)
    if getattr(im, "n_frames", 1) > 1 or icon_path.lower().endswith(".ico"):  # the biggest picture in an .ico
        sizes = im.info.get("sizes") or [im.size]
        im.size = max(sizes)
        im.load()
    im = im.convert("RGBA")
    out = {}
    for scale in (100, 125, 150, 175, 200, 250, 300):
        side = round(48 * scale / 100)
        buf = io.BytesIO()
        im.resize((side, side), Image.LANCZOS).save(buf, "PNG", optimize=True)
        out[scale] = base64.b64encode(buf.getvalue()).decode("ascii")
    return out


def _tcl_quote(s):
    return "{" + s.replace("\\", "/") + "}" if "{" not in s and "}" not in s else '"' + s.replace('"', '\\"') + '"'


def script(title, light, dark, icons, sources, ipc):
    """The Tcl script the loader runs: PyInstaller's own connection to the app (ipc, unchanged), then our window."""
    def colors(c):
        return " ".join(f"{k} {v}" for k, v in c.items())
    srcs = " ".join("{" + _tcl_quote(p) + " " + k + "}" for p, k in sources)
    icon_list = " ".join(f"{scale} {data}" for scale, data in icons.items())
    return ipc + f"""
catch {{unset _image_data}}
package require Tk
wm withdraw .
if {{[info exists env(PYI_NO_OPENING_WINDOW)]}} {{return}}
set _after {AFTER_MS}
if {{[info exists env(PYI_OPENING_AFTER_MS)] && [string is integer -strict $env(PYI_OPENING_AFTER_MS)]}} {{set _after $env(PYI_OPENING_AFTER_MS)}}
proc _expand {{p}} {{
global env
while {{[regexp {{%([A-Za-z_][A-Za-z0-9_]*)%}} $p all name]}} {{
if {{![info exists env($name)] || $env($name) eq ""}} {{return ""}}
set p [string map [list $all $env($name)] $p]
}}
return $p
}}
set _dark 1
foreach src [list {srcs}] {{
set path [_expand [lindex $src 0]]
if {{$path eq "" || ![file isfile $path]}} continue
if {{[catch {{set f [open $path r]; fconfigure $f -encoding utf-8; set data [read $f]; close $f}}]}} continue
if {{[regexp "\\"[lindex $src 1]\\"\\\\s*:\\\\s*(true|false)" $data all v]}} {{set _dark [expr {{$v eq "true"}}]}}
break
}}
array set C [expr {{$_dark ? {{{colors(dark)}}} : {{{colors(light)}}}}}]
set _s [expr {{[winfo fpixels . 1i] / 96.0}}]
proc px {{v}} {{global _s; return [expr {{round($v * $_s)}}]}}
set _best 100
foreach {{scale data}} [list {icon_list}] {{
if {{abs($scale / 100.0 - $_s) < abs($_best / 100.0 - $_s)}} {{set _best $scale; set _icon $data}}
if {{$scale == 100 && ![info exists _icon]}} {{set _icon $data}}
}}
image create photo _icon -data $_icon
set W [px 360]
set H [px 112]
. configure -background $C(border)
canvas .c -width [expr {{$W - 2}}] -height [expr {{$H - 2}}] -borderwidth 0 -highlightthickness 0 -background $C(bg)
place .c -x 1 -y 1
set iy [expr {{($H - [image height _icon]) / 2}}]
.c create image [px 24] $iy -anchor nw -image _icon
set tx [expr {{[px 24] + [px 48] + [px 18]}}]
set fam [expr {{[lsearch -exact [font families] {{Segoe UI Semibold}}] >= 0 ? {{Segoe UI Semibold}} : {{Segoe UI}}}}]
font create _title -family $fam -size -[px 17]
font create _text -family {{Segoe UI}} -size -[px 13]
.c create text $tx [expr {{$iy - [px 4]}}] -anchor nw -text {{{title}}} -fill $C(text) -font _title
.c create text $tx [expr {{$iy + [px 21]}}] -anchor nw -text "Opening\\u2026" -fill $C(muted) -font _text
set bh [expr {{max(2, [px 4])}}]
set by [expr {{$iy + [px 44] + $bh / 2}}]
set bl [expr {{$tx + $bh / 2}}]
set br [expr {{$W - [px 26] - $bh / 2}}]
.c create line $bl $by $br $by -width $bh -capstyle round -fill $C(border)
.c create line $bl $by $bl $by -width $bh -capstyle round -fill $C(accent) -tags seg -state hidden
set _t0 [clock milliseconds]
set _shown 0
set _last 0
proc _frame {{args}} {{
global bl br by _t0 _shown _after _last
set now [clock milliseconds]
if {{!$_shown}} {{
if {{$now - $_t0 < $_after}} return
set _shown 1
wm deiconify .
raise .
}}
if {{$now - $_last < 30}} return
set _last $now
set track [expr {{double($br - $bl)}}]
set seg [expr {{$track * 0.32}}]
set t [expr {{(([clock milliseconds] - $_t0) % 1400) / 1400.0}}]
set ease [expr {{0.5 - 0.5 * cos(3.14159265 * $t)}}]
set from [expr {{$bl - $seg + ($track + $seg) * $ease}}]
set sl [expr {{max($bl, $from)}}]
set sr [expr {{min($br, $from + $seg)}}]
if {{$sr > $sl}} {{.c coords seg $sl $by $sr $by; .c itemconfigure seg -state normal}} else {{.c itemconfigure seg -state hidden}}
update idletasks
}}
proc _tick {{}} {{
_frame
after 33 _tick
}}
# while the loader unpacks, it sends a line per file (status_text) so fast that Tk never gets to its timers or to
# drawing (both wait for an empty queue): each of those lines draws the next frame instead
trace add variable ::status_text write _frame
set x [expr {{([winfo screenwidth .] - $W) / 2}}]
set y [expr {{([winfo screenheight .] - $H) / 2}}]
wm overrideredirect . 1
wm geometry . ${{W}}x${{H}}+$x+$y
wm title . {{{title}}}
after 10 _tick
after {GIVE_UP_MS} {{trace remove variable ::status_text write _frame; foreach id [after info] {{after cancel $id}}; wm withdraw .}}
"""


def build(title, icon, theme, sources, pyinstaller_args):
    """Run PyInstaller with the opening window. sources: [(settings file with %ENV% parts, its dark-mode key)], the
    first one that exists says light or dark (none: dark, every app's default)."""
    import tempfile

    from PyInstaller.building import splash_templates as T

    light, dark = _colors(theme)
    icons = _icons(icon)

    def build_script(text_options=None, always_on_top=False):
        return script(title, light, dark, icons, sources, T.ipc_script)
    T.build_script = build_script
    # the loader wants a picture: a small one (not shown; ours is drawn by the script)
    from PIL import Image
    pic = os.path.join(tempfile.mkdtemp(prefix="opening-"), "splash.png")
    Image.new("RGBA", (8, 8), (0, 0, 0, 0)).save(pic)
    import PyInstaller.__main__
    try:
        PyInstaller.__main__.run(list(pyinstaller_args) + ["--splash", pic])
    finally:
        try:
            os.remove(pic)
            os.rmdir(os.path.dirname(pic))
        except OSError:
            pass


def main(argv):
    if "--" not in argv:
        sys.exit(__doc__)
    k = argv.index("--")
    own, rest = argv[:k], argv[k + 1:]
    opts = {"--title": None, "--icon": None, "--theme": None}
    sources = []
    i = 0
    while i < len(own):
        if own[i] == "--settings":
            path, key = own[i + 1].rsplit(":", 1)
            sources.append((path, key))
        elif own[i] in opts:
            opts[own[i]] = own[i + 1]
        else:
            sys.exit(f"unknown option {own[i]}")
        i += 2
    if None in opts.values():
        sys.exit(__doc__)
    # the build runs from the app's folder: its package is found there, and this file's own folder (the package's
    # inside) isn't on the path, so its modules can't stand in for others of the same name
    here = os.path.dirname(os.path.abspath(__file__))
    sys.path[:] = [os.getcwd()] + [p for p in sys.path if os.path.abspath(p or ".") != here]
    build(opts["--title"], opts["--icon"], opts["--theme"], sources, rest)


if __name__ == "__main__":
    main(sys.argv[1:])
