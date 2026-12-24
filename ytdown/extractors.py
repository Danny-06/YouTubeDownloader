"""The app's own extractors for sites whose yt-dlp extractor is broken (yt-dlp is a separate file that Help > Update
yt-dlp replaces, so it can't be fixed there). Each takes the place of yt-dlp's under the same key: engine.new_ydl
puts them in every YoutubeDL it makes. Drop one when yt-dlp's works again.

- Rule34Video: since the site's 2026-10 redesign the files are in the KVS player's flashvars (video_url,
  video_alt_url2…, each with a "720p"-style _text); yt-dlp looks for download links in the old layout
  (yt-dlp issue 17792, open PRs 11182 / 13555 predate the redesign).
- PeekVids / PlayVids: the player's <source> is an HLS master playlist now; yt-dlp still looks for a data-id and the
  old /v-alt/ list (yt-dlp issues 12678, 16953).

And for sites yt-dlp doesn't know at all (ADDED):

- hentai-moon.com: a KVS site like Rule34Video; yt-dlp's catch-all reader downloaded the advert's clip instead.
- threads.com (threads.net): a public post's videos, from the data in its page (2026-12-23).
- hentaila.com, hentaimama.io, watchhentai.net, aki-h.com: episode pages, and their series pages as lists (how each
  one's streams are found is said at its class; all worked out on 2026-12-23).
"""
import base64
import re
import urllib.parse

from yt_dlp.extractor.common import InfoExtractor
from yt_dlp.utils import (ExtractorError, clean_html, get_element_by_class, get_elements_by_class, int_or_none,
                          merge_dicts, parse_duration, unescapeHTML, url_or_none, urlencode_postdata)


def _kvs_formats(ie, webpage, url):
    """The files in a KVS player's flashvars (video_url, video_alt_url, video_alt_url2…, each with a "720p"-style
    _text beside it)."""
    formats = []
    for key, link in re.findall(r"\b(video_url|video_alt_url\d*)\s*:\s*'([^']+)'", webpage):
        link = url_or_none(link.replace("\\/", "/"))
        if not link or link.startswith("function/") or "/get_file/" not in link:  # (an embed's "more" link: a page)
            continue
        label = ie._search_regex(rf"\b{key}_text\s*:\s*'([^']*)'", webpage, f"{key} label", default="")
        height = int_or_none(ie._search_regex(r"(\d{3,4})p", label, "height", default=None)
                             or ie._search_regex(r"_(\d{3,4})p?\.mp4", link, "height", default=None))
        formats.append({"url": link, "format_id": f"{height}p" if height else key, "height": height,
                        "ext": "mp4", "http_headers": {"Referer": url}})
    if not formats:
        raise ExtractorError("No video files on the page (removed, or the site changed again).", expected=True)
    return formats


class HentaiMoonIE(InfoExtractor):
    """yt-dlp has no reader for it, and its catch-all one takes the advert's <video> for the video."""
    IE_NAME = "HentaiMoon"
    _VALID_URL = r"https?://(?:www\.)?hentai-moon\.com/(?:videos|embed)/(?P<id>\d+)"

    def _real_extract(self, url):
        video_id = self._match_id(url)
        webpage = self._download_webpage(url, video_id, impersonate=True)
        if "/embed/" in url:  # the embedded player has one file and a link to the video's page, which has them all
            page = self._search_regex(rf"(https?://(?:www\.)?hentai-moon\.com/videos/{video_id}/[^\"'/\s]+/)",
                                      webpage, "video page", default=None)
            if page:
                url, webpage = page, self._download_webpage(page, video_id, impersonate=True)
        title = (self._search_regex(r"\bvideo_title\s*:\s*'((?:[^'\\]|\\.)*)'", webpage, "title", default=None)
                 or self._html_search_meta(("og:title", "twitter:title"), webpage, default=None)
                 or self._html_extract_title(webpage) or "")
        return {
            "id": video_id,
            "title": unescapeHTML(re.sub(r"\\(.)", r"\1", title)).strip() or video_id,
            "formats": _kvs_formats(self, webpage, url),
            "thumbnail": url_or_none(self._search_regex(r"preview_url\s*:\s*'([^']+)'", webpage, "thumbnail",
                                                        default=None)),
            "duration": int_or_none(self._html_search_meta("video:duration", webpage, default=None)),
            "categories": [c.strip() for c in self._search_regex(
                r"\bvideo_categories\s*:\s*'([^']*)'", webpage, "categories", default="").split(",") if c.strip()]
            or None,
            "age_limit": 18,
        }


def _extinf_total(playlist):
    """The length a list of stream pieces adds up to (None when it lists none)."""
    return round(sum(float(x) for x in re.findall(r"#EXTINF:\s*([\d.]+)", playlist or "")), 3) or None


def _devalue(values):
    """SvelteKit's __data.json packs its data flat: every value is a place in one list. The data, unpacked."""
    done = {}

    def at(i):
        if not isinstance(i, int) or i < 0:  # (-1 undefined, -2 a hole, …)
            return None
        if i in done:
            return done[i]
        v = values[i]
        if isinstance(v, dict):
            out = done[i] = {}
            for k, j in v.items():
                out[k] = at(j)
        elif isinstance(v, list):
            if v and isinstance(v[0], str):  # a tagged type: ["Date", "2026-…"]
                out = done[i] = v[1] if len(v) > 1 and not isinstance(v[1], int) else at(v[1]) if len(v) > 1 else None
            else:
                out = done[i] = []
                out.extend(at(j) for j in v)
        else:
            out = done[i] = v
        return out
    return at(0)


class _HentaiLaBase(InfoExtractor):
    def _page_data(self, url, video_id):
        data = self._download_json(url.split("?")[0].split("#")[0].rstrip("/") + "/__data.json", video_id,
                                   "Downloading page data", impersonate=True)
        merged = {}
        for node in data.get("nodes") or []:
            if isinstance(node, dict) and node.get("type") == "data":
                part = _devalue(node.get("data") or [None])
                if isinstance(part, dict):
                    merged.update(part)
        return merged


class HentaiLaIE(_HentaiLaBase):
    """hentaila.com: the site's own player ("VIP") is one HLS list at cdn…/m3u8/<the id in its embed link>; MP4Upload
    is taken when that one is missing."""
    IE_NAME = "HentaiLa"
    _VALID_URL = r"https?://(?:www\.)?hentaila\.com/media/(?P<slug>[^/?#]+)/(?P<id>\d+)/?(?:[?#]|$)"

    def _real_extract(self, url):
        slug, number = self._match_valid_url(url).group("slug", "id")
        video_id = f"{slug}-{number}"
        data = self._page_data(url, video_id)
        media = data.get("media") or {}
        embeds = [m for group in (data.get("embeds") or {}).values() for m in group or []
                  if isinstance(m, dict) and url_or_none(m.get("url"))]
        formats, duration = [], None
        for m in embeds:
            own = re.search(r"(https?://[^/]+)/play/([0-9a-f]{32})", m["url"])
            if not own:
                continue
            playlist_url = f"{own.group(1)}/m3u8/{own.group(2)}"
            playlist = self._download_webpage(playlist_url, video_id, "Downloading the stream's list", fatal=False,
                                              impersonate=True)
            if not playlist or "#EXTM3U" not in playlist:
                continue
            if "#EXT-X-STREAM-INF" in playlist:
                formats.extend(self._extract_m3u8_formats(playlist_url, video_id, "mp4", m3u8_id="hls", fatal=False))
            else:  # (one quality: the list is the stream itself)
                duration = _extinf_total(playlist)
                formats.append({"url": playlist_url, "format_id": "hls", "protocol": "m3u8_native", "ext": "mp4",
                                "height": self._init_height(playlist, playlist_url, video_id)})
            break
        if not formats:
            for m in embeds:
                if "mp4upload.com/embed-" not in m["url"]:
                    continue
                page = self._download_webpage(m["url"], video_id, "Downloading the MP4Upload page", fatal=False,
                                              headers={"Referer": url}) or ""
                link = self._search_regex(r'''(?:<video[^>]+src=|src:\s*)["'](https?://[^"']+\.mp4[^"']*)''', page,
                                          "file", default=None)
                if link:
                    formats.append({"url": link, "format_id": "mp4upload", "ext": "mp4",
                                    "http_headers": {"Referer": "https://www.mp4upload.com/"}})
                    break
        if not formats:
            raise ExtractorError("No stream the app can read on the page (removed, or the site changed).",
                                 expected=True)
        series = (media.get("title") or "").strip() or slug.replace("-", " ").title()
        return {
            "id": video_id,
            "title": f"{series} - Episodio {number}",
            "series": series,
            "episode_number": int_or_none(number),
            "formats": formats,
            "duration": duration or (int_or_none(media.get("runtime"), invscale=60)),
            "thumbnail": f"https://cdn.hentaila.com/screenshots/{media['id']}/{number}.jpg" if media.get("id")
            else None,
            "age_limit": 18,
        }

    def _init_height(self, playlist, playlist_url, video_id):
        """The picture's height, from the stream's first piece (a single list doesn't state it)."""
        first = self._search_regex(r'#EXT-X-MAP:URI="([^"]+)"', playlist, "first piece", default=None)
        if not first:
            return None
        try:
            head = self._request_webpage(urllib.parse.urljoin(playlist_url, first), video_id, "Reading the picture size",
                                         fatal=False, impersonate=True)
            data = head.read(65536) if head else b""
        except Exception:
            return None
        best = None
        for m in re.finditer(b"tkhd", data):
            p = m.start() + 4
            end = p + 4 + (92 if data[p:p + 1] == b"\x01" else 80)
            if end <= len(data):
                height = int.from_bytes(data[end - 4:end], "big") >> 16
                best = max(best or 0, height) or None
        return best


class HentaiLaSeriesIE(_HentaiLaBase):
    IE_NAME = "HentaiLa:series"
    _VALID_URL = r"https?://(?:www\.)?hentaila\.com/media/(?P<id>[^/?#]+)/?(?:[?#]|$)"

    def _real_extract(self, url):
        slug = self._match_id(url)
        media = self._page_data(url, slug).get("media") or {}
        title = (media.get("title") or "").strip() or slug
        numbers = [e.get("number") for e in media.get("episodes") or [] if isinstance(e, dict) and e.get("number")]
        if not numbers:
            raise ExtractorError("No episodes on the page (removed, or the site changed).", expected=True)
        return self.playlist_result(
            [self.url_result(f"https://hentaila.com/media/{slug}/{n}", HentaiLaIE, f"{slug}-{n}",
                             f"{title} - Episodio {n}") for n in sorted(numbers)], slug, title)


class HentaiMamaIE(InfoExtractor):
    """hentaimama.io: the page's player tabs are asked from admin-ajax (get_player_contents); each answers with a
    frame of the site's own player, whose jwplayer setup lists the files."""
    IE_NAME = "HentaiMama"
    _VALID_URL = r"https?://(?:www\.)?hentaimama\.io/episodes/(?P<id>[^/?#]+)"

    def _real_extract(self, url):
        video_id = self._match_id(url)
        webpage = self._download_webpage(url, video_id, impersonate=True)
        post = self._search_regex((r"action:\s*'get_player_contents',\s*a:\s*'(\d+)'", r"\bpostid-(\d+)",
                                   r'data-post="(\d+)"'), webpage, "post id", default=None)
        if not post:
            raise ExtractorError("No player on the page (removed, or the site changed).", expected=True)
        tabs = list(dict.fromkeys(re.findall(r'href="#option-(\d+)"', webpage))) or ["5", "3", "1"]
        formats = []
        for rank, tab in enumerate(tabs):  # (the site's own order: its default player first)
            answer = self._download_webpage(
                "https://hentaimama.io/wp-admin/admin-ajax.php", video_id, f"Asking for player {tab}", fatal=False,
                data=urlencode_postdata({"action": "get_player_contents", "a": post, "i": tab}),
                headers={"Referer": url, "X-Requested-With": "XMLHttpRequest"}, impersonate=True)
            frames = self._parse_json(answer or "[]", video_id, fatal=False) or []
            for frame in frames if isinstance(frames, list) else []:
                for src in re.findall(r'<iframe[^>]+src="([^"]+)"', frame or ""):
                    src = unescapeHTML(src)
                    if not re.match(r"https?://(?:www\.)?hentaimama\.io/", src):
                        continue  # (another site's player)
                    player = self._download_webpage(src, video_id, f"Downloading player {tab}", fatal=False,
                                                    headers={"Referer": url}, impersonate=True) or ""
                    sources = self._parse_json(self._search_regex(
                        r"(?s)setup\(\{\s*sources:\s*(\[.*?\])", player, "sources", default="[]"), video_id,
                        fatal=False) or []
                    for s in sources:
                        link = url_or_none(s.get("file")) if isinstance(s, dict) else None
                        if not link:
                            continue
                        if s.get("type") == "hls" or ".m3u8" in link:
                            formats.extend(self._extract_m3u8_formats(link, video_id, "mp4", m3u8_id=f"hls{tab}",
                                                                      fatal=False, quality=-rank))
                            continue
                        height = int_or_none(self._search_regex(r"(\d{3,4})p", s.get("label") or "", "height",
                                                                default=None))
                        formats.append({"url": link, "format_id": f"{height}p" if height else f"mp4-{tab}",
                                        "height": height, "ext": "mp4", "quality": -rank})
            if formats:
                break  # (the other tabs hold the same video again)
        if not formats:
            raise ExtractorError("No video files on the page (removed, or the site changed).", expected=True)
        title = (self._search_regex(r'itemprop="name" content="([^"]*)"', webpage, "title", default=None)
                 or re.split(r"\s+[\u2013\u2014|-]\s+Watch Online", self._html_extract_title(webpage) or "")[0])
        return {
            "id": video_id,
            "title": unescapeHTML(title or "").strip() or video_id,
            "formats": formats,
            "thumbnail": url_or_none((self._og_search_thumbnail(webpage, default=None) or "").strip()),
            "upload_date": (self._html_search_meta("article:published_time", webpage, default="") or "")[:10]
            .replace("-", "") or None,
            "age_limit": 18,
        }


class HentaiMamaSeriesIE(InfoExtractor):
    IE_NAME = "HentaiMama:series"
    _VALID_URL = r"https?://(?:www\.)?hentaimama\.io/tvshows/(?P<id>[^/?#]+)"

    def _real_extract(self, url):
        slug = self._match_id(url)
        webpage = self._download_webpage(url, slug, impersonate=True)
        links = list(dict.fromkeys(re.findall(r'href="(https://hentaimama\.io/episodes/[^"/]+/)"', webpage)))
        if not links:
            raise ExtractorError("No episodes on the page (removed, or the site changed).", expected=True)
        title = self._og_search_title(webpage, default=None) or self._html_extract_title(webpage) or slug
        title = re.sub(r"^Watch\s+", "", re.split(r"\s+Hentai Online Free|\s+[\u2013\u2014|-]\s+Hentaimama",
                                                  unescapeHTML(title))[0]).strip()

        def number(link):
            return int_or_none(self._search_regex(r"-episode-(\d+)", link, "number", default=None)) or 0
        return self.playlist_result(
            [self.url_result(link, HentaiMamaIE, video_title=link.rstrip("/").rsplit("/", 1)[-1]
                             .replace("-", " ").title()) for link in sorted(links, key=number)], slug, title)


def _watchhentai_link(text):
    """The player page's whDecodeMediaUrl: URL-safe base64, each byte XOR (13 + its place % 17), reversed, base64."""
    try:
        raw = base64.b64decode(text.replace("-", "+").replace("_", "/") + "=" * (-len(text) % 4))
        back = bytes(b ^ ((13 + i % 17) & 255) for i, b in enumerate(raw))[::-1]
        return url_or_none(base64.b64decode(back + b"=" * (-len(back) % 4)).decode("utf-8"))
    except Exception:
        return None


class WatchHentaiIE(InfoExtractor):
    """watchhentai.net: the player page /player/<post>/<nume>/mp4/ lists the files (scrambled); they answer only
    with the site as Referer. The length the site states is the same for every video, so it isn't taken."""
    IE_NAME = "WatchHentai"
    _VALID_URL = r"https?://(?:www\.)?watchhentai\.net/videos/(?P<id>[^/?#]+)"

    def _real_extract(self, url):
        video_id = self._match_id(url)
        webpage = self._download_webpage(url, video_id, impersonate=True)
        player = url_or_none(self._search_regex(r'data-primary-player-url="([^"]+)"', webpage, "player", default=None))
        if not player:
            option = self._search_regex(r"(<li[^>]+dooplay_player_option[^>]*>)", webpage, "player", default="")
            post = self._search_regex(r"data-post=['\"](\d+)", option, "post", default=None)
            nume = self._search_regex(r"data-nume=['\"](\d+)", option, "number", default="1")
            player = f"https://watchhentai.net/player/{post}/{nume}/mp4/" if post else None
        if not player:
            raise ExtractorError("No player on the page (removed, or the site changed).", expected=True)
        page = self._download_webpage(player, video_id, "Downloading the player", headers={"Referer": url},
                                      impersonate=True)
        sources = self._parse_json(self._search_regex(r"(?s)\bwh(?:Jw|Vjs)Sources\s*=\s*(\[.*?\])\s*;", page,
                                                      "sources", default="[]"), video_id, fatal=False) or []
        formats = []
        for s in sources:
            text = s.get("file") if isinstance(s, dict) else None
            link = _watchhentai_link(text or "") or (url_or_none(text) if (text or "").startswith("http") else None)
            if not link:
                continue
            height = int_or_none(self._search_regex(r"(\d{3,4})p", s.get("label") or "", "height", default=None)
                                 or self._search_regex(r"_(\d{3,4})p\.mp4", link, "height", default=None))
            formats.append({"url": link, "format_id": f"{height}p" if height else "mp4", "height": height,
                            "ext": "mp4", "http_headers": {"Referer": "https://watchhentai.net/"}})
        if not formats:
            raise ExtractorError("No video files on the page (removed, or the site changed).", expected=True)
        title = re.split(r"\s+-\s+Watch Hentai\b", unescapeHTML(self._html_extract_title(webpage) or ""))[0]
        return {
            "id": video_id,
            "title": title.strip() or video_id,
            "formats": formats,
            "thumbnail": url_or_none((self._og_search_thumbnail(webpage, default=None) or "").strip()),
            "age_limit": 18,
        }


class WatchHentaiSeriesIE(InfoExtractor):
    IE_NAME = "WatchHentai:series"
    _VALID_URL = r"https?://(?:www\.)?watchhentai\.net/series/(?P<id>[^/?#]+)"

    def _real_extract(self, url):
        slug = self._match_id(url)
        webpage = self._download_webpage(url, slug, impersonate=True)
        seasons = self._search_regex(r"(?s)<div id=['\"]seasons['\"](.+)", webpage, "episodes", default=webpage)
        links = list(dict.fromkeys(re.findall(r"href=['\"](https://watchhentai\.net/videos/[^'\"/]+/)['\"]", seasons)))
        if not links:
            raise ExtractorError("No episodes on the page (removed, or the site changed).", expected=True)
        title = clean_html(self._search_regex(r"(?s)<h1[^>]*>(.+?)</h1>", webpage, "title", default=None)) or slug
        return self.playlist_result(
            [self.url_result(link, WatchHentaiIE, video_title=link.rstrip("/").rsplit("/", 1)[-1]
                             .replace("-id-01", "").replace("-", " ").title()) for link in links], slug, title)


class AkiHIE(InfoExtractor):
    """aki-h.com: the watch page's id opens v.aki-h.com/f/<id>, which lists the players; the site's own ones
    (streaming.aki.today -> aki-h.stream/v/<n>) have their HLS list at aki-h.stream/file/<n>/ ("file2" for the
    backup, /v2/). The lists answer only when asked with "Accept: */*"; a dead backup answers with a 5-second
    "error" clip, so each list is looked at first."""
    IE_NAME = "AkiH"
    _VALID_URL = r"https?://(?:www\.)?aki-h\.com/(?:videos|watch)/(?P<id>[^/?#]+)"
    _ANY = {"Accept": "*/*"}

    def _real_extract(self, url):
        video_id = self._match_id(url)
        webpage = self._download_webpage(url, video_id, impersonate=True)
        stage = self._download_webpage(f"https://v.aki-h.com/f/{video_id}", video_id, "Downloading the player list",
                                       headers={"Referer": "https://aki-h.com/"}, impersonate=True)
        boot = self._parse_json(self._search_regex(r'(?s)<script[^>]+id="boot"[^>]*>(.*?)</script>', stage,
                                                   "players", default="{}"), video_id, fatal=False) or {}
        formats, duration = [], None
        for server in boot.get("servers") or []:
            link = url_or_none(server.get("url")) if isinstance(server, dict) else None
            if not link or not re.match(r"https?://[^/]*aki\.today/", link):
                continue  # (another site's player)
            frame = self._download_webpage(link, video_id, f"Downloading player {server.get('name') or ''}".strip(),
                                           fatal=False, headers={"Referer": "https://v.aki-h.com/"},
                                           impersonate=True) or ""
            inner = re.search(r'<iframe[^>]+src="(https?://[^/"]*aki-h\.stream)/v(2?)/([^/?#"]+)', frame)
            if not inner:
                continue
            master = f"{inner.group(1)}/file{inner.group(2)}/{inner.group(3)}/"
            headers = dict(self._ANY, Referer=f"{inner.group(1)}/")
            found = self._extract_m3u8_formats(master, video_id, "mp4", m3u8_id="hls", fatal=False, headers=headers)
            if not found:
                continue
            smallest = min(found, key=lambda f: f.get("height") or f.get("tbr") or 0)
            pieces = self._download_webpage(smallest["url"], video_id, "Checking the stream", fatal=False,
                                            headers=headers) or ""
            if "/error/" in pieces or "#EXTINF" not in pieces:
                continue  # (a dead mirror)
            duration = _extinf_total(pieces)
            for f in found:
                f["http_headers"] = headers
            formats = found
            break
        if not formats:
            raise ExtractorError("No stream the app can read on the page (removed, or the site changed).",
                                 expected=True)
        title = re.sub(r"\s+-\s+Aki-H\b.*$", "", unescapeHTML(self._html_extract_title(webpage) or "")).strip()
        number = None
        listed = self._search_regex(r'(?s)class="ak-eplist__items"(.*?)</div>', webpage, "episodes", default="")
        ids = list(dict.fromkeys(re.findall(r'/(?:videos|watch)/([^/"]+)/"', listed)))
        if video_id in ids and len(ids) > 1:  # (every episode's page has the title's name: its place tells them apart)
            number = ids.index(video_id) + 1
        return {
            "id": video_id,
            "title": (f"{title} - EP {number}" if number else title) or video_id,
            "episode_number": number,
            "formats": formats,
            "duration": duration,
            "thumbnail": f"https://t.aki-h.com/thumbnail/{video_id}.webp",
            "age_limit": 18,
        }


class AkiHSeriesIE(InfoExtractor):
    IE_NAME = "AkiH:series"
    _VALID_URL = (r"https?://(?:www\.)?aki-h\.com/(?:episode/)?(?!(?:videos|watch|video2?|genre|az-list|filter|popular|"
                  r"random|terms|assets|episode|search|page|tag|studio|year)(?:/|$))(?P<id>[a-z0-9][a-z0-9-]+)/?"
                  r"(?:[?#]|$)")

    def _real_extract(self, url):
        slug = self._match_id(url)
        webpage = self._download_webpage(url, slug, impersonate=True)
        title = re.sub(r"\s+-\s+Aki-H\b.*$", "", clean_html(self._search_regex(
            r"(?s)<h1[^>]*>(.+?)</h1>", webpage, "title", default=None)) or slug)
        entries, seen = [], set()
        for card in re.findall(r'(?s)<div class="ak-ep">(.*?)</h3>', webpage):
            video_id = self._search_regex(r'href="https://aki-h\.com/(?:videos|watch)/([^/"]+)/"', card, "id",
                                          default=None)
            if not video_id or video_id in seen:
                continue
            seen.add(video_id)
            name = clean_html(self._search_regex(r'(?s)ak-ep__title"><a[^>]*>(.*?)</a>', card, "name", default=None))
            entries.append(self.url_result(f"https://aki-h.com/videos/{video_id}/", AkiHIE, video_id,
                                           name or f"{title} - EP {len(entries) + 1}"))
        if not entries:
            raise ExtractorError("No episodes on the page (removed, or the site changed).", expected=True)
        return self.playlist_result(entries, slug, title)


class Rule34VideoIE(InfoExtractor):
    IE_NAME = "rule34video"
    _VALID_URL = r"https?://(?:www\.)?rule34video\.com/videos?/(?P<id>\d+)"

    def _real_extract(self, url):
        video_id = self._match_id(url)
        webpage = self._download_webpage(url, video_id, impersonate=True)
        formats = _kvs_formats(self, webpage, url)
        json_ld = self._search_json_ld(webpage, video_id, default={})
        creators, categories, uploader = None, None, None
        for col in get_elements_by_class("col", webpage):
            label = (clean_html(get_element_by_class("label", col)) or "").rstrip(":").lower()
            if label == "artist":
                creators = [clean_html(x) for x in get_elements_by_class("item", col)] or None
            elif label == "categories":
                categories = [clean_html(x) for x in get_elements_by_class("item", col)] or None
            elif label == "uploaded by":
                uploader = clean_html(get_element_by_class("btn_link", col) or get_element_by_class("name", col))
        title = (json_ld.get("title") or self._html_search_meta(("og:title", "twitter:title"), webpage, default=None)
                 or self._html_extract_title(webpage))
        return merge_dicts({
            "id": video_id,
            "title": unescapeHTML(title or "").strip() or video_id,
            "formats": formats,
            "thumbnail": url_or_none(self._search_regex(r"preview_url\s*:\s*'([^']+)'", webpage, "thumbnail",
                                                        default=None)),
            "duration": json_ld.get("duration") or parse_duration(self._search_regex(
                r"\bduration\s*:\s*'([\d.]+)'", webpage, "duration", default=None)),
            "creators": creators, "categories": categories, "uploader": uploader,
            "age_limit": 18,
        }, json_ld)


class _PeekVidsBase(InfoExtractor):
    def _real_extract(self, url):
        video_id = self._match_id(url)
        webpage = self._download_webpage(url, video_id, impersonate=True, expected_status=429)
        if ">Rate Limit Exceeded" in webpage:
            raise ExtractorError("The site is limiting requests for now: wait a while, then Retry.", expected=True)
        master = self._search_regex(r"<source[^>]+\bsrc\s*=\s*[\"']([^\"']+\.m3u8[^\"']*)", webpage, "HLS playlist",
                                    default=None)
        if not master:
            raise ExtractorError("No video on the page (removed, or the site changed again).", expected=True)
        formats = self._extract_m3u8_formats(unescapeHTML(master), video_id, "mp4", m3u8_id="hls",
                                             headers={"Referer": url})
        info = self._search_json_ld(webpage, video_id, expected_type="VideoObject", default={})
        info.pop("url", None)
        name = info.get("title") or self._html_search_regex(r"(?s)<h1\b[^>]*>(.+?)</h1>", webpage, "title",
                                                             default=video_id)
        title, _, uploader = name.rpartition(", ")  # "the title, uploader"
        return merge_dicts({
            "id": video_id,
            "title": (title or name).strip(),
            "uploader": uploader.strip() or None,
            "formats": formats,
            "http_headers": {"Referer": url},
            "thumbnail": self._og_search_thumbnail(webpage, default=None),
            "age_limit": 18,
        }, info)


class PeekVidsIE(_PeekVidsBase):
    IE_NAME = "PeekVids"
    _VALID_URL = r"""(?x)https?://(?:www\.)?peekvids\.com/(?:(?:[^/?#]+/){2}|embed/?\?(?:[^#]*&)?v=)(?P<id>[^/?&#]+)"""


class PlayVidsIE(_PeekVidsBase):
    IE_NAME = "PlayVids"
    _VALID_URL = r"https?://(?:www\.)?playvids\.com/(?:embed/|\w\w?/)?(?P<id>[^/?#]+)"


# SpankBang's bot check (Cloudflare) lets only some browsers' fingerprints through, and not every time: of the ones
# yt-dlp can show, these passed 6 of 6 tries on 2026-12-23 while yt-dlp's own pick passed 5 of 6 and most never.
SPANKBANG_FACES = (True, "safari", "chrome:146", "safari:18.0", "chrome")


def _spankbang():
    """yt-dlp's SpankBang reader, asking again as another browser when the site refuses the page (HTTP 403)."""
    try:
        from yt_dlp.extractor.spankbang import SpankBangIE
    except Exception:
        return None

    class Patient(SpankBangIE):
        def _download_webpage(self, url_or_request, video_id, *args, **kwargs):
            if kwargs.get("impersonate") is not True:
                return super()._download_webpage(url_or_request, video_id, *args, **kwargs)
            refused = None
            for face in SPANKBANG_FACES:
                try:
                    return super()._download_webpage(url_or_request, video_id, *args, **dict(kwargs, impersonate=face))
                except ExtractorError as ex:
                    if "HTTP Error 403" not in str(ex):
                        raise
                    refused = ex
            raise refused

    Patient.__name__ = "SpankBangIE"  # (yt-dlp names the extractor after its class)
    return Patient


# key in yt-dlp's list -> the class that takes its place
OVERRIDES = {"Rule34Video": Rule34VideoIE, "PeekVids": PeekVidsIE, "PlayVids": PlayVidsIE}
if _spankbang():
    OVERRIDES["SpankBang"] = _spankbang()
# sites yt-dlp has no extractor for (its catch-all "Generic" would take their links otherwise)
def _threads_posts(node):
    """Every post (a dict with a code and a video_versions entry) in a Threads page's data, in the page's order."""
    if isinstance(node, dict):
        if isinstance(node.get("code"), str) and "video_versions" in node:
            yield node
        for value in node.values():
            yield from _threads_posts(value)
    elif isinstance(node, list):
        for value in node:
            yield from _threads_posts(value)


def _threads_videos(post, depth=0):
    """The videos of a Threads post: its own or its carousel's, else those of the post it quotes or reposts."""
    items = post.get("carousel_media") or [post]
    videos = [m for m in items if isinstance(m, dict) and m.get("video_versions")]
    if videos or depth > 2:
        return videos
    share = (post.get("text_post_app_info") or {}).get("share_info") or {}
    # (quoted_attachment_post: a quote shown as an attachment under the text, the usual way to quote a video)
    for key in ("quoted_post", "quoted_attachment_post", "reposted_post"):
        if isinstance(share.get(key), dict):
            videos = _threads_videos(share[key], depth + 1)
            if videos:
                return videos
    return []


class ThreadsIE(InfoExtractor):
    """threads.com (and its old threads.net): a public post's page carries its data as JSON, the replies and
    suggested posts beside it, so the post is picked by the code in the link. Its files are plain MP4s. A post with
    several videos is a list of "<post>?video=<n>" links (the app's picker), each read as one video. The Threads
    app's Share gives a /share/<other code> link that leads on to the post."""
    IE_NAME = "Threads"
    _VALID_URL = r"https?://(?:www\.)?threads\.(?:com|net)/(?:@[^/?#]+/post|t|share)/(?P<id>[\w-]+)"

    def _real_extract(self, url):
        code = self._match_id(url)
        parts = urllib.parse.urlparse(url)
        which = int_or_none((urllib.parse.parse_qs(parts.query).get("video") or [None])[0])
        page = f"https://www.threads.com{parts.path.rstrip('/')}"
        browser = {"Sec-Fetch-Mode": "navigate", "Sec-Fetch-Site": "none"}
        if parts.path.startswith("/share/"):
            landed = urllib.parse.urlparse(self._request_webpage(
                page, code, "Following the share link", impersonate=True, headers=browser).url)
            if not re.match(r"/(?:@[^/?#]+/post|t)/[\w-]+", landed.path):
                raise ExtractorError("The share link doesn't lead to a post (removed, or private).", expected=True)
            return self.url_result(f"https://www.threads.com{landed.path.rstrip('/')}", ThreadsIE)
        session = bool(self._get_cookies(page).get("sessionid"))  # (Threads takes a refused one out of the jar)
        webpage = self._download_webpage(page, code, impersonate=True, headers=browser)
        post = None
        for blob in re.findall(r'(?s)<script type="application/json"[^>]*>(.*?)</script>', webpage):
            if f'"code":"{code}"' not in blob:
                continue
            for found in _threads_posts(self._parse_json(blob, code, fatal=False) or {}):
                if found.get("code") == code and (post is None or not _threads_videos(post)):
                    post = found
            if post and _threads_videos(post):
                break
        if post is None:
            # (a signed-in page names the account in these; a signed-out one has "0" in all of them)
            signed_in = bool(re.search(r'"(?:NON_FACEBOOK_USER_ID|actorID)":"?[1-9]', webpage))
            if session and not signed_in:
                # (an expired or refused session: Threads then shows nothing, public posts neither. These words
                # make the engine read again without the sign-in: engine._signin_refused)
                raise ExtractorError("Unauthorized: Threads didn't accept the sign-in.", expected=True)
            raise ExtractorError(
                "Threads doesn't show this post to this account (private or removed), or the site changed."
                if signed_in else "Threads doesn't show this post without signing in (private or removed), or the "
                "site changed.", expected=True)
        videos = _threads_videos(post)
        if not videos:
            raise ExtractorError("This post has no video.", expected=True)

        user = post.get("user") or {}
        name = user.get("username")
        text = ((post.get("caption") or {}).get("text") or "").strip()
        title = " ".join(text.split("\n")[0].split())
        if len(title) > 80:
            title = title[:77].rstrip() + "…"
        title = title or (f"Post by @{name}" if name else f"Threads post {code}")
        if which is None and len(videos) > 1:
            return self.playlist_result(
                [self.url_result(f"{page}?video={n}", ThreadsIE, f"{code}_{n}", f"{title} ({n})")
                 for n in range(1, len(videos) + 1)], code, title)
        if which is not None and not 1 <= which <= len(videos):
            raise ExtractorError(f"The post has no video {which} anymore.", expected=True)
        media = videos[(which or 1) - 1]

        formats, seen = [], set()
        for version in media.get("video_versions") or []:
            link = url_or_none(version.get("url")) if isinstance(version, dict) else None
            if not link or link in seen:
                continue
            seen.add(link)
            formats.append({
                # (the plain file: H.264 with AAC sound, 720p at most)
                "url": link, "ext": "mp4", "format_id": f"mp4-{len(formats) + 1}", "vcodec": "avc1",
                "acodec": "mp4a.40.5",
                "width": int_or_none(version.get("width")) or int_or_none(media.get("original_width")),
                "height": int_or_none(version.get("height")) or int_or_none(media.get("original_height")),
            })
        # (signed in, the post also has a DASH list with more qualities, up to the original's: VP9 with the sound
        # apart, as Instagram's)
        manifest = media.get("video_dash_manifest")
        if isinstance(manifest, str) and manifest.lstrip().startswith("<"):
            try:
                formats.extend(self._parse_mpd_formats(self._parse_xml(manifest, code), mpd_id="dash"))
            except Exception as ex:  # (a list that can't be read: the plain file is still there)
                self.report_warning(f"The list of qualities couldn't be read: {ex}")
        if not formats:
            raise ExtractorError("No video files in the post (the site changed).", expected=True)
        pictures = [c for c in (media.get("image_versions2") or {}).get("candidates") or [] if isinstance(c, dict)]
        several = len(videos) > 1
        return {
            "id": f"{code}_{which or 1}" if several else code,
            "title": f"{title} ({which or 1})" if several else title,
            "description": text or None,
            "formats": formats,
            "thumbnail": url_or_none(pictures[0].get("url")) if pictures else None,
            "duration": media.get("video_duration") or parse_duration(self._search_regex(
                r'mediaPresentationDuration="([^"]+)"', manifest if isinstance(manifest, str) else "", "length",
                default=None)),
            "uploader": user.get("full_name") or name,
            "uploader_id": name,
            "timestamp": int_or_none(post.get("taken_at")),
            "like_count": int_or_none(post.get("like_count")),
            "webpage_url": f"{page}?video={which}" if which else page,
        }


class TodoAnimeIE(InfoExtractor):
    """Read the episode's MP4Upload mirror without running page scripts."""
    _VALID_URL = r'https?://(?:www\.)?todo-anime\.net/ver/(?P<id>\d+)/[\w-]+/episodio-[\w.-]+/?(?:[?#].*)?$'

    def _real_extract(self, url):
        episode = self._match_id(url)
        page = self._download_webpage(url, episode)
        for value in re.findall(r"""\bdata-player=["']([A-Za-z0-9+/=]+)["']""", page):
            try:
                player = base64.b64decode(value, validate=True).decode('ascii')
            except ValueError:
                continue
            if re.fullmatch(r'https://(?:www\.)?mp4upload\.com/embed-[a-zA-Z0-9]+\.html', player):
                break
        else:
            raise ExtractorError('No MP4Upload mirror listed for this episode', expected=True)
        embed = self._download_webpage(player, episode, headers={'Referer': url})
        media = self._search_regex(
            r"""<video\b[^>]*?\ssrc=["'](https://[\w.-]+\.mp4upload\.com(?::\d+)?/[^"']+)""",
            embed, 'MP4Upload video', default=None)
        if not media:
            raise ExtractorError('The MP4Upload mirror is unavailable', expected=True)
        poster = self._search_regex(
            r"""<video\b[^>]*?\sposter=["'](https://[\w.-]+\.mp4upload\.com/[^"']+)""",
            embed, 'episode poster', default=None)
        title = self._html_extract_title(page, default=None) or f'Todo Anime {episode}'
        return {'id': episode, 'title': ' '.join(title.split('|')[0].split()),
                'thumbnail': unescapeHTML(poster) if poster else None,
                # Cut Preview selects from formats, even for a single progressive file.
                'formats': [{'url': unescapeHTML(media), 'ext': 'mp4',
                             'http_headers': {'Referer': player}}]}


class TodoAnimeSeriesIE(InfoExtractor):
    """List episodes without opening each player or following recommendations."""
    _VALID_URL = r'https?://(?:www\.)?todo-anime\.net/anime/(?P<id>\d+)/(?P<slug>[\w-]+)/?(?:[?#].*)?$'

    def _real_extract(self, url):
        series, slug = self._match_valid_url(url).group('id', 'slug')
        page = self._download_webpage(url, series)
        title = self._html_extract_title(page, default=None) or slug.replace('-', ' ')
        title = re.sub(r'\s*[-|]\s*Todo-Anime\s*$', '', title, flags=re.I).strip()
        episodes = {}
        for href in re.findall(r"""(?i)<a\b[^>]*?\shref\s*=\s*["']([^"']+)""", page):
            link = urllib.parse.urljoin(url, unescapeHTML(href))
            if not TodoAnimeIE.suitable(link):
                continue
            path = urllib.parse.urlsplit(link).path.rstrip('/')
            _, _, episode, show, label = path.split('/')
            if show != slug or episode in episodes:
                continue
            episodes[episode] = self.url_result(
                'https://www.todo-anime.net' + path, TodoAnimeIE, episode,
                f"{title} episodio {label[len('episodio-'):]}")
        if not episodes:
            raise ExtractorError('No episodes found for this Todo Anime series', expected=True)
        return self.playlist_result(list(episodes.values()), series, title)


class AhetxyIE(InfoExtractor):
    """Use the temporary file link issued after the site's browser verification."""
    _VALID_URL = r'https://ahetxy\.org/(?:(?:a3b|j58f)/(?P<id>[a-z0-9]{12})/?(?:[?#]\S*)?|api/videos/stream/(?P<token>[A-Za-z0-9._~%=-]+)(?:\?\S*)?)$'
    _links = {}  # Keep temporary authorizations out of saved page URLs.

    @classmethod
    def authorize(cls, page, link):
        match = cls._match_valid_url(link)
        if not match or not match.group("token"):
            return False
        cls._links[page] = link
        return True

    def _real_extract(self, url):
        code = self._match_valid_url(url).group("id")
        link = self._links.get(url) if code else url
        if not link:
            raise ExtractorError("Add the Ahetxy page again and paste a fresh browser download link.", expected=True)
        details = self._download_json(
            f"https://ahetxy.org/api/videos/{code}/details", code,
            headers={"Referer": url}, fatal=False) or {} if code else {}
        if not code:
            import hashlib
            code = hashlib.sha256(url.encode()).hexdigest()[:12]
        return {"id": code, "title": details.get("title") or f"Ahetxy {code}",
                "thumbnail": url_or_none(details.get("poster_url")), "url": link, "ext": "mp4",
                "http_headers": {"Referer": url if details else "https://ahetxy.org/"}}


ADDED = (TodoAnimeIE, TodoAnimeSeriesIE, AhetxyIE, HentaiMoonIE, HentaiLaIE, HentaiLaSeriesIE, HentaiMamaIE, HentaiMamaSeriesIE, WatchHentaiIE,
         WatchHentaiSeriesIE, AkiHIE, AkiHSeriesIE, ThreadsIE)


def kind_of(url):
    """'playlist' or 'video' for a link one of the added sites' readers takes (a series page, an episode), else
    None. Known before reading, a series link opens the picker at once instead of reading every episode first."""
    for cls in ADDED:
        try:
            if cls.suitable(url):
                return "playlist" if cls.__name__.endswith("SeriesIE") else "video"
        except Exception:
            continue
    return None


def install(ydl):
    """Put the app's extractors in place of yt-dlp's broken ones in this YoutubeDL (same keys, same places in its
    list, so the order sites are tried in stays yt-dlp's), and the app's added ones before yt-dlp's catch-all."""
    ies = getattr(ydl, "_ies", None)
    if not isinstance(ies, dict):
        return ydl
    for key, cls in OVERRIDES.items():
        if key in ies:  # (an instance: get_info_extractor would make yt-dlp's own from its global list)
            ydl.add_info_extractor(cls())
    last = {key: ies.pop(key) for key in ("Generic",) if key in ies}  # (the catch-all is asked last)
    for cls in ADDED:
        if cls.ie_key() not in ies:  # (once yt-dlp has its own, that one is used)
            ydl.add_info_extractor(cls())
    ies.update(last)
    return ydl
