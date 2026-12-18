"""The app's own extractors for sites whose yt-dlp extractor is broken (yt-dlp is a separate file that Help > Update
yt-dlp replaces, so it can't be fixed there). Each takes the place of yt-dlp's under the same key: engine.new_ydl
puts them in every YoutubeDL it makes. Drop one when yt-dlp's works again.

- Rule34Video: since the site's 2026-10 redesign the files are in the KVS player's flashvars (video_url,
  video_alt_url2…, each with a "720p"-style _text); yt-dlp looks for download links in the old layout
  (yt-dlp issue 17792, open PRs 11182 / 13555 predate the redesign).
- PeekVids / PlayVids: the player's <source> is an HLS master playlist now; yt-dlp still looks for a data-id and the
  old /v-alt/ list (yt-dlp issues 12678, 16953).
"""
import re

from yt_dlp.extractor.common import InfoExtractor
from yt_dlp.utils import (ExtractorError, clean_html, get_element_by_class, get_elements_by_class, int_or_none,
                          merge_dicts, parse_duration, unescapeHTML, url_or_none)


class Rule34VideoIE(InfoExtractor):
    IE_NAME = "rule34video"
    _VALID_URL = r"https?://(?:www\.)?rule34video\.com/videos?/(?P<id>\d+)"

    def _real_extract(self, url):
        video_id = self._match_id(url)
        webpage = self._download_webpage(url, video_id, impersonate=True)
        formats = []
        for key, link in re.findall(r"\b(video_url|video_alt_url\d*)\s*:\s*'([^']+)'", webpage):
            link = url_or_none(link.replace("\\/", "/"))
            if not link or link.startswith("function/"):
                continue
            label = self._search_regex(rf"\b{key}_text\s*:\s*'([^']*)'", webpage, f"{key} label", default="")
            height = int_or_none(self._search_regex(r"(\d{3,4})p", label, "height", default=None)
                                 or self._search_regex(r"_(\d{3,4})p?\.mp4", link, "height", default=None))
            formats.append({"url": link, "format_id": f"{height}p" if height else key, "height": height,
                            "ext": "mp4", "http_headers": {"Referer": url}})
        if not formats:
            raise ExtractorError("No video files on the page (removed, or the site changed again).", expected=True)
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


# key in yt-dlp's list -> the class that takes its place
OVERRIDES = {"Rule34Video": Rule34VideoIE, "PeekVids": PeekVidsIE, "PlayVids": PlayVidsIE}


def install(ydl):
    """Put the app's extractors in place of yt-dlp's broken ones in this YoutubeDL (same keys, same places in its
    list, so the order sites are tried in stays yt-dlp's)."""
    ies = getattr(ydl, "_ies", None)
    if not isinstance(ies, dict):
        return ydl
    for key, cls in OVERRIDES.items():
        if key in ies:  # (an instance: get_info_extractor would make yt-dlp's own from its global list)
            ydl.add_info_extractor(cls())
    return ydl
