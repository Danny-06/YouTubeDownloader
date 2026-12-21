"""Spotify links: tracks, albums, playlists and artists (their popular tracks).

What each track is (title, artists, album, date, length, cover) comes from Spotify's public embed pages, without an
account. The sound is the same recording found on YouTube: Spotify's own audio is DRM-protected and is not touched.
The approach is Sunnify's (github.com/sunnypatell/sunnify-spotify-downloader): the embed pages' __NEXT_DATA__, the
album name from the track page's og:description (served to link-preview crawlers), and YouTube results matched by
title, artist, length, and words that name another cut of the song. Its license allows no changed copies, so this is
the app's own code, written from reading it.

No YouTube requests are made here: engine.read_raw does the search (find_query, pick) and the read, in YouTube's lane.
"""
import html as _html
import json
import re
import threading
import time
import unicodedata

LINK = re.compile(r"(?:https?://(?:open|play)\.spotify\.com/(?:intl-[a-z]{2}(?:-[a-z]{2,4})?/)?(?:embed/)?"
                  r"(?:user/[^/?#]+/)?|spotify:(?:user:[^:]+:)?)"
                  r"(track|album|playlist|artist|episode|show)[/:]([A-Za-z0-9]{10,40})", re.I)
SHORT = re.compile(r"https?://(?:spotify\.link|spoti\.fi)/\S+", re.I)  # share links that lead to open.spotify.com
PODCAST = ("episode", "show")
PODCAST_ERROR = "Spotify podcasts (episodes and shows) can't be downloaded: only tracks, albums, playlists and artists."
_EMBED = "https://open.spotify.com/embed/{kind}/{id}"
_PAGE = "https://open.spotify.com/{kind}/{id}"
_SPCLIENT = "https://spclient.wg.spotify.com/playlist/v2/playlist/{id}"
_BROWSER = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 "
            "Safari/537.36")
_CRAWLER = "facebookexternalhit/1.1"  # (the track page has og:description only for link-preview crawlers)
DURATION_SLACK = 30  # seconds: the same title further off is another cut (live, extended, remix)
CATALOG_SLACK = 10  # seconds: a YouTube Music song by the artist this close is the track (single vs album cut)


class SpotifyError(RuntimeError):
    pass


def parse(url):
    """(kind, id) of a Spotify link or spotify: URI ('track', 'album', 'playlist', 'artist'), or (None, None)."""
    m = LINK.search(url or "")
    return (m.group(1).lower(), m.group(2)) if m else (None, None)


def resolve(url):
    """A spotify.link / spoti.fi share link: the open.spotify.com link it leads to (one request). Other links as
    they are."""
    if not isinstance(url, str) or not SHORT.match(url.strip()) or parse(url)[0]:
        return url
    import yt_dlp
    from yt_dlp.networking import Request

    try:
        with yt_dlp.YoutubeDL({"quiet": True, "no_warnings": True}) as ydl:
            with ydl.urlopen(Request(url.strip(), headers={"User-Agent": _BROWSER})) as r:
                final = r.url
                page = "" if parse(final)[0] else r.read(200000).decode("utf-8", "replace")
    except Exception as ex:
        raise SpotifyError(f"Couldn't open the Spotify share link: {ex}")
    if parse(final)[0]:
        return final
    m = LINK.search(page)  # (some share pages say where they lead instead of redirecting)
    if m:
        return _PAGE.format(kind=m.group(1).lower(), id=m.group(2))
    raise SpotifyError("This Spotify share link doesn't lead to a track, an album, a playlist or an artist.")


def canonical(url):
    kind, sid = parse(url)
    return _PAGE.format(kind=kind, id=sid) if kind else url


def track_url(tid):
    return _PAGE.format(kind="track", id=tid)


def is_track(url):
    return parse(url)[0] == "track"


# ---- reading Spotify ----------------------------------------------------------
def _get(url, ua=_BROWSER, headers=None):
    """A page's text, through yt-dlp's networking (its certificates and proxy settings)."""
    import yt_dlp
    from yt_dlp.networking import Request
    from yt_dlp.networking.exceptions import HTTPError

    h = {"User-Agent": ua, "Accept-Language": "en-US,en;q=0.9",
         "Accept": "text/html,application/xhtml+xml,application/json;q=0.9,*/*;q=0.8"}
    h.update(headers or {})
    try:
        with yt_dlp.YoutubeDL({"quiet": True, "no_warnings": True}) as ydl:
            with ydl.urlopen(Request(url, headers=h)) as r:
                return r.read().decode("utf-8", "replace")
    except HTTPError as ex:
        if ex.status == 429:
            raise SpotifyError("[spotify] HTTP Error 429: Spotify is limiting requests for now") from None
        if ex.status in (401, 403, 404):
            raise SpotifyError("Spotify shows nothing for this link: it's private, removed, or not available in your "
                               "country.") from None
        raise SpotifyError(f"Spotify answered HTTP {ex.status}.") from None


def _next_data(page):
    m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.+?)</script>', page, re.S)
    if not m:
        raise SpotifyError("Spotify's page has changed: its track data isn't where it was.")
    try:
        return json.loads(m.group(1))
    except ValueError:
        raise SpotifyError("Spotify's page has changed: its track data can't be read.") from None


def _find(d, key, depth=7):
    """The first dict (depth first) that has key."""
    if not isinstance(d, dict) or depth <= 0:
        return None
    if key in d:
        return d
    for v in d.values():
        hit = _find(v, key, depth - 1)
        if hit is not None:
            return hit
    return None


def _entity(data):
    props = (data.get("props") or {}).get("pageProps") or {}
    for path in (("state", "data", "entity"), ("data", "entity"), ("entity",)):
        d = props
        for k in path:
            d = d.get(k) if isinstance(d, dict) else None
        if isinstance(d, dict):
            return d, props
    hit = _find(props, "trackList") or _find(props, "uri")
    if hit is not None:
        return hit, props
    if "status" in props and "state" not in props:  # Spotify's own error page
        raise SpotifyError("Spotify shows nothing for this link: it's private, removed, or not available in your "
                           "country.")
    raise SpotifyError("Spotify's page has changed: its track data isn't where it was.")


def _token(props):
    for path in (("state", "settings", "session"), ("settings", "session"), ("session",)):
        d = props
        for k in path:
            d = d.get(k) if isinstance(d, dict) else None
        if isinstance(d, dict) and d.get("accessToken"):
            return d["accessToken"]
    return None


def _cover(entity):
    """The widest picture (Spotify lists 64, 300 and 640 px ones in no fixed order)."""
    pics = []
    for holder, key in (("visualIdentity", "image"), ("coverArt", "sources"), ("images", None)):
        v = entity.get(holder)
        v = v.get(key) if key and isinstance(v, dict) else v
        if isinstance(v, list):
            pics += [p for p in v if isinstance(p, dict) and isinstance(p.get("url"), str)]
    if not pics:
        return None
    return max(pics, key=lambda p: p.get("maxWidth") or p.get("width") or 0)["url"]


def _date(entity):
    rd = entity.get("releaseDate")
    if isinstance(rd, dict):
        rd = rd.get("isoString") or rd.get("year")
    m = re.match(r"(\d{4})(?:-(\d\d)-(\d\d))?", str(rd or ""))
    return "".join(x for x in m.groups() if x) if m else ""  # YYYYMMDD or YYYY


def _artists(entity):
    a = entity.get("artists")
    if isinstance(a, list):
        names = [x.get("name") for x in a if isinstance(x, dict) and x.get("name")]
        if names:
            return names
    sub = entity.get("subtitle") or ""
    return [n.strip() for n in re.split(r",\s*", sub) if n.strip()] if isinstance(sub, str) else []


_known = {}  # track id -> what an album / playlist already told about it (fewer requests when its card is read)
_known_lock = threading.Lock()


def _remember(tid, **fields):
    with _known_lock:
        d = _known.setdefault(tid, {})
        d.update({k: v for k, v in fields.items() if v})
        while len(_known) > 5000:
            _known.pop(next(iter(_known)))


def _album_from_page(tid):
    """The album name: the track page's og:description is 'Artist · Album · Song · Year'."""
    try:
        page = _get(_PAGE.format(kind="track", id=tid), ua=_CRAWLER)
    except SpotifyError:
        return ""
    m = re.search(r'<meta\s+(?=[^>]*\bproperty="og:description")[^>]*\bcontent="([^"]*)"', page, re.I)
    parts = _html.unescape(m.group(1)).split(" · ") if m else []
    return parts[1].strip() if len(parts) >= 3 else ""


def track(tid):
    """What a track is: {id, title, artists [names], album, date (YYYYMMDD / YYYY), duration (s), cover, number,
    explicit}. Raises SpotifyError."""
    with _known_lock:
        known = dict(_known.get(tid) or {})
    if all(known.get(k) for k in ("title", "artists", "duration", "cover", "album")):
        return dict(known, id=tid)  # (an album told everything)
    entity, _ = _entity(_next_data(_get(_EMBED.format(kind="track", id=tid))))
    duration = entity.get("duration")
    t = {"id": tid,
         "title": entity.get("name") or entity.get("title") or known.get("title") or "",
         "artists": _artists(entity) or known.get("artists") or [],
         "duration": (duration / 1000 if isinstance(duration, (int, float)) and duration > 1000 else duration)
         or known.get("duration"),
         "cover": _cover(entity) or known.get("cover"),
         "date": _date(entity) or known.get("date") or "",
         "explicit": bool(entity.get("isExplicit")),
         "number": known.get("number"),
         "album": known.get("album") or ""}
    if not t["title"]:
        raise SpotifyError("Spotify's page has changed: the track's title isn't where it was.")
    if not t["album"]:
        t["album"] = _album_from_page(tid)
    _remember(tid, **{k: v for k, v in t.items() if k != "id"})
    return t


def collection(url):
    """An album, playlist or artist: {title, owner, kind, cover, note, tracks: [{id, title, artists, duration, number,
    cover}]}. note: what's missing ('' when nothing). Raises SpotifyError."""
    kind, cid = parse(resolve(url))
    if kind in PODCAST:
        raise SpotifyError(PODCAST_ERROR)
    if kind not in ("album", "playlist", "artist"):
        raise SpotifyError("This Spotify link isn't an album, a playlist or an artist.")
    entity, props = _entity(_next_data(_get(_EMBED.format(kind=kind, id=cid))))
    title = entity.get("name") or entity.get("title") or "Spotify"
    owner = entity.get("subtitle") or ""
    if isinstance(owner, list):
        owner = ", ".join(x.get("name", "") for x in owner if isinstance(x, dict))
    picture = _cover(entity)  # (an album's cover, a playlist's or artist's picture)
    cover = picture if kind == "album" else None
    date = _date(entity) if kind == "album" else ""
    tracks, seen = [], set()
    for n, row in enumerate(entity.get("trackList") or [], 1):
        if not isinstance(row, dict):
            continue
        m = re.match(r"spotify:track:(\w+)", row.get("uri") or "")
        if not m or m.group(1) in seen:
            continue
        tid = m.group(1)
        seen.add(tid)
        duration = row.get("duration")
        t = {"id": tid, "title": row.get("title") or row.get("name") or "",
             "artists": _artists(row) or ([owner] if kind == "album" and owner else []),
             "duration": duration / 1000 if isinstance(duration, (int, float)) and duration > 1000 else duration,
             "number": n if kind == "album" else None, "playable": row.get("isPlayable", True) is not False}
        _remember(tid, title=t["title"], artists=t["artists"], duration=t["duration"],
                  **({"album": title, "cover": cover, "date": date, "number": n} if kind == "album" else {}))
        with _known_lock:
            t["cover"] = (_known.get(tid) or {}).get("cover") or picture
        tracks.append(t)
    note = ""
    if kind == "playlist":
        more = _more_playlist_tracks(cid, _token(props), seen)
        if more is None:
            if len(tracks) >= EMBED_MAX:
                note = (f"Spotify showed only the first {len(tracks)} tracks of this playlist: the rest couldn't be "
                        "read.")
        else:
            for t in more:
                t.setdefault("cover", picture)
            tracks += more
            if any(not t["title"] for t in more):
                note = "Some tracks' names couldn't be read from Spotify (shown as Unknown track)."
    return {"title": title, "owner": owner, "kind": kind, "cover": picture, "note": note, "tracks": tracks}


EMBED_MAX = 100  # tracks a playlist's embed page lists


def _more_playlist_tracks(pid, token, seen):
    """The embed page lists a playlist's first 100 tracks: the rest come from Spotify's playlist API (with the
    page's anonymous token), each track's name from its own embed page. None when the list can't be read."""
    if not token:
        return None
    try:
        data = json.loads(_get(_SPCLIENT.format(id=pid), headers={"Authorization": f"Bearer {token}",
                                                                 "Accept": "application/json"}))
    except Exception:
        return None
    ids = []
    for item in ((data.get("contents") or {}).get("items") or []):
        m = re.match(r"spotify:track:(\w+)", (item or {}).get("uri") or "")
        if m and m.group(1) not in seen:
            seen.add(m.group(1))
            ids.append(m.group(1))
    if not ids:
        return []
    import concurrent.futures as cf

    def one(tid):
        for attempt in range(2):  # (a second try after a pause: Spotify answers 429 to many reads at once)
            try:
                t = track(tid)
                return {"id": tid, "title": t["title"], "artists": t["artists"], "duration": t["duration"],
                        "number": None, "playable": True, **({"cover": t["cover"]} if t.get("cover") else {})}
            except Exception:
                if attempt == 0:
                    time.sleep(2)
        return {"id": tid, "title": "", "artists": [], "duration": None, "number": None, "playable": True}
    with cf.ThreadPoolExecutor(4) as pool:
        return list(pool.map(one, ids))


# ---- matching YouTube results ------------------------------------------------------
# Words that name another cut of a song: an upload carrying one the Spotify track doesn't is a different recording,
# often with the same title, artist and length.
_CUTS = (r"instrumental|inst|karaoke|off vocal|acapella|a cappella|cover|covered by|remix|mashup|live|ao vivo|en vivo|"
         r"en directo|concert|acoustic|acustic[oa]|unplugged|piano ver(?:sion)?|sped up|speed up|slowed|nightcore|"
         r"reverb|8d|\d+d audio|bass ?boosted|reaction|tutorial|lesson|extended|loop|1 hour|10 hours|"
         r"(?:chinese|english|japanese|korean|spanish) ver(?:sion)?|tv size|tv ver(?:sion)?|short ver(?:sion)?")
_CUTS_RE = re.compile(rf"(?<!\w)(?:{_CUTS})(?!\w)")
_SAME = {"inst": "instrumental", "a cappella": "acapella", "ao vivo": "live", "en vivo": "live", "en directo": "live",
         "acustico": "acoustic", "acustica": "acoustic", "speed up": "sped up", "covered by": "cover"}


def _fold(s):
    s = "".join(c for c in unicodedata.normalize("NFKD", s or "") if not unicodedata.combining(c))
    return "".join(str(unicodedata.decimal(c)) if c.isdecimal() and not c.isascii() else c for c in s).lower()


def normalize(s, brackets=False):
    """Lower case, no accents, no (…) / […] parts or feat. tail, letters and digits of any script only.
    brackets: keep what's in the brackets (uploads often put the song's name there: "[Artist] [Song] lyrics")."""
    s = _fold(s)
    if not brackets:
        s = re.sub(r"\([^)]*\)|\[[^\]]*\]|【[^】]*】", " ", s)  # (「…」 often holds the song's name: kept)
        s = re.sub(r"\s(?:feat\.?|ft\.?|featuring)\s.*$", "", s)
    s = s.replace("'", "").replace("’", "")
    s = "".join(c if c.isspace() or unicodedata.category(c)[0] in "LNM" else " " for c in s)
    return re.sub(r"\s+", " ", s).strip()


def _romaji(s):
    """Japanese romanized both ways counts the same: long vowels written ou / oo / uu / oh or as one letter
    (Jouken / Joken, Tookyoo / Tokyo), and the particle wo / o."""
    s = re.sub(r"(?<=[a-z])(?:ou|oo|oh(?![aeiou]))", "o", s)
    s = re.sub(r"(?<=[a-z])uu", "u", s)
    return re.sub(r"\bwo\b", "o", s)


def _holds(text, target):
    """Whether a normalized title holds the normalized track title (words for short ones), romanized either way."""
    for a, b in ((text, target), (_romaji(text), _romaji(target))):
        if b in a if len(b) >= 4 else f" {b} " in f" {a} ":  # (short ones as whole words: "2.0" is "2 0")
            return True
    return False


def _core(title):
    """Spotify's title without the ' - Remastered 2011' / ' - Live' part it adds to tell releases apart."""
    return (title or "").split(" - ", 1)[0]


def _cut_words(text):
    return {_SAME.get(w, w) for w in _CUTS_RE.findall(re.sub(r"[\W_]+", " ", _fold(text)))}


def _artist_tokens(artists):
    out = []
    for a in artists or []:
        out += [normalize(p) for p in re.split(r"\s*(?:,|&|\bx\b|\bfeat\.?|\bft\.?)\s*", a, flags=re.I)]
    return [t for t in out if t]


def _channel_is(entry, artist):
    words = normalize(entry.get("channel") or entry.get("uploader") or "").split()
    words = [w for w in words if w != "topic"]
    name = artist.split()
    if not name or not words:
        return False
    if any(words[i:i + len(name)] == name for i in range(len(words) - len(name) + 1)):
        return True
    squeezed = "".join(words)
    squeezed = squeezed[:-4] if squeezed.endswith("vevo") else squeezed
    return "".join(name) == squeezed


def queries(t):
    """The YouTube searches to try, best first."""
    artists = " ".join(t.get("artists") or [])
    first = f"{t['title']} {artists} audio".strip()
    plain = re.sub(r"\s+", " ", re.sub(r"[(\[{].*?[)\]}]", " ", f"{_core(t['title'])} {artists}")).strip()
    return [first] + ([plain] if plain and plain.lower() != first.lower() else [])


def music_query(t):
    """The YouTube Music search: artists first, as the catalog is searched best."""
    return f"{' '.join(t.get('artists') or [])} {_core(t['title'])}".strip()


def _by_artist(e, artists):
    """Whether a result is by one of the track's artists: a YouTube Music song by its credited artists, else the
    upload's channel (the artist's own, VEVO, Official)."""
    if e.get("artists"):
        credited = [normalize(a) for a in e["artists"]]
        return any(a == c or a.replace(" ", "") == c.replace(" ", "") for a in artists for c in credited)
    return any(_channel_is(e, a) for a in artists)


def _same_album(a, b):
    a, b = normalize(a), normalize(b)
    return bool(a and b) and (a == b or a in b or b in a)


def official(t, e):
    """Whether a result is the artist's own upload: a YouTube Music song by the track's artist within
    CATALOG_SLACK, or their channel or a "Topic" one within 3 s. No need to search further then."""
    d, duration = e.get("duration"), t.get("duration")
    if not (d and duration):
        return False
    if e.get("catalog") and abs(d - duration) <= CATALOG_SLACK:
        return _by_artist(e, _artist_tokens(t.get("artists")))
    if abs(d - duration) > 3:
        return False
    channel = normalize(e.get("channel") or e.get("uploader") or "")
    return "topic" in channel.split() or _by_artist(e, _artist_tokens(t.get("artists")))


def pick(t, entries):
    """The YouTube result (a flat search entry) that is this Spotify track, or None (see candidates)."""
    found = candidates(t, entries)
    return found[0] if found else None


def candidates(t, entries):
    """The YouTube results (flat search entries) that are this Spotify track, best first.

    Its title holds the track's title (Spotify's ' - Live' kind of suffix left out), it names no other cut the track
    doesn't (cover, live, instrumental, sped up…), the artist is in its title or is its channel (artists only in
    non-Latin script are left out of that: YouTube usually writes them in Latin letters), and its length is within
    DURATION_SLACK of the track's. Of those, an upload within 3 s from the artist's channel or a "Topic" one is taken
    first, then the closest length.

    The title may be in the upload's brackets ("[Artist] [Song] lyrics"), romanized another way (Jouken / Joken), and
    the artist written with spaces (Yanagi Nagi / yanaginagi). An upload from the artist's own channel within 2 s of
    the track's length also counts when its title only shares a word with it (an official upload titled in the
    original script: "Heroの条件" for "Hero no Joken").

    YouTube Music song results (catalog: their credited artists and album known) count as the artist's own upload
    when an artist matches; one on another album than the track's ranks after one on the same album (idea from
    Downtify, github.com/henriquesebastiao/downtify: own code, it's AGPL)."""
    target = normalize(_core(t.get("title")))
    if not target:
        return []
    words = [w for w in _romaji(target).split() if len(w) >= 3]
    own_cuts = _cut_words(f"{t.get('title', '')} {' '.join(t.get('artists') or [])} {t.get('album', '')}")
    title_cuts = _cut_words(t.get("title"))  # (a "- Live" track: the live upload first)
    artists = _artist_tokens(t.get("artists"))
    latin = [a for a in artists if re.search(r"[a-z0-9]", a)]
    duration = t.get("duration")
    pool = []
    for rank, e in enumerate(entries):
        if not e or not e.get("id"):
            continue
        yt = normalize(e.get("title"))
        full = normalize(e.get("title"), brackets=True)
        cuts = _cut_words(f"{e.get('title') or ''} {e.get('album') or ''}")  # (a song on a "… (Live)" album)
        if cuts - own_cuts:
            continue
        lacks = bool(title_cuts - cuts)
        own_channel = _by_artist(e, artists)
        d = e.get("duration")
        off = abs(d - duration) if d and duration else None
        if off is not None and off > DURATION_SLACK:
            continue
        if not (_holds(yt, target) or _holds(full, target)):
            loose = own_channel and off is not None and off <= 2 and any(w in _romaji(full) for w in words)
            if not loose:
                continue
        squeezed = full.replace(" ", "")
        if latin and not (own_channel or any(a in full or a.replace(" ", "") in squeezed for a in latin)):
            continue
        topic = "topic" in normalize(e.get("channel") or e.get("uploader") or "").split()
        close = off is not None and off <= 3
        # the label's own song by the artist: the single of an album track is often a few seconds longer
        trusted = close and (own_channel or topic) or bool(e.get("catalog") and own_channel and off is not None
                                                            and off <= CATALOG_SLACK)
        if not duration:  # (Spotify didn't give the length: the artist's or label's own upload is the safe pick)
            trusted = bool(own_channel or topic)
        # the album tells the studio recording from a live or compilation take of the same length
        other_album = bool(e.get("album") and t.get("album") and not _same_album(e["album"], t["album"]))
        pool.append(((lacks, not trusted, other_album, off if off is not None else 99, rank), e))
    return [e for _, e in sorted(pool, key=lambda x: x[0])]


def merge(yt_raw, t, spotify_link):
    """The YouTube read with the Spotify track's details: the card shows 'Artists - Title' and the file's tags say
    title, artists, album, track number and date as Spotify does, with Spotify's cover. Where it comes from (the
    YouTube upload, its channel) stays in the source tags, with the Spotify link."""
    raw = dict(yt_raw)
    artists = list(t.get("artists") or [])
    joined = ", ".join(artists)
    raw["title"] = f"{joined} - {t['title']}" if joined else t["title"]
    raw["track"] = t["title"]
    raw["artists"] = artists
    raw["artist"] = joined
    raw["creators"] = artists
    if t.get("album"):
        raw["album"] = t["album"]
    if t.get("number"):
        raw["track_number"] = t["number"]
    if t.get("date"):
        raw["release_date"] = t["date"] if len(t["date"]) == 8 else None
        raw["release_year"] = int(t["date"][:4])
        raw["upload_date"] = t["date"] if len(t["date"]) == 8 else f"{t['date'][:4]}0101"
    if t.get("cover"):
        raw["thumbnail"] = t["cover"]
        raw["thumbnails"] = [{"url": t["cover"], "id": "spotify", "width": 640, "height": 640, "preference": 100}]
    raw["spotify_url"] = spotify_link
    raw["spotify_track"] = {k: t.get(k) for k in ("id", "title", "artists", "album", "date", "number", "duration")}
    return raw
