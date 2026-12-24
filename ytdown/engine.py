"""Everything that talks to yt-dlp: link parsing, info fetching, option building, downloading.

No GUI code here, so it can be tested on its own (see --selftest in ytdl_app.py).
"""

import copy
import json
import os
import random
import re
import sys
import threading
import time
import urllib.parse
from collections import OrderedDict, deque
from dataclasses import dataclass, field

import yt_dlp
from yt_dlp.postprocessor.common import PostProcessor
from yt_dlp.postprocessor.ffmpeg import FFmpegPostProcessor
from yt_dlp.utils import DownloadCancelled, PostProcessingError

from . import extractors, selfrepair, sites, spotify

# ---- choices shown in the UI -------------------------------------------------
CHAPTERS_ONLY = "Chapters only"  # no download: only the video's chapter list, as a text file
MODES = ("Video + audio", "Video only", "Audio only", CHAPTERS_ONLY)
VIDEO_FORMATS = ("MP4 · H.264", "MP4 · Best", "MKV · Best", "WebM · VP9/AV1")
AUDIO_FORMATS = ("MP3", "M4A", "Opus", "WAV", "FLAC")
AUDIO_QUALITIES = ("Best", "256 kbps", "192 kbps", "128 kbps")
LOSSLESS = ("WAV", "FLAC")
COVER_STYLES = [("Square", "Square cover"), ("Full frame", "16:9 cover"), ("Original", "Original cover"),
                ("Off", "No cover")]
NO_COVER_FORMATS = ("WAV",)  # can't hold a picture
NO_CHAPTER_FORMATS = ("WAV",)  # can't hold chapters
CHAPTER_FORMATS = [("YouTube", "YouTube list (.txt)"), ("CUE", "CUE sheet (.cue)"),
                   ("Matroska XML", "Matroska XML (.xml)"), ("OGM", "OGM / MKVToolNix (.txt)"),
                   ("FFmetadata", "FFmpeg metadata (.ffmetadata)"), ("WebVTT", "WebVTT (.vtt)"),
                   ("JSON", "JSON (.json)")]
SUBTITLE_FORMATS = [("SRT", "SRT (.srt)"), ("VTT", "WebVTT (.vtt)"), ("ASS", "ASS (.ass)")]
COMMON_LANGUAGES = [("ar", "Arabic"), ("ca", "Catalan"), ("zh", "Chinese"), ("nl", "Dutch"), ("en", "English"),
                    ("fr", "French"), ("de", "German"), ("hi", "Hindi"), ("id", "Indonesian"), ("it", "Italian"),
                    ("ja", "Japanese"), ("ko", "Korean"), ("pl", "Polish"), ("pt", "Portuguese"), ("ru", "Russian"),
                    ("es", "Spanish"), ("tr", "Turkish"), ("uk", "Ukrainian"), ("vi", "Vietnamese")]
# ISO 639-1 (and YouTube's old iw, in, ji, mo) to the 3-letter codes MP4 and MKV keep
ISO639_2 = dict(zip(*[iter("""aa aar ab abk ae ave af afr ak aka am amh an arg ar ara as asm av ava ay aym az aze
ba bak be bel bg bul bh bih bi bis bm bam bn ben bo tib br bre bs bos ca cat ce che
ch cha co cos cr cre cs cze cu chu cv chv cy wel da dan de ger dv div dz dzo ee ewe
el gre en eng eo epo es spa et est eu baq fa per ff ful fi fin fj fij fo fao fr fre
fy fry ga gle gd gla gl glg gn grn gu guj gv glv ha hau he heb hi hin ho hmo hr hrv
ht hat hu hun hy arm hz her ia ina id ind ie ile ig ibo ii iii ik ipk io ido is ice
it ita iu iku ja jpn jv jav ka geo kg kon ki kik kj kua kk kaz kl kal km khm kn kan
ko kor kr kau ks kas ku kur kv kom kw cor ky kir la lat lb ltz lg lug li lim ln lin
lo lao lt lit lu lub lv lav mg mlg mh mah mi mao mk mac ml mal mn mon mr mar ms may
mt mlt my bur na nau nb nob nd nde ne nep ng ndo nl dut nn nno no nor nr nbl nv nav
ny nya oc oci oj oji om orm or ori os oss pa pan pi pli pl pol ps pus pt por qu que
rm roh rn run ro rum ru rus rw kin sa san sc srd sd snd se sme sg sag si sin sk slo
sl slv sm smo sn sna so som sq alb sr srp ss ssw st sot su sun sv swe sw swa ta tam
te tel tg tgk th tha ti tir tk tuk tl tgl tn tsn to ton tr tur ts tso tt tat tw twi
ty tah ug uig uk ukr ur urd uz uzb ve ven vi vie vo vol wa wln wo wol xh xho yi yid
yo yor za zha zh chi zu zul iw heb in ind ji yid mo rum""".split())] * 2))
CHAPTER_EXT = {"YouTube": "txt", "CUE": "cue", "Matroska XML": "xml", "OGM": "txt", "FFmetadata": "ffmetadata",
               "WebVTT": "vtt", "JSON": "json"}
IMAGE_TYPES = ("jpg", "jpeg", "jfif", "png", "webp", "avif", "bmp", "gif", "tif", "tiff")

VIDEO_FORMAT_HELP = {
    "MP4 · H.264": "Plays everywhere (TVs, phones, editors). YouTube offers H.264 up to 1080p.",
    "MP4 · Best": "Highest quality in an MP4 (AV1/VP9). Fine on Windows 11, phones and browsers.",
    "MKV · Best": "Highest quality, any codec. Best for keeping or editing with MKV-aware tools.",
    "WebM · VP9/AV1": "Open web format, VP9/AV1 video with Opus audio.",
}

UNAVAILABLE_TITLES = {
    "[private video]": "Private",
    "[deleted video]": "Deleted",
    "[unavailable video]": "Unavailable",
}


def is_frozen():
    return getattr(sys, "frozen", False)


def app_dir():
    if is_frozen():
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def resource_path(name):
    base = getattr(sys, "_MEIPASS", None) or app_dir()
    return os.path.join(base, name)


def find_ffmpeg():
    """Bundled ffmpeg in the exe, else imageio-ffmpeg's, else None (yt-dlp then tries PATH). The Android app says
    where its own is with YTD_FFMPEG (a folder with ffmpeg and ffprobe beside it)."""
    own = os.environ.get("YTD_FFMPEG")
    if own and os.path.isfile(own):
        return own
    selfrepair.ensure()  # (every use of yt-dlp and ffmpeg comes through here)
    if is_frozen():
        path = resource_path("ffmpeg.exe")
        if not os.path.isfile(path):
            selfrepair.check()  # deleted since the last check
        if os.path.isfile(path):
            return path
    try:
        import imageio_ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return None


def find_deno():
    """Optional deno.exe next to the app (put there by hand or by Help > Download deno) lets yt-dlp solve YouTube's
    JS challenges."""
    path = os.path.join(app_dir(), "deno.exe")
    if os.path.isfile(path + ".new"):  # (downloaded while the old one ran)
        from . import deno_loader

        deno_loader.take_new()
    return path if os.path.isfile(path) else None


def find_quickjs():
    """QuickJS-ng: built into the exe (build.bat, get_quickjs.py), build\\qjs.exe when run from the source, or the
    Android app's (YTD_QUICKJS). None: there is none."""
    own = os.environ.get("YTD_QUICKJS")
    if own:
        return own if os.path.isfile(own) else None
    if is_frozen():
        path = resource_path("qjs.exe")
        if not os.path.isfile(path):
            selfrepair.check()  # deleted by a temp cleaner: put back from the exe
        return path if os.path.isfile(path) else None
    path = os.path.join(app_dir(), "build", "qjs.exe")
    return path if os.path.isfile(path) else None


def js_runtime():
    """The JavaScript runtime yt-dlp can solve YouTube's checks with: deno (next to the app or on the PATH; about
    three times as quick) or else the QuickJS built into the app. None: there is none. Looked for only when a read
    needs one (see base_options)."""
    import shutil
    deno = find_deno() or shutil.which("deno")
    if deno:
        return {"deno": {"path": deno}}
    quickjs = find_quickjs()
    if quickjs:
        return {"quickjs": {"path": quickjs}}
    return None


def base_options(js=False):
    """js: hand yt-dlp a JavaScript runtime. Without one (the default) yt-dlp reads YouTube as the clients that need
    no JavaScript: the same qualities, and much quicker (on a phone 3-4 s instead of 15, most of it the solving).
    _read_now reads again with one when YouTube held formats back."""
    opts = {"quiet": True, "no_warnings": True, "noprogress": True, "consoletitle": False, "logger": SilentLogger(),
            "sleep_interval_requests": 0.75,  # seconds between requests while reading, as in yt-dlp's "sleep" preset
            # a dropped connection continues where it stopped: yt-dlp's command line retries 10 times, but used as a
            # library it doesn't retry at all unless told (one dropped connection failed the whole download)
            "retries": 10, "fragment_retries": 10, "file_access_retries": 3,
            # ({} = none: yt-dlp's own default would look for deno on the PATH on every read)
            "js_runtimes": (js_runtime() or {}) if js else {}}
    ffmpeg = find_ffmpeg()
    if ffmpeg:
        opts["ffmpeg_location"] = ffmpeg
    return opts


def new_ydl(opts):
    """A YoutubeDL, with the app's own extractors in place of yt-dlp's broken ones (extractors.py). Every YoutubeDL
    the app makes comes from here."""
    return extractors.install(yt_dlp.YoutubeDL(opts))


def clean_error(err):
    """Turn yt-dlp's 'ERROR: [youtube] abc: Video unavailable. ...' into something readable."""
    msg = re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", str(err))  # (yt-dlp colours its errors when it thinks it's in a terminal)
    social = _social_error(msg)
    if social:
        return social
    if re.search(r"unable to obtain file audio codec", msg, re.I):
        return "This video has no sound, so there's no audio to save."
    if re.search(r"Unable to download webpage: HTTP Error 403", msg, re.I):  # (the listed sites' say their name)
        return ("The site refused the request (HTTP 403): it may be blocking downloads from this network for now, or "
                "the video is private or gone. Open it in the browser to check, or try again later.")
    msg = re.sub(r"^(ERROR:\s*)?(\[[^\]]+\]\s*)?([\w-]{6,}:\s*)?", "", msg.strip())
    msg = msg.replace("\n", " ").strip()
    # Drop yt-dlp's command-line advice (cookies, wiki links…): it doesn't apply in this app.
    msg = re.split(r"\s+(?:If the owner|Use --|See\s+https?://|Please report|Confirm you)", msg)[0].strip()
    return msg or "Unknown error"


twitter_name = False  # View > Twitter bird and name for X posts: the app says Twitter instead of X


def site_name(site):
    """A site's name as the app shows it ('' for other sites)."""
    return "Twitter" if site == "x" and twitter_name else SITE_NAMES.get(site, "")


SIGNINS_MENU = "File > Sign-ins"  # (the Android app's is "Menu > Sign-ins")


def signins_menu():
    """Where the sign-ins are set, as the menu names it."""
    return SIGNINS_MENU


def login_hint():
    return f"Sign in with {signins_menu()}."


def login_site_names():
    """'X, Instagram, TikTok, …, Iwara': the sites the sign-ins are used for (in the order of sites.SITES)."""
    names = [site_name(s.key) for s in sites.SITES if s.login]
    return ", ".join(names[:-1]) + " and " + names[-1] if len(names) > 1 else "".join(names)


def _error_site(msg):
    """The name of the site (not YouTube) an error from yt-dlp is about ('' when none or YouTube)."""
    key = sites.error_site(msg)
    return site_name(key) if key and key != "youtube" else ""


def _social_error(msg):
    """X / Instagram errors and reading the browser's logins, in plain words ("" for anything else)."""
    if re.search(r"could not copy .{0,40}cookie database", msg, re.I):
        return "The browser's sign-ins can't be read while it's open. Close the browser, then Retry."
    if re.search(r"failed to decrypt|app.bound|DPAPI", msg, re.I):
        return ("This browser keeps its sign-ins locked (Chrome and Edge do). Choose Firefox, or a cookies.txt "
                f"file, in {signins_menu()}.")
    if re.search(r"could not find .{0,40}cookies database|could not find .{0,20}browser", msg, re.I):
        return f"That browser isn't installed (or has no profile): choose another in {signins_menu()}."
    if re.search(r"does not look like a Netscape format cookies file", msg, re.I):
        return ("That file isn't a cookies.txt file (the Netscape format browser extensions export): choose another "
                f"in {signins_menu()}.")
    if re.search(r"cookies?.{0,30}(?:does not exist|not found|No such file)", msg, re.I):
        return f"The cookies.txt file isn't there anymore: choose it again in {signins_menu()}."
    site = _error_site(msg)
    if not site:
        return ""
    if sites.error_site(msg) not in SOCIAL:
        return _site_error(msg, sites.get(sites.error_site(msg)), site)
    if re.search(r"no video could be found|no video formats found|There's no video in this|Video #\d+ is unavailable",
                 msg, re.I):
        return "This post has no video."
    key = sites.error_site(msg)
    if _signin_refused(msg) and key in site_logins:
        return (f"{site} refused the sign-in, and the post isn't public. The account may be locked for now (check "
                f"it on {site}), or the sign-in expired: sign out of {site} and in again in {signins_menu()}.")
    if _signin_refused(msg) and (logins.get("browser") or logins.get("file")):
        where = f"in {logins['browser']}" if logins.get("browser") else "in the cookies.txt file"
        return (f"{site} refused the sign-in {where}, and the post isn't public. The account may be locked for "
                f"now (check it in the browser), or the sign-in expired: sign in to {site} again there (then export "
                f"the file again, if you use one), or change {signins_menu()}.")
    if re.search(r"log ?in|login|authenticat|cookies|empty media response|NSFW|age.restricted|protected", msg,
                 re.I):
        return (_signin_failed(key, site, "post") if _signed_in(key) else
                f"{site} only shows this when signed in (or the post is gone). {login_hint()}")
    if re.search(r"Requested tweet is unavailable|tweet.{0,20}(?:deleted|unavailable|suspended)|"
                 r"Post.{0,20}(?:not found|unavailable)|HTTP Error 404", msg, re.I):
        return "This post isn't there anymore (deleted, or the account is private or suspended)."
    return ""


def _signed_in(key):
    """Whether a sign-in goes with this site's requests (its own from the Android app, or the browser's / the file)."""
    return bool(site_logins.get(key) or logins.get("browser") or logins.get("file"))


def _signin_failed(key, name, what):
    """Signed in, and the site still wants a sign-in."""
    if key in site_logins:  # (the Android app's own sign-in for this site)
        return (f"{name} only shows this when signed in, and the sign-in didn't work: open the {what} on {name} to "
                f"check it's there for your account, or sign out of {name} and in again in {signins_menu()}.")
    return (f"{name} only shows this when signed in, and the sign-in didn't work: open the {what} in the browser "
            f"to check you're signed in there.")


def _site_error(msg, s, name):
    """The other listed sites' errors in plain words ("" for anything else)."""
    if re.search(r"IP address is blocked|not available in your (?:country|region)|geo.?restrict|"
                 r"in your country", msg, re.I):
        return f"{name} doesn't show this in your country (or on this network)."
    if s.login and re.search(r"log ?in|logged.in|sign.?in|authenticat|cookies|subscri|members|age.restricted|"
                             r"need.{0,20}account|private video", msg, re.I):
        return (_signin_failed(s.key, name, "video") if _signed_in(s.key) else
                f"{name} only shows this when signed in (or it's gone). {login_hint()}")
    if re.search(r"CERTIFICATE_VERIFY_FAILED|SSL: unable to obtain common name|SSL certificate problem|"
                 r"certificate verify failed", msg, re.I):  # (Rule34Video's DDoS guard on 2026-12-22)
        return (f"{name}'s secure connection failed: its certificate isn't valid (a problem on the site's side, or "
                f"something on this network is in the way). Try again later.")
    # (a page answered with 403 is the site refusing the app, mostly a bot check: SpankBang's whole site did that
    # from the user's network on 2026-12-22, and "isn't there anymore" sent the user looking for a gone video)
    if re.search(r"Unable to download webpage: HTTP Error 403", msg, re.I):
        return (f"{name} refused the request (HTTP 403): it may be blocking downloads from this network for now, "
                f"or the video is private or gone. Open it in the browser to check, or try again later.")
    if re.search(r"HTTP Error 40[34]|HTTP Error 410|has been (?:removed|deleted)|was deleted|no longer available|"
                 r"not available at the moment|video (?:not found|unavailable)|Not found\.", msg, re.I):
        return f"This video isn't on {name} anymore (removed, made private, or the link is wrong)."
    return ""


def block_reason(err):
    """Why YouTube refuses this computer for now, in a few words; "" when the error is about the video itself
    (such as "Sign in to confirm your age")."""
    msg = str(err)
    site = _error_site(msg)
    if site:
        if re.search(r"HTTP Error 429|too many requests|limiting requests|rate.?limit exceeded", msg, re.I):
            # ("rate-limit reached or login required": Instagram says that for posts that need a login too)
            return f"{site} is limiting requests for now"
        return ""
    other = _error_extractor(msg)
    if other and not other.startswith("youtube"):  # a site not listed in sites.py: never YouTube's words
        if re.search(r"HTTP Error 429|too many requests|try again later|limiting requests|rate.?limit", msg, re.I):
            name = "The site" if other == "generic" else other.capitalize()
            return f"{name} is limiting requests for now"
        return ""
    if re.search(r"confirm\s+you\W?(?:re| are)\s+not\s+a\s+bot", msg, re.I):
        return "YouTube wants to confirm you're not a bot"
    if re.search(r"try again later|rate-limited by YouTube|HTTP Error 429", msg, re.I):
        return "YouTube is limiting requests for now"
    return ""


def clean_text(s):
    """Text without half characters: an emoji cut in two (a Backspace in Tk's name box removes one half, some
    sites' titles end in one) can't be written as UTF-8, so a file with it in can't be saved. Whole pairs are
    joined again, halves left over are dropped."""
    if not isinstance(s, str) or not re.search(r"[\ud800-\udfff]", s):
        return s
    s = s.encode("utf-16", "surrogatepass").decode("utf-16", "surrogatepass")
    return re.sub(r"[\ud800-\udfff]", "", s)


def is_transient(err):
    """Whether a failed read is about the connection or the site's server for now (no internet, a timeout, HTTP
    5xx), not about the video: it can be read again later."""
    msg = str(err)
    return bool(re.search(
        r"getaddrinfo|Name or service not known|No address associated|nodename nor servname|timed? ?out|"
        r"Temporary failure|Connection (?:refused|reset|aborted)|Remote end closed|RemoteDisconnected|"
        r"No route to host|Network is unreachable|WinError 100(?:5[0-9]|6[0-5])|WinError 11001|"
        r"HTTP Error 5\d\d|SSL: |EOF occurred in violation|Unable to connect|Failed to establish|"
        r"IncompleteRead|ConnectionError|TransportError", msg, re.I))


# "[name]" tags yt-dlp puts in front of messages that aren't an extractor's (a site's) name
_TOOL_TAGS = {"download", "info", "merger", "ffmpeg", "hlsnative", "dashsegments", "http", "hls", "fixupm3u8",
              "fixupm4a", "fixupstretched", "fixupduplicatemoov", "extractaudio", "videoconvertor", "videoremuxer",
              "metadata", "embedthumbnail", "thumbnailsconvertor", "movefiles", "debug", "cookies"}


def _error_extractor(msg):
    """The yt-dlp extractor an error is from, lower case ('vimeo', 'generic', 'youtube:tab'), or ''."""
    for tag in re.findall(r"\[([\w:.-]+)\]", msg or ""):
        tag = tag.lower()
        if tag.split(":")[0] not in _TOOL_TAGS and not re.fullmatch(r"[\d.:-]+", tag):
            return tag.split(":")[0] if not tag.startswith("youtube") else tag
    return ""


def limit_key(url):
    """Which site a download of this link asks, for "that site is limiting requests": the site's key, 'youtube'
    for Spotify tracks (found and downloaded on YouTube), else the link's host."""
    key = site_of(url)
    if key == "spotify":
        return "youtube"
    if key:
        return key
    try:
        host = urllib.parse.urlsplit(split_part(url)[0] if isinstance(url, str) else "").hostname or ""
    except ValueError:
        host = ""
    return host[4:] if host.startswith("www.") else host


class SilentLogger:
    """yt-dlp prints errors to stderr even when quiet; errors reach us as exceptions anyway."""

    def debug(self, msg):
        pass

    info = warning = error = debug


def fmt_duration(seconds):
    if not seconds:
        return ""
    s = int(seconds)
    return f"{s // 3600}:{s // 60 % 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60}:{s % 60:02d}"


def fmt_bytes(n):
    if not n:
        return "?"
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


# ---- links ------------------------------------------------------------------
def classify_link(url):
    """'video', 'playlist', 'video_in_playlist' or 'other' (let yt-dlp decide)."""
    try:
        u = urllib.parse.urlparse(url.strip())
    except ValueError:
        return "other"
    host = (u.hostname or "").lower()
    qs = urllib.parse.parse_qs(u.query)
    if site_of(url) in SOCIAL:
        return post_kind(url)
    if host.endswith("youtu.be"):
        return "video_in_playlist" if "list" in qs else "video"
    if site_of(url) == "youtube":
        if u.path.startswith("/playlist"):
            return "playlist"
        if u.path.startswith(("/watch", "/shorts/", "/live/")) or "v" in qs:
            return "video_in_playlist" if "list" in qs else "video"
        if u.path.startswith(("/@", "/channel/", "/c/", "/user/")):
            return "playlist"
    if site_of(url) == "spotify":
        kind = spotify.parse(url)[0]
        # (a podcast gets a card that says it can't be downloaded; a share link is opened when it's read)
        return "video" if kind in ("track",) + spotify.PODCAST else "playlist" if kind else "other"
    if site_of(url):  # another listed site: yt-dlp's extractor says whether it's a list (a channel, a set, a model…)
        ie = sites.extractor_of(url)
        kind = getattr(ie, "_RETURN_TYPE", None) if ie else None
        # (a listed site yt-dlp has no extractor for, Threads: the app's own reader says)
        return ("playlist" if kind == "playlist" else "video" if kind == "video"
                else extractors.kind_of(url) or "other")
    return extractors.kind_of(url) or "other"  # (the app's own readers for sites yt-dlp doesn't know)


def playlist_url(url):
    """https://www.youtube.com/playlist?list=... for a watch?v=..&list=.. link."""
    try:
        qs = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
    except ValueError:
        return url
    lid = qs.get("list", [None])[0]
    return f"https://www.youtube.com/playlist?list={lid}" if lid else url


def video_url(url):
    """Strip the playlist part from a video link."""
    try:
        u = urllib.parse.urlparse(url)
        qs = urllib.parse.parse_qs(u.query)
        host = u.hostname
    except ValueError:
        return url
    if host and host.endswith("youtu.be"):
        return f"https://youtu.be{u.path}"
    if "v" in qs:
        return f"https://www.youtube.com/watch?v={qs['v'][0]}"
    return url


# ---- sites -------------------------------------------------------------------
# (the list, with each site's names, badge and what it has: sites.py; share mirrors of X / Instagram posts are in it)
SITE_NAMES = {s.key: s.name for s in sites.SITES}
SOCIAL = ("x", "instagram")  # posts: one or more videos, no title; logins may be needed


def site_of(url):
    """The site of a link: 'youtube', 'x', 'instagram', 'soundcloud', 'pornhub'… (sites.SITES), or '' for any other
    site (yt-dlp may still know it)."""
    if not isinstance(url, str):
        return ""
    return sites.site_of(split_part(url)[0])


def site_info(url):
    """The sites.Site of a link, None for other sites."""
    return sites.get(site_of(url))


DEFAULT_SITES = sites.OWN_DEFAULTS  # the sites with their own defaults ('other': every other site)


def defaults_key(site):
    """Whose defaults a site's videos start with: its own, or 'other' (the defaults of every other site)."""
    return site if site in DEFAULT_SITES else sites.OTHER


def defaults_name(key):
    return "Other sites" if key == sites.OTHER else site_name(key)


def site_extras(site):
    """Whether a site's videos can have chapters and subtitles (sites not listed: maybe, so yes)."""
    s = sites.get(site)
    return s.extras if s else True


def site_modes(site):
    """The modes a site's cards offer (SoundCloud: Audio only; posts: no Chapters only)."""
    s = sites.get(site)
    if s and s.modes:
        return [m for m in MODES if m in s.modes]
    return list(MODES) if site_extras(site) else [m for m in MODES if m != CHAPTERS_ONLY]


def fit_mode(site, mode):
    """A mode the site has (from defaults copied from another site's)."""
    modes = site_modes(site)
    if mode in modes:
        return mode
    return "Video + audio" if "Video + audio" in modes else modes[0]


def site_qualities(site):
    s = sites.get(site)
    return s.steps if s else sites.VIDEO_STEPS


# TNAFlix / EMPFlix pages in another language: tnaflix.com/es/<category>/<name>/video123. yt-dlp's readers only know
# tnaflix.com/<category>/<name>/video123; the language folder sent it to its generic reader, which took the page's
# <video> tags: the title got a " (1)" ("Rondo Duo - Fortissimo at Dawn (1)"), with no qualities or length (user,
# 2026-12-22, on the phone).
_LANGUAGE_FOLDER = re.compile(r"^(https?://(?:www\.)?(?:tnaflix|empflix)\.com)/[a-z]{2}(?:-[a-z]{2,4})?(/[^/]+/[^/]+/video\d+)",
                              re.IGNORECASE)


def social_url(url):
    """An X or Instagram post's own link: mirrors and mobile hosts to the site itself, without tracking parts
    (?s=20&t=…, ?igsh=…), so the same post pasted twice is the same link. Spotify links to the plain track /
    album / playlist; TNAFlix / EMPFlix links lose a language folder (_LANGUAGE_FOLDER)."""
    url = _LANGUAGE_FOLDER.sub(r"\1\2", url.strip()) if isinstance(url, str) else url
    site = site_of(url)
    if site == "spotify":  # (open.spotify.com/intl-de/track/…?si=…, spotify:track:… -> open.spotify.com/track/…)
        return spotify.canonical(url)
    if site not in SOCIAL:
        return url
    u = urllib.parse.urlparse(url.strip())
    host = "x.com" if site == "x" else "www.instagram.com"
    path = u.path
    if site == "x":
        m = re.match(r"(/[^/]+/status/\d+|/i/(?:web/)?status/\d+)(/video/\d+)?", path)
        path = (m.group(1) + (m.group(2) or "")) if m else path
    else:
        m = re.match(r"(?:/[\w.]+)?/(p|reels?|tv)/([\w-]+)", path)
        path = f"/{'reel' if m.group(1) == 'reels' else m.group(1)}/{m.group(2)}/" if m else path
    return urllib.parse.urlunparse(("https", host, path, "", "", u.fragment))


def post_kind(url):
    """For X / Instagram: 'video' (a post), 'other' (a profile, a story… : let yt-dlp try)."""
    site = site_of(url)
    if site not in SOCIAL:
        return "other"
    path = urllib.parse.urlparse(url.strip()).path  # (site_of read it, so it can be read)
    if site == "x" and re.search(r"/status/\d+", path):
        return "video"
    if site == "instagram" and re.search(r"/(?:p|reels?|tv)/[\w-]+", path):
        return "video"
    return "other"


# A post with several videos becomes one card per video: the post's link + "#video-2" (its 2nd video). yt-dlp gets
# the post and playlist_items; browsers ignore the part after #, so the link still opens the post.
PART = "#video-"


def split_part(url):
    """(post link, which video 1…) or (url, None)."""
    m = re.search(re.escape(PART) + r"(\d+)$", url or "")
    return (url[:m.start()], int(m.group(1))) if m else (url, None)


def part_url(url, n):
    return f"{split_part(url)[0]}{PART}{n}"


class MultiVideo(Exception):
    """The post has several videos: urls (one per video, each read already) and their infos."""

    def __init__(self, urls, infos):
        super().__init__(f"This post has {len(urls)} videos.")
        self.urls, self.infos = urls, infos


# Signing in, for the sites that show some videos only to signed-in people (sites.Site.login: X, Instagram, TikTok,
# Facebook, Threads, Twitch, Niconico, Iwara; YouTube is never sent the logins): the browser's own (yt-dlp reads its cookies),
# or a cookies.txt file. Set by the app from its settings.
BROWSERS = ["Firefox", "Chrome", "Edge", "Brave", "Opera", "Vivaldi", "Chromium"]
logins = {"browser": "", "file": ""}
# The Android app signs in to each site on its own page: site key -> that site's cookies.txt (used before `logins`).
site_logins = {}


def login_options(url):
    s = site_info(url)
    if s is None or not s.login:
        return {}
    own = site_logins.get(s.key)
    if own:
        if not os.path.isfile(own):
            raise RuntimeError(f"The {s.name} sign-in is gone: sign in again in {signins_menu()}.")
        return {"cookiefile": own}
    if logins.get("file"):
        if not os.path.isfile(logins["file"]):  # (yt-dlp would go on without it, and say a login is needed)
            raise RuntimeError(f"The cookies.txt file isn't there anymore: choose it again in {signins_menu()}.")
        return {"cookiefile": logins["file"]}
    if logins.get("browser"):
        return {"cookiesfrombrowser": (logins["browser"].lower(),)}
    return {}


def social_title(raw, n=None, count=None):
    """Posts have no title: 'Name - the first words of the text'; '(2 of 3)' for one video of several."""
    name = raw.get("uploader") or raw.get("channel") or raw.get("uploader_id") or ""
    text = raw.get("description") or ""
    text = re.sub(r"https?://t\.co/\S+", "", text)  # X's own short links at the end
    line = next((ln.strip() for ln in text.splitlines() if ln.strip()), "")
    line = re.sub(r"\s+", " ", line)
    if len(line) > 90:
        line = line[:90].rsplit(" ", 1)[0].rstrip(" ,.;:-") + "…"
    title = " - ".join(x for x in (name, line) if x) or raw.get("title") or raw.get("id") or "Video"
    if n and count and count > 1:
        title += f" ({n} of {count})"
    elif n:  # (read on its own: how many the post has isn't known)
        title += f" (video {n})"
    return title


# ---- info -------------------------------------------------------------------
@dataclass
class Entry:
    """One row of a playlist (flat info: no formats yet)."""
    index: int
    video_id: str
    url: str
    title: str
    channel: str = ""
    duration: float = 0
    unavailable: str = ""  # "" when fine, else Private / Deleted / Unavailable / Members only…
    thumb: str = ""  # the site's thumbnail (other sites than YouTube, when the list has one)
    youtube: bool = True  # a YouTube video (its thumbnail is known from its id)

    @property
    def poster_episode(self):
        """Resolve the poster on demand, only for visible Todo Anime rows."""
        if not self.unavailable and not self.thumb and self.url and extractors.TodoAnimeIE.suitable(self.url):
            return self.url
        return None

    @property
    def thumb_url(self):
        if self.thumb:
            return self.thumb
        return f"https://i.ytimg.com/vi/{self.video_id}/mqdefault.jpg" if self.video_id and self.youtube else None


@dataclass
class Playlist:
    title: str
    channel: str
    entries: list = field(default_factory=list)
    note: str = ""  # what the list is missing, to tell the user ('' when it's complete as far as known)

    @property
    def available(self):
        return [e for e in self.entries if not e.unavailable]


@dataclass
class VideoInfo:
    video_id: str
    url: str
    title: str
    channel: str
    duration: float
    heights: list  # available video heights, highest first
    audio_tracks: list  # [(language code or None, label)], more than one only for dubbed videos
    thumb_url: str = None
    full: bool = True  # False: only what a playlist tells; qualities and audio languages aren't known yet
    chapters: int = None  # how many chapters the video has; None: not known (not read yet)
    subtitles: list = None  # [(language code, name)] uploaded by the creator; None: not known (not read yet)

    @property
    def gif(self):
        """An X GIF: a short silent loop, so only "Video only" makes sense (its thumbnail says what it is)."""
        return "/tweet_video_thumb/" in (self.thumb_url or "")


COMMON_HEIGHTS = (2160, 1440, 1080, 720, 480, 360)  # offered until the video is read


def light_info(entry):
    """What's needed to queue a playlist video without asking YouTube about it."""
    # Todo Anime lists only the series cover. Read selected episodes for their own posters and formats.
    if extractors.TodoAnimeIE.suitable(entry.url):
        return None
    return VideoInfo(entry.video_id, entry.url, entry.title, entry.channel, entry.duration, list(COMMON_HEIGHTS),
                     [(None, "Default")], entry.thumb_url, full=False)


def _availability_label(entry):
    title = (entry.get("title") or "").strip().lower()
    if title in UNAVAILABLE_TITLES:
        return UNAVAILABLE_TITLES[title]
    avail = entry.get("availability")
    return {
        "private": "Private",
        "premium_only": "Premium only",
        "subscriber_only": "Members only",
        "needs_auth": "Sign-in required",
    }.get(avail, "")


PLAYLIST_MAX = 2000  # entries read from a channel or a site's list (some sites' lists go on for tens of thousands)


def fetch_playlist(url):
    if site_of(url) == "spotify":
        return _spotify_playlist(url)
    opts = dict(base_options(), extract_flat="in_playlist", skip_download=True, ignoreerrors=True,
                **login_options(url))
    if site_of(url) != "youtube":
        opts["playlistend"] = PLAYLIST_MAX
    with new_ydl(opts) as ydl:
        info = ydl.extract_info(url, download=False)
    if not info:
        raise RuntimeError("Couldn't read this playlist.")
    if info.get("_type", "video") == "video" and info.get("formats"):  # one video after all
        e = {k: info.get(k) for k in ("id", "title", "channel", "uploader", "duration", "thumbnail")}
        info = {"title": info.get("title"), "entries": [dict(e, url=info.get("webpage_url") or url)]}
    entries = []
    for i, e in enumerate(info.get("entries") or [], 1):
        if not e:  # yt-dlp gives None for entries it couldn't read at all
            entries.append(Entry(i, "", "", "Unreadable entry", unavailable="Unavailable"))
            continue
        vid = str(e.get("id") or "")
        ie_link = e.get("url") or "https://www.youtube.com/"
        youtube = (e.get("ie_key") or e.get("extractor_key") or "Youtube").startswith("Youtube") and (
            site_of(ie_link) == "youtube" or not re.match(r"https?://", ie_link))  # (older yt-dlp: a bare video id)
        link = e.get("url") or e.get("webpage_url") or (f"https://www.youtube.com/watch?v={vid}" if vid and youtube
                                                        else "")
        if link and not re.match(r"https?://", link) and youtube:
            link = f"https://www.youtube.com/watch?v={link}"
        thumbs = [t.get("url") for t in e.get("thumbnails") or [] if isinstance(t, dict) and t.get("url")]
        entries.append(Entry(
            index=i,
            video_id=vid,
            url=link,
            title=e.get("title") or vid or "Untitled",
            channel=e.get("channel") or e.get("uploader") or "",
            duration=e.get("duration") or 0,
            unavailable=_availability_label(e),
            thumb="" if youtube else (e.get("thumbnail") or (thumbs[-1] if thumbs else "")),
            youtube=youtube,
        ))
    return Playlist(info.get("title") or "Playlist", info.get("channel") or info.get("uploader") or "", entries)


def _audio_tracks(formats):
    tracks = {}
    for f in formats:
        if f.get("vcodec") not in (None, "none") or f.get("acodec") in (None, "none"):
            continue
        lang = f.get("language")
        note = (f.get("format_note") or "").split(",")[0].strip()
        label = note if note and not re.fullmatch(r"(low|medium|high|ultralow|\d+k)", note, re.I) else (lang or "Default")
        # "English (US) original (default)" -> "English (US) · original"
        label = re.sub(r"\s*\(default\)", "", label, flags=re.I)
        label = re.sub(r"\s+original\b", " · original", label, flags=re.I).strip()
        if lang not in tracks or "original" in label.lower():
            tracks[lang] = label
    if len(tracks) <= 1:
        return [(None, "Default")]
    # Original track first, then alphabetically.
    return sorted(tracks.items(), key=lambda kv: (0 if "original" in kv[1].lower() else 1, kv[1]))


# ---- stream links (HLS .m3u8) ------------------------------------------------
# yt-dlp reads an .m3u8 link with its generic extractor. AES-128 streams carry the URL of their key; when that URL
# doesn't give it (the site only hands it to its own player), the key the user has replaces it (generic:hls_key).
# Real DRM (Widevine, FairPlay, PlayReady, SAMPLE-AES) stays refused by yt-dlp. Some sites only serve their streams
# with their page as Referer. Kept here by link, so the read, the download, the cutter and the preview all use them.
_streams = {}  # link -> {"key": hex, "iv": hex, "referer": url, "name": title}
_streams_lock = threading.Lock()


def is_stream_link(url):
    try:
        return urllib.parse.urlparse(url.strip()).path.lower().endswith(".m3u8")
    except ValueError:
        return False


def parse_key(text):
    """An AES key as hex: from hex text (0x… allowed) or from a key file (16 raw bytes, or hex text in it).
    Raises ValueError with a readable message."""
    text = (text or "").strip().strip('"')
    if not text:
        return ""
    if os.path.isfile(text):
        with open(text, "rb") as f:
            data = f.read(200)
        if len(data) == 16:  # the key itself, as HLS servers give it out
            return data.hex()
        # else hex text (32 hex digits, with or without a line break; a UTF-16 file from Notepad too)
        for enc in ("utf-16",) if data[:2] in (b"\xff\xfe", b"\xfe\xff") else ("utf-8-sig",):
            text = data.decode(enc, "replace").strip()
    text = re.sub(r"[\s:]", "", text)  # (written as "01 23 45…" or "01:23:45…")
    hexed = text[2:] if text.lower().startswith("0x") else text
    if not re.fullmatch(r"[0-9a-fA-F]+", hexed or "-"):
        raise ValueError("The key must be hex (like 0123456789abcdef0123456789abcdef) or a .key file.")
    if len(hexed) != 32:
        raise ValueError(f"The key has {len(hexed) / 2:g} bytes; AES-128 keys have 16 (32 hex digits).")
    return hexed.lower()


def parse_iv(text):
    text = (text or "").strip()
    hexed = text[2:] if text.lower().startswith("0x") else text
    if not hexed:
        return ""
    if not re.fullmatch(r"[0-9a-fA-F]{1,32}", hexed):
        raise ValueError("The IV must be up to 32 hex digits (most streams don't need one: the playlist has it).")
    return hexed.lower().zfill(32)


def set_stream(url, opts):
    """Remember a stream link's key / IV / Referer (None or empty: none). A change forgets what was read."""
    opts = {k: v for k, v in (opts or {}).items() if k in ("key", "iv", "referer", "name") and v}
    with _streams_lock:
        old = _streams.get(url)
        if opts:
            _streams[url] = opts
        else:
            _streams.pop(url, None)
    if old != (opts or None):
        forget_read(url)


def stream_options(url):
    with _streams_lock:
        return dict(_streams.get(url) or {})


STREAM_MENU = "right-click the card > Stream key and Referer"
_PLAIN_NAMES = {"", "index", "master", "playlist", "prog_index", "chunklist", "manifest", "main", "video", "stream",
                "hls", "media", "live", "output", "out"}


def stream_title(url, title):
    """A stream link's title: the name given in the app, else yt-dlp's (the file name, often just "index"), else
    the folder the playlist is in, else the site."""
    name = stream_options(url).get("name")
    if name:
        return name
    if (title or "").strip().lower() not in _PLAIN_NAMES:
        return title
    u = urllib.parse.urlparse(url)
    parts = [urllib.parse.unquote(p) for p in u.path.split("/")[:-1] if p]
    for part in reversed(parts):
        if part.lower() not in _PLAIN_NAMES and not re.fullmatch(r"[\da-f-]{16,}|\d+p?|v\d+", part, re.I):
            return part
    return u.hostname or "Stream"


def _stream_encrypted(raw, url):
    """Whether the stream's media playlist says it's AES-128 encrypted (asked only after a failed download)."""
    urls = [f.get("url") for f in raw.get("formats") or [] if str(f.get("protocol", "")).startswith("m3u8")]
    try:
        with new_ydl(dict(base_options(), **_stream_ydl_options(url))) as ydl:
            text = ydl.urlopen((urls or [raw.get("url") or url])[-1]).read(500_000).decode("utf-8", "replace")
        return "METHOD=AES-128" in text
    except Exception:
        return False


def stream_error(ex, url, raw=None):
    """What went wrong with a stream link, when it's about its key or Referer (else None)."""
    msg, o = str(ex), stream_options(url)
    if raw is None and re.search(r"HTTP Error 40[13]", msg) and not o.get("referer"):
        return (f"The site refused the stream ({re.search(r'HTTP Error 40[13]', msg)[0]}). A stream that only "
                f"plays on the site's own page needs that page as Referer: {STREAM_MENU}.")
    if o.get("key") and re.search(r"Invalid data found|Error opening input|Failed to read|could not find codec", msg,
                                  re.I):
        return "The key didn't decrypt the stream: check the key (and the IV, if you gave one)."
    if (raw is not None and not o.get("key") and re.search(r"HTTP Error \d{3}|unable to download", msg, re.I)
            and _stream_encrypted(raw, url)):
        why = re.search(r"HTTP Error \d{3}", msg)
        return (f"The stream is encrypted and its key couldn't be downloaded{f' ({why[0]})' if why else ''}. "
                f"If you have the key, add it: {STREAM_MENU}.")
    return None


def _stream_ydl_options(url):
    o = stream_options(url) if url else {}
    opts = {}
    if o.get("key"):
        opts["extractor_args"] = {"generic": {"hls_key": [o["key"]] + ([o["iv"]] if o.get("iv") else [])}}
    if o.get("referer"):
        u = urllib.parse.urlparse(o["referer"])
        opts["http_headers"] = {"Referer": o["referer"]}
        if u.scheme and u.netloc:
            opts["http_headers"]["Origin"] = f"{u.scheme}://{u.netloc}"
    return opts


# ---- reading videos ----------------------------------------------------------
# Too many requests make YouTube answer "Sign in to confirm you're not a bot". So each video is read once and kept
# for the cutter and the download, and reads start 2-4 s apart. A read takes ~3 s by itself, so the next one starts
# without waiting for it (at most READ_AT_ONCE going per site); each site has its own lane.
READ_GAP = (2.0, 4.0)  # seconds between the starts of two reads on one site
READ_AT_ONCE = 3
READ_KEEP = 2 * 3600  # the stream links in it stop working after some hours
READ_MAX = 40
_reads = OrderedDict()  # key -> (time read, info)
_reads_lock = threading.Lock()


class _Lane:
    """A site's reads start in the order their tickets were taken (a Lock or Semaphore lets waiting threads go in
    any order, so the cards loaded in a jumbled order)."""

    def __init__(self):
        self.cond = threading.Condition()
        self.waiting = deque()  # tickets, first come first served
        self.going = 0
        self.next = 0.0


_lanes = {}
_lanes_lock = threading.Lock()


def _lane(url):
    with _lanes_lock:
        return _lanes.setdefault(site_of(split_part(url)[0]) or "other", _Lane())


def read_ticket(url):
    """A place in the line of the url's site. Take it when the order is decided (the loader picking the next card),
    then pass it to fetch_video."""
    lane = _lane(url)
    ticket = object()
    with lane.cond:
        lane.waiting.append(ticket)
    return ticket


def _drop_ticket(lane, ticket):
    with lane.cond:
        try:
            lane.waiting.remove(ticket)
        except ValueError:
            pass
        lane.cond.notify_all()


def _read_key(url):
    base, part = split_part(url)
    site = site_of(base)
    if site in SOCIAL:
        path = urllib.parse.urlparse(base).path
        m = re.search(r"/status/(\d+)" if site == "x" else r"/(?:p|reels?|tv)/([\w-]+)", path)
        if m:
            return f"{site}:{m.group(1)}" + (f"#{part}" if part else "")
    if site == "spotify":
        kind, sid = spotify.parse(base)
        if kind:
            return f"spotify:{kind}:{sid}"
    try:
        u = urllib.parse.urlparse(url)
        host = (u.hostname or "").lower()
    except ValueError:  # (not a link that can be read: yt-dlp will say so)
        return url
    if host.endswith("youtu.be"):
        return "yt:" + u.path.strip("/")
    if host.endswith("youtube.com"):
        v = urllib.parse.parse_qs(u.query).get("v")
        m = re.match(r"/(?:shorts|live|embed)/([\w-]+)", u.path)
        if v or m:
            return "yt:" + (v[0] if v else m.group(1))
    return url


def cached_read(url):
    with _reads_lock:
        hit = _reads.get(_read_key(url))
    return hit[1] if hit and time.time() - hit[0] < READ_KEEP else None


def forget_read(url):
    with _reads_lock:
        hit = _reads.get(_read_key(url))
        for k in [k for k, v in _reads.items() if hit and v[1] is hit[1]]:
            del _reads[k]
    if hit and hit[1].get("spotify_url") and hit[1].get("webpage_url"):  # (and the YouTube read it was made from)
        forget_read(hit[1]["webpage_url"])


signin_refused = set()  # sites that refused the chosen sign-in while the post itself was public


def _signin_refused(ex):
    """Instagram answers 401 or 400 to every request made with the sign-in of a locked account (or an expired
    session), even for public posts, which read fine without it."""
    return bool(re.search(r"HTTP Error 40[01]|Unauthorized|Bad Request", str(ex), re.I))


def read_raw(url, cancelled=None, ticket=None):
    """yt-dlp's info about a video (don't change it), read now or kept from a recent read."""
    lane = _lane(url)
    raw = cached_read(url)
    if raw is not None:
        if ticket is not None:
            _drop_ticket(lane, ticket)
        return raw
    if ticket is None:
        ticket = read_ticket(url)
    raw = _wait_turn(lane, ticket, cancelled, lambda: cached_read(url))
    if raw is not None:
        return raw
    try:
        try:
            if site_of(url) == "spotify":
                return _read_spotify(url, cancelled)
            return _read_now(url)
        except (DownloadCancelled, MultiVideo, IsPlaylist):
            raise
        except Exception as ex:
            better = is_stream_link(url) and stream_error(ex, url)
            if better:
                raise RuntimeError(better) from ex
            raise
    finally:
        _end_turn(lane)


def _wait_turn(lane, ticket, cancelled=None, cached=None):
    """Wait for the ticket's turn in its lane, then hold one of the lane's places (give it back with _end_turn).
    Returns what cached() gives instead, without a place, when another read brought it meanwhile."""
    try:
        with lane.cond:
            while True:
                if cancelled and cancelled():
                    raise DownloadCancelled("Cancelled")
                if lane.waiting and lane.waiting[0] is ticket:
                    hit = cached() if cached else None  # read by someone else meanwhile: no need to wait
                    if hit is not None:
                        return hit
                    if lane.going < READ_AT_ONCE and time.monotonic() >= lane.next:
                        lane.waiting.popleft()
                        lane.going += 1
                        lane.next = time.monotonic() + random.uniform(*READ_GAP)
                        lane.cond.notify_all()
                        return None
                lane.cond.wait(0.1)
    finally:
        _drop_ticket(lane, ticket)  # (gone already when it got its turn)


def _end_turn(lane):
    with lane.cond:
        lane.going -= 1
        lane.cond.notify_all()


class IsPlaylist(Exception):
    """A link read as one video turned out to be a list (a channel, an album, a set): the app opens the playlist
    picker for it instead."""

    def __init__(self, url):
        super().__init__("This link is a playlist, not a single video.")
        self.url = url


# ---- Spotify ---------------------------------------------------------------------
# Spotify's audio is DRM-protected: a Spotify track is downloaded from YouTube, the same recording found by a search
# (spotify.py tells which result it is), with Spotify's title, artists, album, date and cover in the file.
SPOTIFY_RESULTS = 6  # YouTube results looked at per search
_spotify_picks = {}  # Spotify track id -> YouTube video id found for it (kept while the app runs)


def _youtube_search(query, cancelled=None):
    """YouTube's search results for a query (flat: titles, channels, lengths), in YouTube's lane."""
    lane = _lane("https://www.youtube.com/")
    _wait_turn(lane, read_ticket("https://www.youtube.com/"), cancelled)
    try:
        opts = dict(base_options(), skip_download=True, extract_flat="in_playlist", ignoreerrors=True)
        with new_ydl(opts) as ydl:
            info = ydl.extract_info(f"ytsearch{SPOTIFY_RESULTS}:{query}", download=False) or {}
        return [e for e in info.get("entries") or [] if e]
    finally:
        _end_turn(lane)


YTM_SEARCH = "https://music.youtube.com/youtubei/v1/search?prettyPrint=false"
YTM_SONGS = "EgWKAQIIAWoKEAoQAxAEEAkQBQ=="  # (the songs section, as yt-dlp's YoutubeMusicSearchURL asks for it)
YTM_CLIENT = {"clientName": "WEB_REMIX", "clientVersion": "1.20260707.12.00", "hl": "en"}


def _ytmusic_search(query, cancelled=None):
    """YouTube Music's song results for a query, in YouTube's lane: [{id, title, artists, channel, album,
    duration, catalog: True}]. These are the labels' own uploads (what the artist's "Topic" channel has), with the
    album they're on. [] when the search can't be read (YouTube Music changed): the YouTube search still runs."""
    from yt_dlp.networking import Request
    lane = _lane("https://www.youtube.com/")
    _wait_turn(lane, read_ticket("https://www.youtube.com/"), cancelled)
    try:
        body = json.dumps({"context": {"client": YTM_CLIENT}, "query": query, "params": YTM_SONGS}).encode()
        with new_ydl(base_options()) as ydl:
            data = json.loads(ydl.urlopen(Request(YTM_SEARCH, data=body, headers={
                "Content-Type": "application/json", "Origin": "https://music.youtube.com"})).read())
    except Exception:
        return []
    finally:
        _end_turn(lane)
    return [r for r in map(_ytmusic_row, _music_rows(data)) if r][:SPOTIFY_RESULTS]


def _music_rows(d):
    if isinstance(d, dict):
        if "musicResponsiveListItemRenderer" in d:
            yield d["musicResponsiveListItemRenderer"]
        for v in d.values():
            yield from _music_rows(v)
    elif isinstance(d, list):
        for v in d:
            yield from _music_rows(v)


def _ytmusic_row(r):
    """One song row: the title column, then "Artist & Artist • Album • 3:24" (each name a link to its page)."""
    try:
        cols = [c["musicResponsiveListItemFlexColumnRenderer"]["text"].get("runs") or []
                for c in r.get("flexColumns") or []]
        vid = (r.get("playlistItemData") or {}).get("videoId")
        if not vid or not cols:
            return None
        artists, album, duration = [], "", None
        for run in cols[1] if len(cols) > 1 else []:
            text = run.get("text") or ""
            page = (((run.get("navigationEndpoint") or {}).get("browseEndpoint") or {})
                    .get("browseEndpointContextSupportedConfigs") or {}).get(
                "browseEndpointContextMusicConfig", {}).get("pageType", "")
            if page.endswith("_ARTIST") or page.endswith("_USER_CHANNEL"):
                artists.append(text)
            elif page.endswith("_ALBUM"):
                album = text
            elif re.fullmatch(r"\d+(?::\d\d){1,2}", text.strip()):
                duration = parse_time(text.strip())
        return {"id": vid, "title": "".join(x.get("text") or "" for x in cols[0]), "artists": artists,
                "channel": " & ".join(artists), "album": album, "duration": duration, "catalog": True}
    except (AttributeError, KeyError, TypeError, ValueError):
        return None


def _read_spotify(url, cancelled=None):
    """A Spotify track: Spotify's details, the YouTube upload that is that recording (searched for, then read in
    YouTube's lane), and the two merged (spotify.merge)."""
    link = spotify.resolve(url)  # (a spotify.link share link: where it leads)
    kind, tid = spotify.parse(link)
    if kind in spotify.PODCAST:
        raise RuntimeError(spotify.PODCAST_ERROR)
    if kind != "track":
        raise IsPlaylist(link)
    t = spotify.track(tid)
    who = ", ".join(t["artists"])
    tried, last, seen = set(), None, {}
    known = _spotify_picks.get(tid)
    picks = [known] if known else []
    # YouTube Music first: its song results are the labels' own uploads, with artists, album and length to check;
    # then YouTube's search (other people's uploads too) when it has nothing that is the track
    searches = [(_ytmusic_search, spotify.music_query(t))] + [(_youtube_search, q) for q in spotify.queries(t)]
    for n, step in enumerate([None] + searches):
        if step is not None:
            if cancelled and cancelled():
                raise DownloadCancelled("Cancelled")
            search, query = step
            for e in search(query, cancelled):
                seen.setdefault(e.get("id"), e)
            found = spotify.candidates(t, [e for k, e in seen.items() if k not in tried])
            if found and not spotify.official(t, found[0]) and n < len(searches):
                continue  # (only other people's uploads so far: the next search may find the artist's own)
            picks = [e["id"] for e in found]
        for vid in picks[:3]:
            if vid in tried:
                continue
            tried.add(vid)
            try:
                yt = read_raw(f"https://www.youtube.com/watch?v={vid}", cancelled)
            except DownloadCancelled:
                raise
            except Exception as ex:  # (unplayable here: members only, removed, not in this country…)
                if block_reason(ex):
                    raise
                last = ex
                continue
            _spotify_picks[tid] = vid
            raw = spotify.merge(yt, t, spotify.track_url(tid))
            _keep(url, raw)
            return raw
    if last is not None:
        raise RuntimeError(f"The YouTube uploads of “{t['title']}” by {who or 'its artist'} can't be played here: "
                           f"{clean_error(last)}")
    raise RuntimeError(f"Couldn't find “{t['title']}”{' by ' + who if who else ''} on YouTube (no upload with its "
                       "title, artist and length).")


def _spotify_playlist(url):
    c = spotify.collection(url)
    entries = []
    for i, t in enumerate(c["tracks"], 1):
        who = ", ".join(t["artists"])
        # (no YouTube thumbnail from a Spotify id: the track's or the list's Spotify picture)
        entries.append(Entry(index=i, video_id=t["id"], url=spotify.track_url(t["id"]),
                             title=f"{who} - {t['title']}" if who and t["title"] else t["title"] or "Unknown track",
                             channel=who, duration=t["duration"] or 0,
                             unavailable="" if t.get("playable", True) else "Not available",
                             thumb=t.get("cover") or c.get("cover") or "", youtube=False))
    title = c["title"] + (" (popular tracks)" if c["kind"] == "artist" else "")
    return Playlist(title, c["owner"] if c["kind"] != "artist" else c["title"], entries, note=c.get("note") or "")


class _WarningsKept(SilentLogger):
    def __init__(self):
        self.warnings = []

    def warning(self, msg):
        self.warnings.append(str(msg))


# What yt-dlp says when YouTube's clients that need no JavaScript held formats back ("No supported JavaScript
# runtime could be found" is said on every read without one, and means nothing by itself)
_HELD_BACK = ("formats may be missing", "Requested format is not available", "No video formats found",
              "not available on this app", "Only images are available")


def _held_back(text):
    return any(m in text for m in _HELD_BACK) and "No supported JavaScript runtime" not in text


def _x_without_media(url):
    """An X post's link without its /video/N ending (None when it isn't such a link)."""
    base, part = split_part(url)
    if site_of(base) != "x":
        return None
    u = urllib.parse.urlparse(base)
    path = re.sub(r"/video/\d+/?$", "", u.path)
    if path == u.path:
        return None
    plain = urllib.parse.urlunparse(u._replace(path=path))
    return part_url(plain, part) if part else plain


def _read_now(url):
    """One read from the site (read_raw decides when). YouTube is read without a JavaScript runtime first, and again
    with one (when there is one) only if YouTube held formats back."""
    if site_of(split_part(url)[0]) != "youtube":
        try:
            return _read_once(url)
        except (DownloadCancelled, MultiVideo, IsPlaylist):
            raise
        except Exception as ex:
            # X: a GIF's own link ends in /video/1 like a video's (what the X app's Share gives), and yt-dlp then
            # refuses it ("Media #1 is not a video"); the post's plain link gives the GIF
            plain = _x_without_media(url)
            if not (plain and "is not a video" in str(ex)):
                raise
            return _read_once(plain)
    kept = _WarningsKept()
    try:
        raw = _read_once(url, logger=kept)
    except (DownloadCancelled, MultiVideo, IsPlaylist):
        raise
    except Exception as ex:
        if not (_held_back(str(ex)) and js_runtime()):
            raise
        return _read_once(url, js=True)
    if any(_held_back(w) for w in kept.warnings) and js_runtime():
        try:
            return _read_once(url, js=True)
        except (DownloadCancelled, MultiVideo, IsPlaylist):
            raise
        except Exception:
            _keep(url, raw, raw.get("webpage_url"))  # (the first read is still good, if short of a few formats)
    return raw


def _read_once(url, js=False, logger=None):
    """One read: js hands yt-dlp the JavaScript runtime, logger gets its warnings."""
    base, part = split_part(url)
    social = site_of(base) in SOCIAL
    signin = login_options(base)
    # (writesubtitles: some sites' extractors only look for subtitles when asked; nothing is written by a read)
    opts = dict(base_options(js), skip_download=True, noplaylist=True, writesubtitles=True, **signin)
    if logger is not None:
        opts["logger"] = logger
    opts.update(_stream_ydl_options(base))  # (a stream link's key and Referer)
    if part:
        opts.update(noplaylist=False, playlist_items=str(part))
    with new_ydl(opts) as ydl:
        try:
            info = ydl.extract_info(base, download=False)
        except Exception as ex:
            if not (signin and _signin_refused(ex)):
                raise
            # Instagram refusing the sign-in (for now, or expired) blocks even public posts: try without it
            try:
                with new_ydl({k: v for k, v in opts.items() if k not in signin}) as plain:
                    info = plain.extract_info(base, download=False)
            except Exception:
                raise ex  # (private: what's wrong is the sign-in, and the message says so)
            signin_refused.add(site_of(base))
        if signin and str(info.get("extractor_key") or info.get("ie_key") or "").startswith("Youtube"):
            # the site handed the link over to YouTube (an embedded video): read again without the sign-in, which
            # is never used for YouTube
            with new_ydl({k: v for k, v in opts.items() if k not in signin}) as plain:
                info = plain.extract_info(base, download=False)
        if info.get("_type") == "playlist":
            entries = [e for e in info.get("entries") or [] if e]
            if not social:
                raise IsPlaylist(base)
            if part:
                if not entries:
                    raise RuntimeError(f"The post has no video {part} anymore.")
                info = entries[0]
            elif len(entries) == 1:
                info = entries[0]
            elif not entries:
                raise RuntimeError("This post has no video.")
            else:  # each video is kept as read, and the app makes a card for each
                raws = [_tidy(ydl.sanitize_info(e, True), base, k, len(entries))
                        for k, e in enumerate(entries, 1)]
                urls = [part_url(base, k) for k in range(1, len(raws) + 1)]
                for link, r in zip(urls, raws):
                    _keep(link, r)
                raise MultiVideo(urls, raws)
        raw = _tidy(ydl.sanitize_info(info, True), base, part, None)  # what yt-dlp keeps for --load-info-json
    if social:  # (the page's own link is the post's: it would stand for every video of it)
        _keep(url, raw)
    else:
        _keep(url, raw, raw.get("webpage_url"))  # the download uses the page's own link
    return raw


def spankbang_title(raw, url):
    """SpankBang's pages changed and yt-dlp reads its video id as the title (yt-dlp PR 16928, not merged): the
    link has the name instead (spankbang.com/a5nfp/video/teasing+you)."""
    title = (raw.get("title") or "").strip()
    if title and title not in (raw.get("id"), raw.get("display_id")) and " " in title:
        return title
    for link in (url, raw.get("webpage_url") or ""):
        m = re.search(r"/(?:video|play|embed)/([^/?#]+)", urllib.parse.urlparse(link).path)
        if m:
            name = urllib.parse.unquote_plus(m.group(1)).replace("-", " ").strip()
            if name and name != raw.get("id"):
                return name[:1].upper() + name[1:]
    return title or raw.get("id") or "SpankBang video"


def _tidy(raw, url, part, count):
    for k in ("automatic_captions", "heatmap"):  # big and not used (automatic captions: ~150 auto-translations)
        raw.pop(k, None)
    (raw.get("subtitles") or {}).pop("live_chat", None)  # a chat replay, not subtitles
    if is_stream_link(url):
        raw["title"] = stream_title(url, raw.get("title"))
    if site_of(url) == "spankbang":
        raw["title"] = spankbang_title(raw, url)
    s = sites.get(site_of(url))
    if s is not None and s.adult:  # (RedTube's HLS pieces answer 410 Gone without it; a browser always sends it)
        page = raw.get("webpage_url") or url
        for f in raw.get("formats") or []:
            headers = f.setdefault("http_headers", {})
            if not any(k.lower() == "referer" for k in headers):
                headers["Referer"] = page
    if site_of(url) in SOCIAL:
        count = count or raw.get("n_entries") or raw.get("playlist_count")
        raw["title"] = social_title(raw, part, count if part else None)
        raw["webpage_url"] = part_url(url, part) if part else url
    return raw


def _keep(url, raw, *more):
    if raw.get("live_status") in ("is_live", "is_upcoming"):
        return
    with _reads_lock:
        for link in (url, *[m for m in more if m]):
            _reads[_read_key(link)] = (time.time(), raw)
        while len(_reads) > READ_MAX:
            _reads.popitem(last=False)


def fetch_video(url, cancelled=None, ticket=None):
    return video_info(read_raw(url, cancelled, ticket), url)


def short_side(f):
    """A format's quality as sites name it: the 16:9 frame it fits in, upright or not. A 720x1280 reel is 720p (not
    1280p), a 1920x888 film 1080p (not 888p), 1440x1080 is 1080p."""
    w, h = f.get("width"), f.get("height")
    if not (w and h):
        return h
    short, long = min(w, h), max(w, h)
    return max(short, round(long * 9 / 16))


def is_portrait(raw):
    """Whether the video stands upright (reels, shorts): its biggest format is taller than wide."""
    sized = [f for f in (raw or {}).get("formats") or [] if f.get("width") and f.get("height")]
    if not sized:
        return False
    big = max(sized, key=lambda f: f["width"] * f["height"])
    return big["height"] > big["width"]


def video_info(info, url):
    formats = info.get("formats") or []
    # (a format with a height has a picture, also when the site doesn't name its codec: XVideos', XNXX's and
    # Rule34Video's HLS formats come with vcodec None)
    heights = sorted({short_side(f) for f in formats if f.get("vcodec") != "none" and short_side(f)}, reverse=True)
    vid = info.get("id") or ""
    return VideoInfo(
        video_id=vid,
        # a Spotify track keeps its Spotify link: reading that gives the merged read (Spotify's title, album, cover
        # and tags); the YouTube link would download the plain upload
        url=info.get("spotify_url") or info.get("webpage_url") or url,
        title=clean_text(info.get("title")) or vid,
        channel=clean_text((info.get("artist") if info.get("spotify_url") else None) or info.get("channel")
                           or info.get("uploader") or ""),
        duration=info.get("duration") or 0,
        heights=heights,
        audio_tracks=_audio_tracks(formats),
        thumb_url=(f"https://i.ytimg.com/vi/{vid}/mqdefault.jpg" if vid and site_of(url) in ("youtube", "")
                   and info.get("extractor_key") == "Youtube" else info.get("thumbnail")),
        chapters=len(info.get("chapters") or []),
        subtitles=subtitle_languages(info),
    )


# ---- downloading -------------------------------------------------------------
@dataclass
class Settings:
    mode: str = "Video + audio"
    quality: str = "Best"  # the video's: "Best" or "1080p"… (audio only: audio_quality)
    video_format: str = "MP4 · H.264"
    audio_format: str = "MP3"
    audio_quality: str = "Best"
    audio_lang: str = None  # None = default/original track
    tags: bool = True  # title, artist and where it comes from, as tags in the file
    cover: str = "Square"  # audio only: thumbnail as cover art: COVER_STYLES
    thumb: str = ""  # an own image instead of YouTube's thumbnail, put in the file (video too)
    chapters: bool = True  # the video's chapters in the file (when it has some and the format holds them)
    chapters_format: str = "YouTube"  # Chapters only: the file's format, CHAPTER_FORMATS
    chapters_file: str = ""  # video / audio: also save the chapters as a file next to it, in this format ("": no)
    # subtitles (uploaded by the creator; never YouTube's automatic ones)
    subs_langs: list = None  # this video's languages; None: not chosen, the first of subs_prefs it has are taken
    subs_prefs: list = field(default_factory=list)  # languages to take when a video has them (from the defaults)
    subs_embed: bool = True  # in the video file (video modes only)
    subs_file: bool = False  # as files next to it: name.en.srt
    subs_format: str = "SRT"  # SUBTITLE_FORMATS

    def copy(self):
        return Settings(**{k: list(v) if isinstance(v, list) else v for k, v in self.__dict__.items()})

    @classmethod
    def from_dict(cls, d):
        """Settings from a saved file (settings.json, queue.json, an imported queue): a value of the wrong type or
        a choice this version doesn't have becomes the default, so an edited or damaged file can't break the app."""
        d = d if isinstance(d, dict) else {}
        s = cls()
        choices = {"mode": MODES, "video_format": VIDEO_FORMATS, "audio_format": AUDIO_FORMATS,
                   "audio_quality": AUDIO_QUALITIES, "cover": [c for c, _ in COVER_STYLES],
                   "chapters_format": list(CHAPTER_EXT), "chapters_file": [""] + list(CHAPTER_EXT),
                   "subs_format": [f for f, _ in SUBTITLE_FORMATS]}
        for k, allowed in choices.items():
            if d.get(k) in allowed:
                setattr(s, k, d[k])
        q = d.get("quality")
        if isinstance(q, str) and (q == "Best" or re.fullmatch(r"[1-9]\d{1,4}p", q)):
            s.quality = q
        elif q in AUDIO_QUALITIES and "audio_quality" not in d:  # (older files kept the audio quality here)
            s.audio_quality = q
        for k in ("tags", "chapters", "subs_embed", "subs_file"):
            if isinstance(d.get(k), bool):
                setattr(s, k, d[k])
        for k in ("thumb",):
            if isinstance(d.get(k), str):
                setattr(s, k, d[k])
        if isinstance(d.get("audio_lang"), str) and d["audio_lang"]:
            s.audio_lang = d["audio_lang"]
        langs = d.get("subs_langs")
        if isinstance(langs, list):
            s.subs_langs = [x for x in langs if isinstance(x, str) and x]
        prefs = d.get("subs_prefs")
        if isinstance(prefs, list):
            s.subs_prefs = [x for x in prefs if isinstance(x, str) and x]
        return s


def _number(v, default=0.0):
    """A saved number (finite, not negative), else default."""
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v or v in (float("inf"), float("-inf")):
        return default
    return max(0.0, float(v))


def _text(v, default=""):
    return v if isinstance(v, str) else default


def video_info_from_dict(d):
    """VideoInfo from a saved file, every field checked (None when it can't be one)."""
    if not isinstance(d, dict) or not _text(d.get("url")):
        return None
    tracks = []
    for t in d.get("audio_tracks") if isinstance(d.get("audio_tracks"), list) else []:
        if isinstance(t, (list, tuple)) and len(t) == 2 and (t[0] is None or isinstance(t[0], str)) \
                and isinstance(t[1], str):
            tracks.append((t[0], t[1]))
    heights = [int(h) for h in d.get("heights") if isinstance(h, int) and not isinstance(h, bool) and 0 < h < 100000] \
        if isinstance(d.get("heights"), list) else []
    subs = d.get("subtitles")
    if isinstance(subs, list):
        subs = [(t[0], t[1]) for t in subs if isinstance(t, (list, tuple)) and len(t) == 2
                and all(isinstance(x, str) for x in t)]
    else:
        subs = None
    chapters = d.get("chapters")
    return VideoInfo(video_id=_text(d.get("video_id")), url=d["url"], title=_text(d.get("title")),
                     channel=_text(d.get("channel")), duration=_number(d.get("duration")),
                     heights=heights or list(COMMON_HEIGHTS), audio_tracks=tracks or [(None, "Default")],
                     thumb_url=d.get("thumb_url") if isinstance(d.get("thumb_url"), str) else None,
                     full=d.get("full") if isinstance(d.get("full"), bool) else True,
                     chapters=chapters if isinstance(chapters, int) and not isinstance(chapters, bool) else None,
                     subtitles=subs)


def cut_from_dict(d):
    """A Cut from a saved file, or None when it isn't a usable one."""
    if not isinstance(d, dict):
        return None
    start, end = _number(d.get("start"), None), _number(d.get("end"), None)
    if start is None or end is None or end <= start:
        return None
    return Cut(start, end, d.get("exact") if isinstance(d.get("exact"), bool) else True)


def final_ext(s):
    if s.mode == CHAPTERS_ONLY:
        return CHAPTER_EXT.get(s.chapters_format, "txt")
    if s.mode == "Audio only":
        return s.audio_format.lower()
    return s.video_format.split(" ")[0].lower()


def safe_filename(name):
    from .names import clean

    return clean(name or "", "video")


def unique_base(outdir, name, ext):
    """'name' unless name.ext exists, then 'name (2)', 'name (3)'…"""
    base, n = name, 2
    while os.path.exists(os.path.join(outdir, f"{base}.{ext}")):
        base = f"{name} ({n})"
        n += 1
    return base


@dataclass
class Cut:
    """Keep only start..end (seconds) of a video. exact=False cuts at the nearest keyframe (no re-encode)."""
    start: float
    end: float
    exact: bool = True

    @property
    def length(self):
        return max(0.0, self.end - self.start)

    def describe(self):
        return f"{fmt_time(self.start)} → {fmt_time(self.end)}  ({fmt_time(self.length)})"


def fmt_time(seconds, ms=False):
    """1:02:03 / 4:05, with .250 milliseconds when ms=True."""
    seconds = max(0.0, seconds or 0.0)
    whole = int(seconds)
    frac = seconds - whole
    if ms:
        millis = int(round(frac * 1000))
        if millis == 1000:
            whole, millis = whole + 1, 0
    h, m, s = whole // 3600, whole // 60 % 60, whole % 60
    text = f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"
    return text + (f".{millis:03d}" if ms else "")


def parse_time(text):
    """'1:02:03.5', '62:03', '75.25', '1h2m3s' -> seconds, or None if it can't be read."""
    text = (text or "").strip().lower().replace(",", ".")
    if not text:
        return None
    m = re.fullmatch(r"(?:(\d+(?:\.\d+)?)h)?\s*(?:(\d+(?:\.\d+)?)m)?\s*(?:(\d+(?:\.\d+)?)s?)?", text)
    if m and any(m.groups()) and not re.fullmatch(r"[\d.]+", text):
        h, mi, s = (float(g) if g else 0.0 for g in m.groups())
        return h * 3600 + mi * 60 + s
    parts = text.split(":")
    if len(parts) > 3 or not all(re.fullmatch(r"[0-9]+(?:\.[0-9]*)?|\.[0-9]+", p) for p in parts):
        return None  # (float() also takes "nan", "inf", "1e3" and other scripts' digits)
    values = [float(p) for p in parts]
    if any(v < 0 for v in values) or any(v >= 60 for v in values[1:]):
        return None
    total = 0.0
    for v in values:
        total = total * 60 + v
    return total


class DropAudioPP(PostProcessor):
    """Video only, from a site that only has streams with sound (HLS stream links, often): the sound is taken out
    (copied, nothing re-encoded). Does nothing when the file has no sound."""

    def run(self, info):
        src = info["filepath"]
        v, a = stream_codecs(src)
        if v is None or a is None:
            return [], info
        root, ext = os.path.splitext(src)
        dst = f"{root}.noaudio{ext}"
        try:
            run_ffmpeg(["-i", src, "-map", "0", "-map", "-0:a", "-c", "copy", dst])
        except Exception:
            try:
                os.remove(dst)
            except OSError:
                pass
            raise
        os.replace(dst, src)
        return [], info


class CutPP(PostProcessor):
    """First post-processing step when a cut is set: trims the downloaded media with ffmpeg.

    Audio is stream-copied (packets are ~20 ms, so it's precise) before it's converted. Video is
    re-encoded for a frame-exact start (libx264, or VP9 for WebM), or stream-copied from the keyframe
    before the start when exact=False.
    """

    def __init__(self, downloader, cut, audio_only, progress=None, cancelled=None, vp9=False):
        super().__init__(downloader)
        self.cut, self.audio_only, self.progress, self.cancelled = cut, audio_only, progress, cancelled
        self.vp9 = vp9  # the file becomes WebM later (see ToVP9PP): re-encode the picture as VP9 already

    def run(self, info):
        src = info["filepath"]
        root, ext = os.path.splitext(src)
        dst = f"{root}.cut{ext}"
        sound = f"{root}.cutsound.mka"
        c = self.cut
        cut_at = ["-ss", f"{c.start:.3f}", "-t", f"{c.length:.3f}"]
        try:
            if self.audio_only:
                # -ss after -i: read from the start and drop what is before the cut. Seeking first lands on a
                # cluster boundary in WebM/Opus (up to a second early), and copying would keep that part.
                run_ffmpeg(["-i", src, *cut_at, "-map_chapters", "-1", "-map", "0:a:0", "-c", "copy", dst],
                           c.length, self.progress, self.cancelled)
            elif not c.exact:
                run_ffmpeg(["-ss", f"{c.start:.3f}", "-i", src, "-t", f"{c.length:.3f}", "-map_chapters", "-1",
                            "-map", "0:v:0?", "-map", "0:a?", "-c", "copy", "-avoid_negative_ts", "make_zero", dst],
                           c.length, self.progress, self.cancelled)
            else:
                # Exact: the picture is re-encoded from the cut's frame (seeking first is fast, and decoding makes
                # it exact). The sound is copied, and copying after a seek starts at the keyframe / cluster before
                # the cut, up to a few seconds early; so the sound is cut on its own first, reading from the start
                # (sound only: quick), and both are put together starting at 0.
                has_sound = stream_codecs(src)[1] is not None
                if has_sound:
                    run_ffmpeg(["-i", src, *cut_at, "-map", "0:a:0", "-vn", "-c", "copy", sound], None, None,
                               self.cancelled)
                def build(pre, enc):
                    args = [*pre, "-ss", f"{c.start:.3f}", "-i", src]
                    if has_sound:
                        args += ["-i", sound]
                    args += ["-t", f"{c.length:.3f}", "-map_chapters", "-1", "-map_metadata", "0", "-map", "0:v:0"]
                    if has_sound:
                        args += ["-map", "1:a:0", "-c:a", "copy"]
                    args += enc
                    if ext.lower() in (".mp4", ".m4a", ".mov"):
                        args += ["-movflags", "+faststart"]
                    return args
                # on the graphics card when it can (decoding too), else on the processor (see ENCODERS)
                kind = "webm" if ext.lower() == ".webm" or self.vp9 else "h264"
                run_encodes(encoders(kind), build, c.length, self.progress, self.cancelled, dst, "")
                trim_sound_before_picture(dst)  # (a safety net: nothing to do when the above worked)
        except DownloadCancelled:
            raise
        except Exception as ex:
            try:
                os.remove(dst)
            except OSError:
                pass
            raise RuntimeError(f"Cutting failed: {ex}")
        finally:
            try:
                os.remove(sound)
            except OSError:
                pass
        if not os.path.isfile(dst):
            raise RuntimeError("Cutting failed: no file was made")
        os.replace(dst, src)
        full = info.get("duration")
        start = c.start
        if not self.audio_only and not c.exact:
            # a fast cut starts at the keyframe before the cut: the chapters move by what that adds at the start
            length = media_duration(src)
            if length and length > c.length + 0.05:
                start = max(0.0, c.start - (length - c.length))
        info["duration"] = c.end - start
        info["chapters"] = clip_chapters(info.get("chapters"), Cut(start, c.end), full)
        info["_cut_start"], info["_cut_end"] = start, c.end  # (the subtitles are cut the same way)
        return [], info


def clip_chapters(chapters, cut, duration=None):
    """The chapters within a cut, with times from the cut's start (the first one then starts at 0). Bits of chapters
    shorter than a second at the cut's edges are dropped."""
    out, within = [], []
    chapters = chapters or []
    for i, ch in enumerate(chapters):
        start = ch.get("start_time") or 0.0
        end = ch.get("end_time")
        if end is None:
            end = chapters[i + 1].get("start_time") if i + 1 < len(chapters) else (duration or cut.end)
        a, b = max(start, cut.start), min(end, cut.end)
        if b > a:
            within.append((b - a, {**ch, "start_time": a - cut.start, "end_time": b - cut.start}))
            if b - a >= 1.0:
                out.append(within[-1][1])
    if not out and within:  # a cut shorter than a second: the chapter it's in
        out = [max(within, key=lambda x: x[0])[1]]
    if out:
        out[0]["start_time"] = 0.0  # what was before it is a cut-off bit of the chapter before
    return out


def chapters_text(chapters, fmt="YouTube", meta=None, duration=None, audio_file=None):
    """The chapters as a file in one of CHAPTER_FORMATS. meta: {'title', 'channel', 'url'} of the video; audio_file:
    the file a CUE sheet points to."""
    meta = meta or {}
    rows = []
    for i, c in enumerate(chapters):
        start = max(0.0, float(c.get("start_time") or 0.0))
        end = c.get("end_time")
        if end is None:
            end = chapters[i + 1].get("start_time") if i + 1 < len(chapters) else duration
        end = float(end) if end is not None else start
        rows.append((start, max(start, end), (c.get("title") or "").strip() or f"Chapter {i + 1}"))

    def hms(t, sep=".", digits=3):
        ms = int(round(t * 1000))
        frac = f"{ms % 1000:03d}".ljust(digits, "0")
        return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d}{sep}{frac}"

    if fmt == "CUE":
        def q(text):
            return '"' + str(text).replace('"', "'") + '"'

        out = []
        if meta.get("title"):
            out.append(f"TITLE {q(meta['title'])}")
        if meta.get("channel"):
            out.append(f"PERFORMER {q(meta['channel'])}")
        name = audio_file or "audio.mp3"
        out.append(f"FILE {q(name)} {'MP3' if name.lower().endswith('.mp3') else 'WAVE'}")
        for n, (start, _end, title) in enumerate(rows, 1):
            frames = int(round(start * 75))  # CUE times are minutes:seconds:frames, 75 frames a second
            out += [f"  TRACK {n:02d} AUDIO", f"    TITLE {q(title)}",
                    f"    INDEX 01 {frames // 4500:02d}:{frames // 75 % 60:02d}:{frames % 75:02d}"]
        return "\n".join(out) + "\n"
    if fmt == "Matroska XML":
        from xml.sax.saxutils import escape

        out = ['<?xml version="1.0" encoding="UTF-8"?>', '<!DOCTYPE Chapters SYSTEM "matroskachapters.dtd">',
               "<Chapters>", "  <EditionEntry>"]
        for start, end, title in rows:
            out += ["    <ChapterAtom>", f"      <ChapterTimeStart>{hms(start, digits=9)}</ChapterTimeStart>",
                    f"      <ChapterTimeEnd>{hms(end, digits=9)}</ChapterTimeEnd>", "      <ChapterDisplay>",
                    f"        <ChapterString>{escape(title)}</ChapterString>",
                    "        <ChapterLanguage>und</ChapterLanguage>", "      </ChapterDisplay>", "    </ChapterAtom>"]
        out += ["  </EditionEntry>", "</Chapters>"]
        return "\n".join(out) + "\n"
    if fmt == "OGM":
        out = []
        for n, (start, _end, title) in enumerate(rows, 1):
            out += [f"CHAPTER{n:02d}={hms(start)}", f"CHAPTER{n:02d}NAME={title}"]
        return "\n".join(out) + "\n"
    if fmt == "FFmetadata":
        def esc(text):
            return re.sub(r"([\\=;#\n])", r"\\\1", str(text))

        out = [";FFMETADATA1"]
        if meta.get("title"):
            out.append(f"title={esc(meta['title'])}")
        if meta.get("channel"):
            out.append(f"artist={esc(meta['channel'])}")
        for start, end, title in rows:
            out += ["", "[CHAPTER]", "TIMEBASE=1/1000", f"START={int(round(start * 1000))}",
                    f"END={int(round(end * 1000))}", f"title={esc(title)}"]
        return "\n".join(out) + "\n"
    if fmt == "WebVTT":
        out = ["WEBVTT", ""]
        for n, (start, end, title) in enumerate(rows, 1):
            out += [str(n), f"{hms(start)} --> {hms(end)}", title.replace("-->", "->"), ""]
        return "\n".join(out)
    if fmt == "JSON":
        import json

        data = {k: v for k, v in (("title", meta.get("title")), ("channel", meta.get("channel")),
                                  ("url", meta.get("url"))) if v}
        data["chapters"] = [{"start": round(s, 3), "end": round(e, 3), "title": t} for s, e, t in rows]
        return json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    # YouTube: as in a video description, one line each, '0:00 Intro'
    long = any(start >= 3600 for start, _e, _t in rows)
    lines = []
    for start, _end, title in rows:
        t = int(round(start))
        stamp = f"{t // 3600}:{t // 60 % 60:02d}:{t % 60:02d}" if long else fmt_time(t)
        lines.append(f"{stamp} {title}")
    return "\n".join(lines) + "\n"


def wants_chapters(s):
    return s.chapters and s.mode != CHAPTERS_ONLY and not (s.mode == "Audio only"
                                                            and s.audio_format in NO_CHAPTER_FORMATS)


VP9_CODECS = ("vp9", "vp09", "av01")


def needs_vp9_conversion(raw, s):
    """WebM wanted, but YouTube has the asked-for quality only in H.264 (WebM holds VP9/AV1 only): True when some
    other codec goes higher than the best VP9/AV1 within the quality limit. Then the H.264 one is downloaded and
    its picture converted to VP9 (ToVP9PP) instead of settling for a lower VP9 quality."""
    if s.mode == "Audio only" or final_ext(s) != "webm":
        return False
    cap = 10 ** 6 if s.quality == "Best" else int(s.quality.rstrip("p"))
    best_vp9 = best_any = 0
    for f in (raw or {}).get("formats") or []:
        vcodec, h = f.get("vcodec"), short_side(f) or 0
        if vcodec is None and "/tweet_video/" in (f.get("url") or ""):  # an X GIF: H.264, size not given
            vcodec, h = "avc1", h or 1
        vcodec = vcodec or "none"
        if vcodec == "none" or not h or h > cap:
            continue
        best_any = max(best_any, h)
        if vcodec.startswith(VP9_CODECS):
            best_vp9 = max(best_vp9, h)
    if best_any > best_vp9:
        return True
    # The picture is VP9/AV1 already, but the site's only sound is AAC (Threads, Instagram: VP9 with separate
    # AAC): WebM can't hold that and the merge fails ("Conversion failed!"). ToVP9PP then keeps the picture as it
    # is and converts the sound to Opus.
    sounds = [str(f.get("acodec") or "") for f in (raw or {}).get("formats") or []
              if f.get("acodec") not in (None, "none")]
    return bool(best_vp9 and sounds and not any(a.startswith(("opus", "vorbis")) for a in sounds))


def run_ffmpeg(args, length=None, progress=None, cancelled=None):
    """Run ffmpeg (args without the program), reporting 0..1 through progress (needs length in seconds).
    Raises RuntimeError with ffmpeg's last message when it fails."""
    import subprocess

    args = [find_ffmpeg() or "ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-nostdin", "-progress", "pipe:1",
            *args]
    flags = 0x08000000 if sys.platform == "win32" else 0  # CREATE_NO_WINDOW
    proc = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=flags, text=True,
                            encoding="utf-8", errors="replace")
    # ffmpeg's messages are read all along (a damaged file gives thousands of them: an unread pipe fills up and
    # ffmpeg stops until it's read); only the last ones are kept for the error
    tail = deque(maxlen=20)
    reader = threading.Thread(target=lambda: tail.extend(proc.stderr), daemon=True)
    reader.start()
    try:
        for line in proc.stdout:
            if cancelled and cancelled():
                proc.kill()
                raise DownloadCancelled("Cancelled")
            if line.startswith("out_time_us=") and progress and length:
                try:
                    progress(min(1.0, int(line.split("=", 1)[1]) / 1e6 / length))
                except ValueError:
                    pass
        proc.wait()
    finally:
        if proc.poll() is None:
            proc.kill()
    reader.join(5)
    if proc.returncode != 0:
        lines = [x.strip() for x in tail if x.strip()]
        raise RuntimeError(lines[-1] if lines else "ffmpeg error")


def media_duration(path):
    """Length of a media file in seconds, as ffmpeg reads it (None when it can't tell)."""
    import subprocess

    flags = 0x08000000 if sys.platform == "win32" else 0
    err = subprocess.run([find_ffmpeg() or "ffmpeg", "-hide_banner", "-nostdin", "-i", path], capture_output=True,
                         text=True, encoding="utf-8", errors="replace", creationflags=flags).stderr
    m = re.search(r"Duration: (\d+):(\d+):([\d.]+)", err)
    return int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3]) if m else None


def stream_codecs(path):
    """(video codec, audio codec) names as ffmpeg reports them, None for a missing stream."""
    import subprocess

    flags = 0x08000000 if sys.platform == "win32" else 0
    err = subprocess.run([find_ffmpeg() or "ffmpeg", "-hide_banner", "-nostdin", "-i", path], capture_output=True,
                         text=True, encoding="utf-8", errors="replace", creationflags=flags).stderr
    v = a = None
    for line in err.splitlines():
        if not line.lstrip().startswith("Stream #") or "attached pic" in line:
            continue
        m = re.search(r": (Video|Audio): (\w+)", line)
        if m and m[1] == "Video" and v is None:
            v = m[2]
        elif m and m[1] == "Audio" and a is None:
            a = m[2]
    return v, a


# Picture encoders for re-encoding (WebM conversion, exact cuts), first choice first: the graphics card's (NVIDIA:
# 15-30x faster, decoding there too), when it works on this PC, else the processor's. (label, hw encoder, args)
# Settings measured 2026-12-01 to give about the same size and SSIM as the processor's.
ENCODERS = {
    "webm": [("AV1", "av1_nvenc", ["-c:v", "av1_nvenc", "-preset", "p7", "-tune", "hq", "-rc", "vbr", "-cq", "34",
                                   "-b:v", "0", "-pix_fmt", "yuv420p"]),
             # (tile columns + all threads: 2.5x faster than without, same file)
             ("VP9", "", ["-c:v", "libvpx-vp9", "-crf", "34", "-b:v", "0", "-deadline", "realtime", "-cpu-used", "6",
                          "-row-mt", "1", "-tile-columns", "2", "-threads", str(os.cpu_count() or 4),
                          "-pix_fmt", "yuv420p"])],
    "h264": [("H.264", "h264_nvenc", ["-c:v", "h264_nvenc", "-preset", "p5", "-tune", "hq", "-rc", "vbr", "-cq", "24",
                                      "-b:v", "0", "-pix_fmt", "yuv420p"]),
             ("H.264", "", ["-c:v", "libx264", "-crf", "18", "-preset", "veryfast", "-pix_fmt", "yuv420p"])],
}
HW_DECODE = {"av1_nvenc": ["-hwaccel", "cuda"], "h264_nvenc": ["-hwaccel", "cuda"]}  # (falls back to the processor)
_hw_ok = {}


def hw_encoder_works(enc):
    """Whether this graphics card encoder works on this PC (NVENC AV1 needs an RTX 40 or newer). Tried once."""
    if enc not in _hw_ok:
        import subprocess

        args = next(a for kind in ENCODERS.values() for _, e, a in kind if e == enc)
        flags = 0x08000000 if sys.platform == "win32" else 0
        try:
            r = subprocess.run([find_ffmpeg() or "ffmpeg", "-hide_banner", "-nostdin", "-loglevel", "error", "-f",
                                "lavfi", "-i", "color=black:s=320x240:d=0.3", *args, "-f", "null", "-"],
                               capture_output=True, timeout=30, creationflags=flags)
            _hw_ok[enc] = r.returncode == 0
        except (OSError, subprocess.SubprocessError):
            _hw_ok[enc] = False
    return _hw_ok[enc]


def encoders(kind):
    """[(label, args before -i, encoder args)] to try in turn for this kind ("webm" or "h264")."""
    return [(label, HW_DECODE.get(hw, []), args) for label, hw, args in ENCODERS[kind]
            if not hw or hw_encoder_works(hw)]


def run_encodes(tries, build, length, progress, cancelled, dst, text):
    """Run ffmpeg with each (label, pre, enc) of tries until one works; build(pre, enc) gives its args (without
    dst). The graphics card can refuse (busy, driver): the next one, the processor's, then does it."""
    for n, (label, pre, enc) in enumerate(tries):
        report = (lambda f, t=text.format(label): progress(f, t)) if progress and "{}" in text else progress
        try:
            run_ffmpeg(build(pre, enc) + [dst], length, report, cancelled)
            return
        except DownloadCancelled:
            raise
        except Exception:
            try:
                os.remove(dst)
            except OSError:
                pass
            if n == len(tries) - 1:
                raise


class ToVP9PP(PostProcessor):
    """WebM from an H.264 download (see needs_vp9_conversion): the picture converted to AV1 on the graphics card or
    VP9 on the processor (or only moved over when the cut already made it VP9), Opus sound copied (converted when it
    is something else)."""

    def __init__(self, downloader, progress=None, cancelled=None):
        super().__init__(downloader)
        self.progress, self.cancelled = progress, cancelled

    def run(self, info):
        src = info["filepath"]
        root, ext = os.path.splitext(src)
        dst = f"{root}.vp9.webm" if ext.lower() == ".webm" else f"{root}.webm"
        v, a = stream_codecs(src)
        sound = ["-c:a", "copy"] if (a or "").lower() in ("opus", "vorbis") else ["-c:a", "libopus", "-b:a", "160k"]
        # AV1 on the graphics card (about 30x faster than the old VP9 "good" setting, same size, a little sharper);
        # else VP9 in libvpx's realtime mode (about 16x faster at the same size)
        tries = [("WebM", [], ["-c:v", "copy"])] if v and v.lower() in ("vp9", "av1") else encoders("webm")

        def build(pre, enc):
            return [*pre, "-i", src, "-map", "0:v:0?", "-map", "0:a:0?", "-map_metadata", "0", "-map_chapters", "-1",
                    *enc, *sound]
        report = self.progress and (lambda f, t: self.progress(f, t))
        try:
            run_encodes(tries, build, info.get("duration"), report, self.cancelled, dst, "Converting to {}…")
        except DownloadCancelled:
            raise
        except Exception as ex:
            raise RuntimeError(f"Converting to WebM failed: {ex}")
        os.remove(src)
        if dst.endswith(".vp9.webm"):
            os.replace(dst, src)
            dst = src
        info["filepath"], info["ext"] = dst, "webm"
        return [], info


def stream_starts(path):
    """(first picture time, first sound time) of a media file, None for a stream it doesn't have."""
    import subprocess

    flags = 0x08000000 if sys.platform == "win32" else 0
    err = subprocess.run([find_ffmpeg() or "ffmpeg", "-hide_banner", "-nostdin", "-i", path], capture_output=True,
                         text=True, encoding="utf-8", errors="replace", creationflags=flags).stderr
    m = re.search(r"Duration: [^,]+, start: (-?[\d.]+)", err)
    base = float(m[1]) if m else 0.0
    starts = {}
    for line in err.splitlines():
        if not line.lstrip().startswith("Stream #"):  # (metadata can say "Video: https://...")
            continue
        kind = "v" if ": Video:" in line else "a" if ": Audio:" in line else None
        if kind and kind not in starts and "attached pic" not in line:
            s = re.search(r"start (-?[\d.]+)", line)
            starts[kind] = float(s[1]) if s else base
    return starts.get("v"), starts.get("a")


def trim_sound_before_picture(path):
    """An exact cut re-encodes the picture from the cut's start, but the sound is copied, and copying starts
    from where ffmpeg's seek landed (the keyframe before the cut, up to a few seconds early), so the file plays
    sound from before the cut over its first picture. Drop the sound before the first picture (copied, so
    nothing is re-encoded; sound packets are ~20 ms). Returns True when something was trimmed.

    Not for a picture that starts a frame or so after the sound (the encoder's delay, or a stream whose picture
    starts a little late, as HLS often does): the copy from the first picture's time can then miss its keyframe and
    drop the whole picture (a cut with sound only), so a trim without the picture is never kept."""
    import subprocess

    v, a = stream_starts(path)
    if v is None or a is None or a >= v - 0.1:
        return False
    root, ext = os.path.splitext(path)
    tmp = f"{root}.trim{ext}"
    flags = 0x08000000 if sys.platform == "win32" else 0
    res = subprocess.run([find_ffmpeg() or "ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-nostdin",
                          "-i", path, "-ss", f"{v:.3f}", "-map", "0", "-c", "copy", "-map_metadata", "0", tmp],
                         capture_output=True, text=True, encoding="utf-8", errors="replace", creationflags=flags)
    if res.returncode != 0 or not os.path.isfile(tmp):
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise RuntimeError("Cutting failed: " + (res.stderr.strip().splitlines() or ["ffmpeg error"])[-1])
    if stream_codecs(tmp)[0] is None:  # the picture was lost: a little early sound is better than none
        os.remove(tmp)
        return False
    os.replace(tmp, path)
    return True


def build_options(s, outdir, filename, cut=None, vp9_conversion=False, portrait=False):
    opts = base_options()
    opts.update({
        # (a % in the folder's name is written %% so yt-dlp doesn't read it as part of the template)
        "outtmpl": os.path.join(outdir.replace("%", "%%"), filename.replace("%", "%%") + ".%(ext)s"),
        "noplaylist": True,
        "overwrites": False,
        "continuedl": True,
        "windowsfilenames": True,
        "postprocessors": [],
    })
    lang = f"[language={s.audio_lang}]" if s.audio_lang else ""

    if s.mode == "Audio only":
        opts["format"] = f"ba{lang}/ba/b"
        codec = {"MP3": "mp3", "M4A": "m4a", "Opus": "opus", "WAV": "wav", "FLAC": "flac"}[s.audio_format]
        pp = {"key": "FFmpegExtractAudio", "preferredcodec": codec}
        if s.audio_format not in LOSSLESS:
            pp["preferredquality"] = "0" if s.audio_quality == "Best" else s.audio_quality.split()[0]
        opts["postprocessors"].append(pp)
        if codec == "flac":
            # 16-bit like the WAV: YouTube's sound is lossy, so 24 bits only make the file bigger (it was larger
            # than the WAV)
            opts["postprocessor_args"] = {"extractaudio": ["-sample_fmt", "s16"]}
        if codec == "m4a":
            opts["format_sort"] = ["aext:m4a"]
        elif codec == "opus":
            opts["format_sort"] = ["acodec:opus"]
        if s.tags or wants_chapters(s):
            opts["postprocessors"].append({"key": "FFmpegMetadata", "add_metadata": s.tags,
                                           "add_chapters": wants_chapters(s), "add_infojson": False})
        if wants_cover(s):
            opts["writethumbnail"] = not s.thumb
            opts["postprocessors"].append({"key": "EmbedThumbnail", "already_have_thumbnail": False})
        return opts

    container = final_ext(s)
    # the quality is the short side: an upright video's is its width (yt-dlp's res sort already means the short side)
    h = "" if s.quality == "Best" else f"[{'width' if portrait else 'height'}<={s.quality.rstrip('p')}]"
    res = "res" if s.quality == "Best" else f"res:{s.quality.rstrip('p')}"
    if s.video_format == "MP4 · H.264":
        sort = [res, "vcodec:h264", "aext:m4a"]
    elif s.video_format == "MP4 · Best":
        sort = [res, "aext:m4a"]
    elif s.video_format == "WebM · VP9/AV1":
        sort = [res, "vcodec:vp9", "acodec:opus"]
    else:
        sort = [res]
    opts["format_sort"] = sort

    vfilter = "[vcodec~='^(vp0?9|av01)']" if container == "webm" and not vp9_conversion else ""
    afilter = "[acodec~='^(opus|vorbis)']" if container == "webm" else ""
    if s.mode == "Video + audio":
        opts["format"] = "/".join([
            f"bv*{h}{vfilter}+ba{lang}{afilter}",
            f"bv*{h}{vfilter}+ba{afilter}",
            f"bv*{h}+ba",
            f"b{h}",
            "bv*+ba/b",
        ])
        opts["merge_output_format"] = "mkv" if vp9_conversion else container  # (WebM can't hold H.264)
        if not vp9_conversion and container in ("mp4", "mkv"):
            # a format that has both (YouTube's 360p "18") is taken as it is, without a merge: its MP4 would be kept
            # though MKV was asked for (WebM: needs_vp9_conversion takes care of what isn't VP9/AV1)
            opts["postprocessors"].append({"key": "FFmpegVideoRemuxer", "preferedformat": container})
    else:  # video only: a video-only stream, so the file has no audio track
        # (an X GIF is one file that doesn't say it has no sound: taken as it is). Sites that only have streams with
        # both (HLS stream links, often) give one of those, and DropAudioPP takes the sound out.
        opts["format"] = f"bv{h}{vfilter}/bv{h}/bv/b[url*='/tweet_video/']/b{h}/b"
        if not vp9_conversion:  # (ToVP9PP makes the WebM itself; a remux after it would undo that)
            opts["postprocessors"].append({"key": "FFmpegVideoRemuxer", "preferedformat": container})
    if s.tags or wants_chapters(s):
        opts["postprocessors"].append({"key": "FFmpegMetadata", "add_metadata": s.tags,
                                       "add_chapters": wants_chapters(s), "add_infojson": False})
    return opts


def source_tags(raw):
    """Where a video comes from, for the file's tags: {name: value}, only what's known."""
    handle = next((v for v in (raw.get("uploader_id"), raw.get("channel_id")) if str(v or "").startswith("@")), None)
    if not handle:
        m = re.search(r"youtube\.com/(@[^/?#]+)", raw.get("uploader_url") or "")
        handle = urllib.parse.unquote(m.group(1)) if m else None
    tags = {
        "SPOTIFY_URL": raw.get("spotify_url"),  # (a Spotify track: the video is the YouTube upload found for it)
        "VIDEO_URL": raw.get("webpage_url"),
        "ORIGINAL_TITLE": raw.get("fulltitle") or raw.get("title"),
        "CHANNEL": raw.get("channel") or raw.get("uploader"),
        "CHANNEL_HANDLE": handle,
        "CHANNEL_ID": raw.get("channel_id"),
        "CHANNEL_URL": raw.get("channel_url") or raw.get("uploader_url"),
    }
    return {k: str(v).replace("\0", "") for k, v in tags.items() if v}


def source_comment(tags):
    """The same as text: the comment is the one tag that every format has and most players show."""
    channel = " ".join(x for x in (tags.get("CHANNEL"), f"({tags['CHANNEL_HANDLE']})" if "CHANNEL_HANDLE" in tags
                                   else "") if x)
    rows = (("Spotify", tags.get("SPOTIFY_URL")), ("Video", tags.get("VIDEO_URL")),
            ("Original title", tags.get("ORIGINAL_TITLE")), ("Channel", channel),
            ("Channel link", tags.get("CHANNEL_URL")), ("Channel ID", tags.get("CHANNEL_ID")))
    return "\n".join(f"{label}: {value}" for label, value in rows if value)


class SourceTagsPP(PostProcessor):
    """Last step: the places ffmpeg gets wrong. It drops tags MP4/M4A has no field for (they're added as custom ones,
    as iTunes and Mp3tag do), and puts the comment of MP3, FLAC and Opus where players don't look for it."""

    def __init__(self, downloader, tags):
        super().__init__(downloader)
        self.tags = tags

    def run(self, info):
        path = info["filepath"]
        try:
            fix = {".mp4": self._mp4, ".m4a": self._mp4, ".mp3": self._mp3, ".flac": self._vorbis,
                   ".opus": self._vorbis}.get(os.path.splitext(path)[1].lower())
            if fix:
                fix(path)
        except Exception as ex:  # the download itself is fine
            self.report_warning(f"Couldn't write the extra tags: {ex}")
        return [], info

    def _mp4(self, path):
        from mutagen.mp4 import MP4, AtomDataType, MP4FreeForm

        f = MP4(path)
        if f.tags is None:
            f.add_tags()
        for k, v in self.tags.items():
            f.tags[f"----:com.apple.iTunes:{k}"] = [MP4FreeForm(v.encode("utf-8"), AtomDataType.UTF8)]
        f.save()

    def _mp3(self, path):
        from mutagen.id3 import COMM, ID3

        f = ID3(path)
        version = f.version[1]
        f.delall("TXXX:comment")
        f.delall("COMM")
        f.add(COMM(encoding=1, lang="eng", desc="", text=[source_comment(self.tags)]))
        if version == 3:
            f.update_to_v23()
        save_id3_keeping_chapter_order(f, version)

    def _vorbis(self, path):
        import mutagen

        f = mutagen.File(path)
        comment = source_comment(self.tags)
        rest = [d for d in f.get("description", []) if d != comment]
        f["comment"] = [comment]
        if rest:
            f["description"] = rest
        elif "description" in f:
            del f["description"]
        f.save()


def save_id3_keeping_chapter_order(f, version):
    """mutagen writes the frames sorted by size, which shuffles the chapters (CHAP frames); ffmpeg and some players
    take them in the file's order. They're written last instead, in time order."""
    from mutagen.id3 import _tags

    chapters = sorted((x for x in f.values() if x.FrameID in ("CTOC", "CHAP")),
                      key=lambda x: (x.FrameID != "CTOC", getattr(x, "start_time", 0)))
    if not chapters:
        f.save(v2_version=version)
        return

    def write(config):
        rest = _tags.ID3Tags._write(f, config)
        return rest + bytearray().join(_tags.save_frame(x, config=config) for x in chapters)

    for x in chapters:
        del f[x.HashKey]
    f._write = write
    try:
        f.save(v2_version=version)
    finally:
        del f._write
        for x in chapters:
            f.add(x)


def subtitle_languages(raw):
    """[(code, name)] of the subtitles the creator uploaded (YouTube's automatic ones are never taken). Chat
    replays and Niconico's comments are no subtitles: they're left out."""
    return [(code, (entries[0].get("name") if entries else None) or code)
            for code, entries in (raw.get("subtitles") or {}).items()
            if code not in ("live_chat", "danmaku") and not (code == "comments" and all(
                (e.get("ext") or "") == "json" for e in entries or []))]


def pick_subtitles(s, codes):
    """The languages to download: the ones chosen for this video, else the first of each preferred language the
    video has ('es' takes 'es', else 'es-419', 'es-ES'…)."""
    codes = list(codes)
    if s.subs_langs is not None:
        return [c for c in s.subs_langs if c in codes]
    out = []
    for p in s.subs_prefs or []:
        m = p if p in codes else next((c for c in codes if c.split("-")[0].lower() == p.lower()), None)
        if m and m not in out:
            out.append(m)
    return out


def wants_subs(s):
    return s.mode != CHAPTERS_ONLY and (s.subs_file or (s.subs_embed and s.mode != "Audio only"))


def iso639_2(code):
    """The 3-letter language code MP4 and MKV keep (ffmpeg wants it for MP4); 'und' when unknown."""
    base = code.split("-")[0].lower()
    return ISO639_2.get(base, base if len(base) == 3 else "und")


_SRT_TIME = re.compile(r"(\d+):(\d\d):(\d\d)[,.](\d{3})\s*-->\s*(\d+):(\d\d):(\d\d)[,.](\d{3})")


def _srt_stamp(t):
    ms = int(round(max(0.0, t) * 1000))
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"


def clip_srt(text, start, end):
    """The cues of an SRT within start..end, timed from start: a cue running over an edge is shortened to it."""
    out = []
    for block in re.split(r"\r?\n\s*\r?\n", text.strip()):
        lines = block.splitlines()
        i = next((k for k, line in enumerate(lines) if _SRT_TIME.search(line)), None)
        if i is None:
            continue
        g = [int(x) for x in _SRT_TIME.search(lines[i]).groups()]
        a = g[0] * 3600 + g[1] * 60 + g[2] + g[3] / 1000
        b = g[4] * 3600 + g[5] * 60 + g[6] + g[7] / 1000
        a, b = max(a, start), min(b, end if end is not None else b)
        if b - a < 0.05:
            continue
        out.append(f"{len(out) + 1}\n{_srt_stamp(a - start)} --> {_srt_stamp(b - start)}\n" + "\n".join(lines[i + 1:]))
    return "\n\n".join(out) + "\n" if out else ""


def _sub_convert(src, dst, start=None, end=None):
    """A subtitle file in another format (by dst's extension), cut to start..end with times from start.

    The cut is done on the cues themselves: ffmpeg's seeking in subtitles keeps or drops the cue running over the
    start depending on the format, and sometimes counts the times from that cue instead of from the cut."""
    if start is None and end is None:
        run_ffmpeg(["-i", src, "-map", "0:s:0", dst])
    else:
        full = dst + ".full.srt"
        run_ffmpeg(["-i", src, "-map", "0:s:0", full])
        with open(full, encoding="utf-8", errors="replace") as fh:
            text = clip_srt(fh.read(), start or 0.0, end)
        os.remove(full)
        if not text:
            raise RuntimeError("there are no subtitles in the cut")
        part = dst + ".cut.srt"
        with open(part, "w", encoding="utf-8") as fh:
            fh.write(text)
        if dst.lower().endswith(".srt"):
            os.replace(part, dst)
        else:
            run_ffmpeg(["-i", part, "-map", "0:s:0", dst])
            os.remove(part)
    if not os.path.isfile(dst):
        raise RuntimeError("no file was made")


def _lenient_subtitles(ydl):
    """A language that can't be downloaded (YouTube often answers subtitle requests with HTTP 429) is left out
    instead of failing the whole video: SubsPP notes it."""
    write = ydl._write_subtitles

    def lenient(info_dict, filename):
        old = ydl.params.get("ignoreerrors")
        ydl.params["ignoreerrors"] = True
        try:
            return write(info_dict, filename) or []
        finally:
            ydl.params["ignoreerrors"] = old
    ydl._write_subtitles = lenient


class SubsPP(PostProcessor):
    """The downloaded subtitles (WebVTT from YouTube): cut like the file, converted to the chosen format, put in the
    video as subtitle tracks and/or kept to go next to the file (finish() moves them)."""

    def __init__(self, downloader, s):
        super().__init__(downloader)
        self.s = s

    def run(self, info):
        s = self.s
        subs = info.get("requested_subtitles") or {}
        tracks = [(lang, sub["filepath"]) for lang, sub in subs.items()
                  if sub.get("filepath") and os.path.isfile(sub["filepath"])]
        notes = info["_subs_notes"] = [f"{lang}: couldn't be downloaded" for lang in subs
                                       if lang not in dict(tracks)]
        info["_subs_files"] = []
        if not tracks:
            return [], info
        folder = os.path.dirname(info["filepath"])
        start, end = info.get("_cut_start"), info.get("_cut_end")
        ext = s.subs_format.lower()
        made = []
        for lang, src in tracks:
            dst = os.path.join(folder, f"sub.{lang}.{ext}")
            try:
                _sub_convert(src, dst, start, end)
                made.append((lang, dst))
            except Exception as ex:
                notes.append(f"{lang}: {ex}")
        if made and s.subs_embed and s.mode != "Audio only":
            self._embed(info, made, dict(subtitle_languages(info)))
        info["_subs_files"] = made if s.subs_file else []
        return [], info

    def _embed(self, info, made, names):
        path = info["filepath"]
        root, ext = os.path.splitext(path)
        ext = ext.lower()
        inputs = []
        for lang, sub in made:
            if ext == ".webm" and not sub.endswith(".vtt"):  # WebM holds WebVTT subtitles only
                vtt = os.path.join(os.path.dirname(sub), f"embed.{lang}.vtt")
                _sub_convert(sub, vtt)
                sub = vtt
            inputs.append((lang, sub))
        args = ["-i", path]
        for _lang, sub in inputs:
            args += ["-i", sub]
        args += ["-map", "0"]
        for i in range(len(inputs)):
            args += ["-map", f"{i + 1}:s:0"]
        args += ["-map_metadata", "0", "-map_chapters", "0", "-c", "copy"]
        if ext in (".mp4", ".m4v", ".mov"):
            args += ["-c:s", "mov_text", "-movflags", "+faststart"]
        for i, (lang, _sub) in enumerate(inputs):
            name = names.get(lang, lang)
            args += [f"-metadata:s:s:{i}", f"language={iso639_2(lang)}", f"-metadata:s:s:{i}", f"title={name}",
                     f"-metadata:s:s:{i}", f"handler_name={name}"]  # (MP4 keeps a track's name as its handler)
        out = f"{root}.subs{ext}"
        try:
            run_ffmpeg(args + [out])
        except Exception as ex:
            try:
                os.remove(out)
            except OSError:
                pass
            raise RuntimeError(f"Adding the subtitles failed: {ex}")
        os.replace(out, path)


class FlacChaptersPP(PostProcessor):
    """ffmpeg leaves the chapters out of FLAC: they're written as tags, the way Ogg files have them
    (CHAPTER000=0:00:12.000, CHAPTER000NAME=Intro), which players such as VLC and foobar2000 read."""

    def run(self, info):
        chapters = info.get("chapters") or []
        if not chapters or not info["filepath"].lower().endswith(".flac"):
            return [], info
        try:
            from mutagen.flac import FLAC

            f = FLAC(info["filepath"])
            for k in [k for k in f.keys() if re.fullmatch(r"chapter\d+(name)?", k, re.I)]:
                del f[k]
            for i, c in enumerate(chapters):
                t = max(0.0, c.get("start_time") or 0.0)
                ms = int(round(t * 1000))
                f[f"CHAPTER{i:03d}"] = f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d}.{ms % 1000:03d}"
                f[f"CHAPTER{i:03d}NAME"] = (c.get("title") or "").strip() or f"Chapter {i + 1}"
            f.save()
        except Exception as ex:
            self.report_warning(f"Couldn't write the chapters: {ex}")
        return [], info


def wants_cover(s):
    return (s.mode == "Audio only" and (s.cover != "Off" or bool(s.thumb))
            and s.audio_format not in NO_COVER_FORMATS)


def holds_thumb(s):
    """Whether the file type can have a picture in it."""
    return final_ext(s) not in ("wav", "webm")


class BadImage(Exception):
    pass


def check_image(path):
    """Raise BadImage with the reason when the file can't be used as a picture."""
    from PIL import Image

    if not os.path.isfile(path):
        raise BadImage(f"The custom thumbnail isn't there anymore: {path}. Choose an image again, or use YouTube's.")
    try:
        with Image.open(path) as im:
            im.load()
    except Exception:
        raise BadImage(f"This image can't be read: {path}. Choose another one, or use YouTube's.") from None


def prepare_thumb(path, folder):
    """The custom image as a JPEG or PNG every player and tag takes. Returns its path in `folder`."""
    from PIL import Image, ImageOps

    check_image(path)
    with Image.open(path) as im:
        turned = im.getexif().get(0x0112, 1) != 1  # phones store photos sideways with a note; few players read it
        plain = (im.format == "JPEG" and im.mode in ("RGB", "L")) or (
            im.format == "PNG" and not getattr(im, "is_animated", False))
        if plain and not turned and max(im.size) <= 2000 and os.path.getsize(path) <= 5_000_000:
            dst = os.path.join(folder, "thumb.jpg" if im.format == "JPEG" else "thumb.png")
            with open(path, "rb") as src, open(dst, "wb") as out:
                out.write(src.read())
            return dst
        im = ImageOps.exif_transpose(im)
        see_through = im.mode in ("RGBA", "LA", "PA") or "transparency" in im.info
        im = im.convert("RGBA" if see_through else "RGB")
        im.thumbnail((2000, 2000))
        dst = os.path.join(folder, "thumb.png" if see_through else "thumb.jpg")
        if see_through:
            im.save(dst, "PNG")
        else:
            im.save(dst, "JPEG", quality=95, subsampling=0)
        return dst


class CustomThumbPP(PostProcessor):
    """Before EmbedThumbnail (audio): gives it the custom image in place of a downloaded thumbnail."""

    def __init__(self, downloader, path):
        super().__init__(downloader)
        self.path = path

    def run(self, info):
        info["thumbnails"] = [{"id": "custom", "url": "", "filepath": self.path}]
        return [], info


class VideoThumbPP(FFmpegPostProcessor):
    """The custom image in an MP4 or MKV (yt-dlp's own step needs ffprobe for MKV)."""

    def __init__(self, downloader, path):
        super().__init__(downloader)
        self.path = path

    def run(self, info):
        path = info["filepath"]
        ext = os.path.splitext(path)[1].lower()
        kind = os.path.splitext(self.path)[1][1:]
        if ext == ".mp4":
            from mutagen.mp4 import MP4, MP4Cover

            with open(self.path, "rb") as f:
                data = f.read()
            f = MP4(path)
            if f.tags is None:
                f.add_tags()
            f.tags["covr"] = [MP4Cover(data, MP4Cover.FORMAT_JPEG if kind == "jpg" else MP4Cover.FORMAT_PNG)]
            f.save()
        elif ext == ".mkv":
            tmp = path[:-4] + ".thumb.mkv"
            self.run_ffmpeg(path, tmp, [*self.stream_copy_opts(), "-attach", self.path,
                                        "-metadata:s:t:0", f"mimetype=image/{'jpeg' if kind == 'jpg' else 'png'}",
                                        "-metadata:s:t:0", f"filename=cover.{kind}"])
            os.replace(tmp, path)
        return [], info


def prepare_cover(im, style):
    """Cover art from a video thumbnail: drop black letterbox bars, then crop square if asked."""
    im = im.convert("RGB")
    w, h = im.size
    box = im.convert("L").point(lambda v: 255 if v > 28 else 0).getbbox()
    if box:
        l, t, r, b = box
        # only trim real bars: a clear band, and never more than half the picture
        if (b - t) < h * 0.96 and (b - t) > h * 0.5:
            im = im.crop((0, t, w, b))
        w, h = im.size
        if (r - l) < w * 0.96 and (r - l) > w * 0.5:
            im = im.crop((l, 0, r, h))
    w, h = im.size
    if style == "Square":
        side = min(w, h)
        x, y = (w - side) // 2, (h - side) // 2
        im = im.crop((x, y, x + side, y + side))
    if max(im.size) > 1280:
        im.thumbnail((1280, 1280))
    return im


class CoverArtPP(PostProcessor):
    """Runs after the thumbnail is written and before EmbedThumbnail: crops it into a clean JPEG cover.

    "Original" keeps YouTube's picture as it is: untouched when it's a JPEG or PNG, else only converted to JPEG
    (players and tags don't take WebP)."""

    def __init__(self, downloader, style):
        super().__init__(downloader)
        self.style = style

    def run(self, info):
        thumbs = info.get("thumbnails") or []
        idx = next((i for i in range(len(thumbs) - 1, -1, -1) if thumbs[i].get("filepath")), None)
        if idx is None:
            return [], info
        src = thumbs[idx]["filepath"]
        dst = os.path.splitext(src)[0] + ".cover.jpg"
        try:
            from PIL import Image

            with Image.open(src) as im:
                if self.style == "Original":
                    if im.format in ("JPEG", "PNG"):
                        return [], info
                    im.convert("RGB").save(dst, "JPEG", quality=95, subsampling=0)
                else:
                    prepare_cover(im, self.style).save(dst, "JPEG", quality=92)
        except Exception:
            # not a picture that can be read (cut off, an error page): the file goes without a cover, rather than
            # EmbedThumbnail failing the whole download on it
            for path in (src, dst):
                try:
                    os.remove(path)
                except OSError:
                    pass
            thumbs[idx].pop("filepath", None)
            return [], info
        thumbs[idx]["filepath"] = dst
        return [src], info


def work_dir(outdir, key):
    """Private folder for one download's intermediate files (same drive as the target: moves are instant).

    Without it, an older 'name.mp4' in the save folder would be taken as already downloaded when a
    video-only/MKV download of the same name passes through 'name.mp4' on its way.
    """
    path = os.path.join(outdir, f".ytdl-{key}")
    os.makedirs(path, exist_ok=True)
    if sys.platform == "win32":
        try:
            import ctypes

            ctypes.windll.kernel32.SetFileAttributesW(path, 0x2)  # hidden
        except Exception:
            pass
    return path


def remove_work_dir(outdir, key):
    import shutil

    shutil.rmtree(os.path.join(outdir, f".ytdl-{key}"), ignore_errors=True)


PROCESSING_MARK = ".processing"
STREAMS_MARK = ".streams"  # which streams the work folder's download is of (see fetch)


@dataclass
class Fetched:
    """A video downloaded (and merged) but not yet processed: what finish() needs."""
    url: str
    s: "Settings"
    outdir: str
    key: str
    cut: "Cut | None"
    convert: bool
    info: dict
    notes: list = None  # set by finish(): what went wrong with subtitles, while the file itself was saved


def fetch(url, s, outdir, key, progress_hook=None, pp_hook=None, cut=None, cancelled=None):
    """First half of a download: the streams, downloaded and merged into the work folder (outdir/.ytdl-key).
    Cutting, converting, tags and cover come in finish(), which can run while the next video downloads.

    `key` names the work folder; reuse it to resume a cancelled download (what's there already isn't downloaded
    again). Raise DownloadCancelled from a hook to stop.
    """
    os.makedirs(outdir, exist_ok=True)
    if s.mode == CHAPTERS_ONLY:
        raw = read_raw(url, cancelled)
        if not raw.get("chapters"):
            raise RuntimeError("This video has no chapters.")
        return Fetched(url, s, outdir, key, cut, False, raw)
    with _reads_lock:
        hit = _reads.get(_read_key(url))
    old = hit is not None and time.time() - hit[0] > 600
    if s.thumb and holds_thumb(s):
        check_image(s.thumb)  # rather now than after the download
    raw = read_raw(url, cancelled)  # before anything is created on disk
    s = s.copy()
    has = (raw.get("subtitles") or {}).keys()
    gone = [c for c in s.subs_langs or [] if c not in has] if wants_subs(s) else []  # (chosen, not there any more)
    s.subs_langs = pick_subtitles(s, has) if wants_subs(s) else []
    if os.path.exists(os.path.join(outdir, f".ytdl-{key}", PROCESSING_MARK)):
        # finish() was stopped half-way: the file may be cut already, so start over rather than cut it again
        remove_work_dir(outdir, key)
    # what decides which streams are downloaded: when Retry comes with other choices (quality, mode, format, audio
    # language, a new key), what an earlier try left is of other streams and must not be continued or reused
    wanted = json.dumps([raw.get("id"), s.mode, build_options(s, outdir, "media").get("format"),
                         _stream_ydl_options(url)], sort_keys=True, default=str)
    mark = os.path.join(outdir, f".ytdl-{key}", STREAMS_MARK)
    if os.path.isdir(os.path.dirname(mark)):
        try:
            with open(mark, encoding="utf-8") as fh:
                before = fh.read()
        except OSError:
            before = None  # (a folder left by an older version: kept, as that version would)
        if before is not None and before != wanted:
            remove_work_dir(outdir, key)
    tmp = work_dir(outdir, key)
    with open(os.path.join(tmp, STREAMS_MARK), "w", encoding="utf-8") as fh:
        fh.write(wanted)
    convert = needs_vp9_conversion(raw, s)
    args = (s, tmp, progress_hook, pp_hook, cut, None, cancelled, convert)
    try:
        try:
            info = _download_streams(raw, *args)
        except DownloadCancelled:
            raise
        except Exception as ex:
            forget_read(url)  # a retry asks again
            # old stream links, or YouTube refusing a read's links now and then (403): read once more and retry
            if block_reason(ex) or not re.search(r"HTTP Error 4\d\d", str(ex)) or not (
                    old or "HTTP Error 403" in str(ex)):
                raise
            try:
                raw = read_raw(url, cancelled)
            except DownloadCancelled:
                raise
            except Exception:
                raise ex from None  # (what went wrong is the download, not the read)
            info = _download_streams(raw, *args)
    except DownloadCancelled:
        raise
    except Exception as ex:
        if isinstance(ex, PostProcessingError) or isinstance(getattr(ex, "exc_info", [None, None])[1],
                                                             PostProcessingError):
            # the parts downloaded, but putting them together failed (a damaged part): Retry would take the same
            # parts again and fail the same way, so it starts over instead
            remove_work_dir(outdir, key)
        better = is_stream_link(url) and stream_error(ex, url, raw)
        if better:
            raise RuntimeError(better) from ex
        raise
    return Fetched(url, s, outdir, key, cut, convert, info,
                   [f"{c}: the video doesn't have these subtitles any more" for c in gone])


def finish(f, filename, pp_hook=None, cut_progress=None, cancelled=None):
    """Second half: cut, convert, tags, cover; then the file goes to outdir/filename.ext (numbered if taken).
    Returns its path."""
    if f.s.mode == CHAPTERS_ONLY:
        return _write_chapters(f, filename)
    tmp = work_dir(f.outdir, f.key)
    open(os.path.join(tmp, PROCESSING_MARK), "w").close()
    info = _process(f, tmp, pp_hook, cut_progress, cancelled)
    if cancelled and cancelled():  # (yt-dlp's own converters don't stop on Cancel: the file isn't kept then)
        raise DownloadCancelled("Cancelled")
    ext = final_ext(f.s)
    produced = os.path.join(tmp, f"media.{ext}")
    if not os.path.isfile(produced):
        produced = (info or {}).get("filepath")
        if not produced or not os.path.isfile(produced):
            raise RuntimeError("Download finished but the output file is missing.")
        ext = os.path.splitext(produced)[1].lstrip(".")
    # name.en.srt goes next to name.mp4: one name that's free for the file and all its subtitle files, so an old
    # name.en.srt never makes it name.en (2).srt, which players wouldn't take as the video's
    sub_files = (info or {}).get("_subs_files") or []
    ends = [ext] + [f"{lang}.{os.path.splitext(sub)[1].lstrip('.')}" for lang, sub in sub_files]
    base, n = filename, 2
    while any(os.path.exists(os.path.join(f.outdir, f"{base}.{e}")) for e in ends):
        base, n = f"{filename} ({n})", n + 1
    target = os.path.join(f.outdir, f"{base}.{ext}")
    os.replace(produced, target)
    f.notes = list(f.notes or []) + list((info or {}).get("_subs_notes") or [])
    for (lang, sub), end in zip(sub_files, ends[1:]):
        os.replace(sub, os.path.join(f.outdir, f"{base}.{end}"))
    remove_work_dir(f.outdir, f.key)
    chapters = (info or {}).get("chapters") or []  # (cut and moved like the file's own, when it's cut)
    if f.s.chapters_file in CHAPTER_EXT and chapters:
        try:
            write_chapters_file(f.outdir, os.path.splitext(os.path.basename(target))[0], f.s.chapters_file, chapters,
                                f.info, f.url, (info or {}).get("duration"), audio_file=os.path.basename(target))
        except OSError as ex:
            raise RuntimeError(f"Saved {os.path.basename(target)}, but not its chapters file: {ex}")
    return target


def write_chapters_file(outdir, name, fmt, chapters, raw, url, duration, audio_file):
    """The chapters as a file outdir/name.ext (numbered if taken). Returns its path."""
    ext = CHAPTER_EXT.get(fmt, "txt")
    target = os.path.join(outdir, f"{unique_base(outdir, name, ext)}.{ext}")
    meta = {"title": raw.get("title"), "channel": raw.get("channel") or raw.get("uploader"),
            "url": raw.get("webpage_url") or url}
    # (errors="replace": a title with half of a broken emoji in it can't be written as UTF-8)
    with open(target + ".part", "w", encoding="utf-8", errors="replace", newline="\r\n") as out:
        out.write(chapters_text(chapters, fmt, meta, duration, audio_file=audio_file))
    os.replace(target + ".part", target)
    return target


def _write_chapters(f, filename):
    chapters = f.info.get("chapters") or []
    if f.cut is not None:
        chapters = clip_chapters(chapters, f.cut, f.info.get("duration"))
        if not chapters:
            raise RuntimeError("The cut has no chapters in it.")
    ext = final_ext(f.s)
    base = unique_base(f.outdir, filename, ext)
    duration = f.cut.length if f.cut is not None else f.info.get("duration")
    # a CUE sheet points to the audio next to it: the same name, in the default audio format
    return write_chapters_file(f.outdir, base, f.s.chapters_format, chapters, f.info, f.url, duration,
                               audio_file=f"{base}.{f.s.audio_format.lower()}")


def download(url, s, outdir, filename, key, progress_hook=None, pp_hook=None, cut=None, cut_progress=None,
             cancelled=None):
    """Download one video and return the final path (fetch, then finish)."""
    f = fetch(url, s, outdir, key, progress_hook, pp_hook, cut, cancelled)
    return finish(f, filename, pp_hook, cut_progress, cancelled)


def _make_ydl(s, tmp, progress_hook, pp_hook, cut, cut_progress, cancelled, convert, portrait=False, url=None):
    """The YoutubeDL with every option and post-processing step of this download (both halves build the same)."""
    opts = build_options(s, tmp, "media", cut, convert, portrait)
    opts.update(_stream_ydl_options(url))
    # app files deleted mid-download (temp cleaners) are put back before ffmpeg merges or converts
    repair = lambda d: selfrepair.check() if d.get("status") in ("finished", "started") else selfrepair.ensure()  # noqa: E731
    opts["progress_hooks"] = [repair] + ([progress_hook] if progress_hook else [])
    opts["postprocessor_hooks"] = [repair] + ([pp_hook] if pp_hook else [])
    subs = s.subs_langs if wants_subs(s) else None  # (fetch() turned the preferences into this video's languages)
    if subs:
        opts.update({"writesubtitles": True, "writeautomaticsub": False, "subtitlesformat": "vtt/srt/best",
                     "subtitleslangs": [re.escape(c) for c in subs]})
    ydl = new_ydl(opts)
    if subs:  # after cutting and tags, before the thumbnail goes in
        _lenient_subtitles(ydl)
        ydl.add_post_processor(SubsPP(ydl, s))
    if s.thumb and holds_thumb(s):
        thumb = prepare_thumb(s.thumb, tmp)
        if s.mode == "Audio only":
            ydl.add_post_processor(CustomThumbPP(ydl, thumb), when="before_dl")
        else:
            ydl.add_post_processor(VideoThumbPP(ydl, thumb))
    elif opts.get("writethumbnail"):
        ydl.add_post_processor(CoverArtPP(ydl, s.cover), when="before_dl")
    if wants_chapters(s) and s.mode == "Audio only" and s.audio_format == "FLAC":
        ydl.add_post_processor(FlacChaptersPP(ydl))
    if convert:  # before tags and thumbnail, which then see the WebM
        ydl._pps["post_process"].insert(0, ToVP9PP(ydl, cut_progress, cancelled))
    if cut is not None:
        # must run before audio extraction / remuxing, so it goes first in the post_process list
        ydl._pps["post_process"].insert(0, CutPP(ydl, cut, s.mode == "Audio only", cut_progress, cancelled,
                                                 vp9=convert))
    if s.mode == "Video only":  # first: a stream that came with sound (see build_options) loses it before the rest
        ydl._pps["post_process"].insert(0, DropAudioPP(ydl))
    return ydl


def _download_streams(raw, s, tmp, progress_hook, pp_hook, cut, cut_progress, cancelled, convert):
    """Download and merge only: the post-processing steps are taken out (finish() runs them). yt-dlp's own
    fixes and the merge run here (they come with the download, not from the post-processing list)."""
    url = raw.get("original_url") or raw.get("webpage_url")
    with _make_ydl(s, tmp, progress_hook, pp_hook, cut, cut_progress, cancelled, convert, is_portrait(raw),
                   url) as ydl:
        held = _HoldPP(ydl)  # the full info where processing would start (the result keeps only the file name)
        ydl._pps["post_process"], ydl._pps["after_move"] = [held], []
        raw = copy.deepcopy(raw)
        if s.tags:
            tags = source_tags(raw)
            raw.update({f"meta_{k}": v for k, v in tags.items()})  # FFmpegMetadata writes every meta_ field
            raw["meta_comment"] = source_comment(tags)
        ydl.process_ie_result(raw, download=True)
    info = held.info
    if not info or not info.get("filepath") or not os.path.isfile(info["filepath"]):
        raise RuntimeError("The download finished but its file is missing.")
    info["__postprocessors"] = []  # the merge and fixes ran already
    info.pop("__files_to_move", None)
    return info


class _HoldPP(PostProcessor):
    def __init__(self, downloader):
        super().__init__(downloader)
        self.info = None

    def run(self, info):
        self.info = dict(info)
        return [], info


def _process(f, tmp, pp_hook, cut_progress, cancelled):
    with _make_ydl(f.s, tmp, None, pp_hook, f.cut, cut_progress, cancelled, f.convert) as ydl:
        if f.s.tags:
            ydl.add_post_processor(SourceTagsPP(ydl, source_tags(f.info)))
        info = dict(f.info)
        return ydl.post_process(info["filepath"], info)


__all__ = [
    "MODES", "CHAPTERS_ONLY", "SUBTITLE_FORMATS", "COMMON_LANGUAGES", "VIDEO_FORMATS", "AUDIO_FORMATS", "AUDIO_QUALITIES", "VIDEO_FORMAT_HELP", "DownloadCancelled",
    "Entry", "Playlist", "VideoInfo", "Settings", "classify_link", "playlist_url", "video_url",
    "fetch_playlist", "fetch_video", "download", "fetch", "finish", "Fetched", "final_ext", "safe_filename",
    "unique_base",
    "clean_error", "fmt_duration", "fmt_bytes", "find_ffmpeg", "resource_path", "app_dir",
]
