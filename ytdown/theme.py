"""Colours and fonts. Every colour is a (light, dark) pair, which CustomTkinter switches automatically;
plain-tk widgets (menus, log tags) use pick() and are repainted on theme change."""

import customtkinter as ctk

BG = ("#f4f5f8", "#141519")
SURFACE = ("#ffffff", "#1d1e23")
FIELD = ("#eef0f4", "#272930")
FIELD_HOVER = ("#e3e6ed", "#30333b")
BORDER = ("#e3e5ea", "#2b2d34")
BORDER_STRONG = ("#d3d6dc", "#3a3d45")
TEXT = ("#16171b", "#ececf1")
MUTED = ("#686c75", "#989aa4")
FAINT = ("#a6a9b0", "#5b5e67")
ACCENT = ("#5865f2", "#5865f2")
ACCENT_HOVER = ("#4752c4", "#6b76f4")
ACCENT_TEXT = ("#4752c4", "#99a1ff")
SUCCESS = ("#1c8a4b", "#4cc38a")
WARN = ("#a86a0c", "#e5ad3c")
ERROR = ("#cf3434", "#f26b6b")

ACCENT_BG = ("#e8eafd", "#262b4d")
SUCCESS_BG = ("#e1f4e8", "#1a3024")
WARN_BG = ("#fbefd9", "#352a17")
ERROR_BG = ("#fbe3e3", "#3b1f21")
NEUTRAL_BG = ("#eceef2", "#2a2c33")

STATUS = {  # status -> (label, text colour, background)
    "fetching": ("Fetching info", MUTED, NEUTRAL_BG),
    "ready": ("Ready", MUTED, NEUTRAL_BG),
    "queued": ("Queued", ACCENT_TEXT, ACCENT_BG),
    "downloading": ("Downloading", ACCENT_TEXT, ACCENT_BG),
    "processing": ("Processing", ACCENT_TEXT, ACCENT_BG),
    "done": ("Done", SUCCESS, SUCCESS_BG),
    "failed": ("Failed", ERROR, ERROR_BG),
    "blocked": ("Not loaded", WARN, WARN_BG),  # YouTube's bot check; the video itself may be fine
    "unavailable": ("Unavailable", ERROR, ERROR_BG),
    "cancelled": ("Cancelled", WARN, WARN_BG),
}

LOG_LEVELS = {"info": ACCENT_TEXT, "ok": SUCCESS, "warn": WARN, "error": ERROR}

FAMILY = "Segoe UI"
_fonts = {}


def font(size=13, weight="normal"):
    """Cached CTkFont (must be called after the root window exists)."""
    key = (size, weight)
    if key not in _fonts:
        _fonts[key] = ctk.CTkFont(family=FAMILY, size=size, weight=weight)
    return _fonts[key]


def is_dark():
    return ctk.get_appearance_mode() == "Dark"


def pick(pair):
    return pair[1] if is_dark() else pair[0]
