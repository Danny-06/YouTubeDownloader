"""The sites the app knows by name: how to tell a link is from one, how its card looks (the badge), and what it has
(sound only, sign-ins, chapters / subtitles, its qualities, its own defaults). Any other site yt-dlp reads works too,
as "Other sites" with no badge.

A link's site comes from its host; mirror domains (xHamster, Txxx and others have many) are found by asking yt-dlp's
extractors of the listed sites, so a mirror yt-dlp knows is that site too.
"""
import functools
import re
import urllib.parse
from dataclasses import dataclass, field

VIDEO_STEPS = ("Best", "2160p", "1440p", "1080p", "720p", "480p", "360p")
POST_STEPS = ("Best", "1080p", "720p", "480p", "360p")  # (what posts have: X, Instagram, TikTok, Facebook)
OTHER = "other"  # the defaults of every site without its own


@dataclass(frozen=True)
class Site:
    key: str
    name: str
    hosts: tuple  # domains (each with its subdomains)
    ies: tuple = ()  # yt-dlp extractor keys (prefixes) of the site: they know its mirrors
    color: tuple = (90, 90, 100)  # the badge
    mark: str = ""  # the badge's letters ("" for the three drawn ones)
    audio: bool = False  # sound only (SoundCloud): every card is Audio only
    login: bool = False  # File > Sign-ins helps (posts only for signed-in people); YouTube never gets them
    extras: bool = False  # can have chapters and subtitles (the card's Chapters / Subtitles buttons)
    steps: tuple = VIDEO_STEPS  # the defaults' quality list
    own_defaults: bool = False  # its own defaults (else Other sites')
    adult: bool = False
    modes: tuple = field(default=None)  # the modes its cards offer (None: all)


SITES = (
    Site("youtube", "YouTube", ("youtube.com", "youtu.be", "youtube-nocookie.com"), ("Youtube",), (255, 0, 51),
         extras=True, own_defaults=True),
    Site("x", "X", ("x.com", "twitter.com", "vxtwitter.com", "fxtwitter.com", "fixupx.com", "fixvx.com",
                    "twittpr.com"), ("Twitter",), (15, 15, 15), login=True, steps=POST_STEPS, own_defaults=True),
    Site("instagram", "Instagram", ("instagram.com", "ddinstagram.com", "kkinstagram.com"), ("Instagram",),
         (214, 41, 118), login=True, steps=POST_STEPS, own_defaults=True),
    Site("tiktok", "TikTok", ("tiktok.com",), ("TikTok",), (16, 16, 20), "♪", login=True,
         steps=("Best", "1080p", "720p", "540p", "480p", "360p"), own_defaults=True),
    Site("facebook", "Facebook", ("facebook.com", "fb.watch", "fb.com"), ("Facebook",), (24, 119, 242), "f",
         login=True, steps=POST_STEPS, own_defaults=True),
    # (read by the app's own extractors.ThreadsIE: yt-dlp has none)
    Site("threads", "Threads", ("threads.com", "threads.net"), ("Threads",), (16, 16, 16), "@", login=True,
         steps=POST_STEPS),
    Site("soundcloud", "SoundCloud", ("soundcloud.com", "snd.sc"), ("Soundcloud",), (255, 85, 0), "SC", audio=True,
         own_defaults=True, modes=("Audio only",)),
    Site("spotify", "Spotify", ("spotify.com", "spotify.link"), ("Spotify",), (30, 185, 84), "♫", own_defaults=True,
         modes=("Audio only", "Video + audio")),
    Site("twitch", "Twitch", ("twitch.tv",), ("Twitch",), (145, 70, 255), "Tw", login=True, extras=True,
         steps=("Best", "1080p", "720p", "480p", "360p", "160p")),
    Site("dailymotion", "Dailymotion", ("dailymotion.com", "dai.ly"), ("Dailymotion",), (0, 13, 26), "d",
         extras=True),
    Site("niconico", "Niconico", ("nicovideo.jp", "nico.ms"), ("Niconico", "Nicovideo"), (60, 60, 60), "N",
         login=True, extras=True),
    Site("iwara", "Iwara", ("iwara.tv",), ("Iwara",), (0, 115, 128), "I", login=True, adult=True),
    Site("pornhub", "Pornhub", ("pornhub.com", "pornhub.org", "pornhub.net", "pornhubpremium.com"), ("PornHub",),
         (255, 153, 0), "ph", adult=True),
    Site("xvideos", "XVideos", ("xvideos.com", "xvideos.es", "xvideos2.com", "xvideos3.com"), ("XVideos",),
         (222, 38, 38), "XV", adult=True),
    Site("xnxx", "XNXX", ("xnxx.com", "xnxx.es", "xnxx.tv"), ("XNXX",), (25, 94, 200), "XN", adult=True),
    Site("xhamster", "xHamster", ("xhamster.com", "xhamster.desi", "xhamster.one", "xhamster2.com", "xhamster3.com"),
         ("XHamster",), (234, 97, 37), "xH", adult=True),
    Site("redtube", "RedTube", ("redtube.com", "redtube.net", "redtube.com.br"), ("RedTube",), (204, 0, 0), "RT",
         adult=True),
    Site("youporn", "YouPorn", ("youporn.com",), ("YouPorn",), (236, 86, 124), "YP", adult=True),
    Site("spankbang", "SpankBang", ("spankbang.com", "spankbang.party"), ("SpankBang",), (178, 34, 52), "SB",
         adult=True),
    Site("eporner", "Eporner", ("eporner.com",), ("Eporner",), (16, 65, 120), "EP", adult=True),
    Site("tnaflix", "TNAFlix", ("tnaflix.com",), ("TNAFlix",), (232, 108, 0), "TF", adult=True),
    Site("txxx", "Txxx", ("txxx.com", "txxx.tube", "vxxx.com"), ("Txxx",), (0, 118, 190), "TX", adult=True),
    Site("rule34video", "Rule34Video", ("rule34video.com",), ("Rule34Video",), (46, 125, 50), "R34", adult=True),
    Site("peekvids", "PeekVids", ("peekvids.com", "playvids.com"), ("PeekVids", "PlayVids"), (90, 50, 140), "PV",
         adult=True),
)
BY_KEY = {s.key: s for s in SITES}
OWN_DEFAULTS = tuple(s.key for s in SITES if s.own_defaults) + (OTHER,)


def get(key):
    return BY_KEY.get(key)


def _host(url):
    try:
        host = (urllib.parse.urlparse(url.strip()).hostname or "").lower()
    except (ValueError, AttributeError):
        return ""
    return host[4:] if host.startswith("www.") else host


def _by_host(host):
    for s in SITES:
        if any(host == h or host.endswith("." + h) for h in s.hosts):
            return s.key
    return ""


@functools.lru_cache(maxsize=1)
def _extractors():
    """(site key, yt-dlp extractor class) for the listed sites' extractors (yt-dlp's lazy ones: cheap to ask)."""
    try:
        from yt_dlp.extractor import gen_extractor_classes
    except Exception:
        return ()
    out = []
    for ie in gen_extractor_classes():
        key = ie.ie_key()
        for s in SITES:
            if s.key != "youtube" and any(key.startswith(p) for p in s.ies):
                out.append((s.key, ie))
                break
    return tuple(out)


@functools.lru_cache(maxsize=4096)
def site_of(url):
    """The site key of a link ('youtube', 'x', 'pornhub'…), or '' for a site not listed here."""
    if isinstance(url, str) and url.strip().lower().startswith("spotify:"):
        return "spotify"
    host = _host(url)
    if not host:
        return ""
    key = _by_host(host)
    if key:
        return key
    if not re.match(r"https?://", url.strip(), re.I):
        return ""
    for site, ie in _extractors():  # a mirror domain yt-dlp knows
        try:
            if ie.suitable(url):
                return site
        except Exception:
            pass
    return ""


def extractor_of(url):
    """yt-dlp's extractor class for a link of a listed site (None when not found)."""
    site = site_of(url)
    for key, ie in _extractors():
        if key == site:
            try:
                if ie.suitable(url):
                    return ie
            except Exception:
                pass
    return None


def error_site(msg):
    """The site an error from yt-dlp is about, by the "[extractor]" it starts with: its key, or ''."""
    m = re.search(r"\[([\w:.-]+)\]", msg or "")
    if not m:
        return ""
    name = m.group(1).lower().split(":")[0]
    for s in SITES:
        if any(name.startswith(p.lower()) for p in s.ies):
            return s.key
    return ""
