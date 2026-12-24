"""Unit tests of the engine's small parts, with odd inputs: links, names, times, keys, chapters, subtitles, errors.
No network, no window.

    .venv\\Scripts\\python.exe tests\\test_units.py WORKDIR
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common as C  # noqa: E402

from ytdown import engine as E  # noqa: E402
from ytdown import names as N  # noqa: E402

need = C.need


def eq(got, want, what):
    need(got == want, f"{what}: got {got!r}, want {want!r}")


# ---- links ------------------------------------------------------------------------------------------------------
LINKS = [  # (link, classify_link, site_of)
    ("https://www.youtube.com/watch?v=dQw4w9WgXcQ", "video", "youtube"),
    ("https://youtube.com/watch?v=dQw4w9WgXcQ&t=42s", "video", "youtube"),
    ("https://m.youtube.com/watch?v=dQw4w9WgXcQ", "video", "youtube"),
    ("https://music.youtube.com/watch?v=dQw4w9WgXcQ&list=RDAMVM", "video_in_playlist", "youtube"),
    ("https://youtu.be/dQw4w9WgXcQ", "video", "youtube"),
    ("https://youtu.be/dQw4w9WgXcQ?t=10", "video", "youtube"),
    ("https://youtu.be/dQw4w9WgXcQ?list=PL123", "video_in_playlist", "youtube"),
    ("https://www.youtube.com/shorts/abcdefghijk", "video", "youtube"),
    ("https://www.youtube.com/live/abcdefghijk?si=x", "video", "youtube"),
    ("https://www.youtube.com/watch?v=abc&list=PLx&index=3", "video_in_playlist", "youtube"),
    ("https://www.youtube.com/playlist?list=PLx", "playlist", "youtube"),
    ("https://www.youtube.com/@SomeChannel", "playlist", "youtube"),
    ("https://www.youtube.com/@SomeChannel/videos", "playlist", "youtube"),
    ("https://www.youtube.com/channel/UCxyz", "playlist", "youtube"),
    ("  https://www.youtube.com/watch?v=dQw4w9WgXcQ  ", "video", "youtube"),
    ("HTTPS://WWW.YOUTUBE.COM/watch?v=dQw4w9WgXcQ", "video", "youtube"),
    ("https://x.com/user/status/1234567890", "video", "x"),
    ("https://twitter.com/user/status/1234567890?s=20", "video", "x"),
    ("https://vxtwitter.com/user/status/1234567890", "video", "x"),
    ("https://x.com/user", "other", "x"),
    ("https://www.instagram.com/reel/AbC_d-1/", "video", "instagram"),
    ("https://instagram.com/p/AbC_d-1/?igsh=xyz", "video", "instagram"),
    ("https://www.instagram.com/someone/", "other", "instagram"),
    ("https://example.com/video.mp4", "other", ""),
    ("https://notyoutube.com/watch?v=abc", "other", ""),
    ("https://youtube.com.evil.example/watch?v=abc", "other", ""),
    ("", "other", ""),
    ("not a link at all", "other", ""),
    ("http://[::1", "other", ""),  # urlparse raises ValueError
    ("https://www.youtube.com:99999/watch?v=x", "video", "youtube"),
    # the other listed sites (sites.py): video links, their lists, mirror domains yt-dlp knows
    ("https://soundcloud.com/ethmusic/lostin-powers-she-so-heavy", "video", "soundcloud"),
    ("https://soundcloud.com/ethmusic", "playlist", "soundcloud"),
    ("https://soundcloud.com/ethmusic/sets/abc", "playlist", "soundcloud"),
    ("https://www.tiktok.com/@someone/video/6984138651336838402", "video", "tiktok"),
    ("https://www.tiktok.com/@someone", "playlist", "tiktok"),
    ("https://www.twitch.tv/riotgames/videos", "playlist", "twitch"),
    ("https://clips.twitch.tv/FaintLightGullWholeWheat", "video", "twitch"),
    ("https://www.threads.com/@someone/post/DhQ3MK2geds?xmt=1", "video", "threads"),
    ("https://threads.net/t/DhQ3MK2geds", "video", "threads"),
    ("https://www.threads.com/@someone", "other", "threads"),
    ("https://www.dailymotion.com/video/xc6ho96", "video", "dailymotion"),
    ("https://www.nicovideo.jp/watch/sm8628149", "video", "niconico"),
    ("https://www.pornhub.com/view_video.php?viewkey=6ab1560860b31", "video", "pornhub"),
    ("https://xhamster19.com/videos/abc-123", "video", "xhamster"),
    ("https://rule34video.com/video/4786781/a-cozy-christmas/", "video", "rule34video"),
    ("https://peekvids.com/v/some-title/xKsemyRcB6M", "video", "peekvids"),
    ("https://www.facebook.com/video.php?v=274175099429670", "other", "facebook"),
    ("https://open.spotify.com/track/4PTG3Z6ehGkBFwjybzWkR8", "video", "spotify"),
    ("https://open.spotify.com/intl-de/album/2noRn2Aes5aoNVsU6iWThc?si=x", "playlist", "spotify"),
    ("spotify:playlist:37i9dQZF1DXcBWIGoYBM5M", "playlist", "spotify"),
    ("https://open.spotify.com/artist/4tZwfgrHOc3mvqYlEYSvVi", "playlist", "spotify"),
    ("https://open.spotify.com/episode/abc", "other", "spotify"),
    ("https://notpornhub.com.evil.example/view_video.php?viewkey=1", "other", ""),
    ("javascript:alert(1)", "other", ""),
    ("file:///C:/Windows/notepad.exe", "other", ""),
]


def links():
    for url, kind, site in LINKS:
        eq(E.classify_link(url), kind, f"classify_link({url!r})")
        eq(E.site_of(url), site, f"site_of({url!r})")
    eq(E.video_url("https://www.youtube.com/watch?v=abc&list=PL1&index=2"), "https://www.youtube.com/watch?v=abc",
       "video_url")
    eq(E.video_url("https://youtu.be/abc?list=PL1"), "https://youtu.be/abc", "video_url youtu.be")
    eq(E.playlist_url("https://www.youtube.com/watch?v=abc&list=PL1"), "https://www.youtube.com/playlist?list=PL1",
       "playlist_url")
    eq(E.playlist_url("https://www.youtube.com/watch?v=abc"), "https://www.youtube.com/watch?v=abc",
       "playlist_url without list")
    eq(E.social_url("https://twitter.com/u/status/123?s=20&t=abc"), "https://x.com/u/status/123", "social_url x")
    eq(E.social_url("https://fxtwitter.com/u/status/123/video/2"), "https://x.com/u/status/123/video/2",
       "social_url x video")
    eq(E.social_url("https://instagram.com/reels/AbC/?igsh=1"), "https://www.instagram.com/reel/AbC/",
       "social_url reels")
    eq(E.social_url("https://www.instagram.com/someone/p/AbC/"), "https://www.instagram.com/p/AbC/",
       "social_url profile post")
    eq(E.social_url("https://open.spotify.com/intl-de/track/4PTG3Z6ehGkBFwjybzWkR8?si=abc"),
       "https://open.spotify.com/track/4PTG3Z6ehGkBFwjybzWkR8", "social_url spotify")
    eq(E.social_url("spotify:album:2noRn2Aes5aoNVsU6iWThc"), "https://open.spotify.com/album/2noRn2Aes5aoNVsU6iWThc",
       "social_url spotify uri")
    # a TNAFlix / EMPFlix page in another language: yt-dlp's reader needs it without the language folder
    eq(E.social_url("https://www.tnaflix.com/es/amateur-porn/Rondo-Duo-Fortissimo-at-Dawn/video9498917"),
       "https://www.tnaflix.com/amateur-porn/Rondo-Duo-Fortissimo-at-Dawn/video9498917", "social_url tnaflix language")
    eq(E.social_url("https://www.empflix.com/pt-br/amateur/Some-Name/video123"),
       "https://www.empflix.com/amateur/Some-Name/video123", "social_url empflix language")
    eq(E.social_url("https://www.tnaflix.com/amateur-porn/Name/video1"), "https://www.tnaflix.com/amateur-porn/Name/video1",
       "social_url tnaflix as it is")
    eq(E.social_url("https://www.tnaflix.com/es/"), "https://www.tnaflix.com/es/", "social_url tnaflix home page")
    eq(len({E._read_key(u) for u in ("https://open.spotify.com/track/4PTG3Z6ehGkBFwjybzWkR8",
                                     "https://open.spotify.com/intl-fr/track/4PTG3Z6ehGkBFwjybzWkR8?si=1",
                                     "spotify:track:4PTG3Z6ehGkBFwjybzWkR8")}), 1, "spotify read keys")
    # what each site has
    eq(E.site_modes("soundcloud"), ["Audio only"], "soundcloud modes")
    eq(E.CHAPTERS_ONLY in E.site_modes("tiktok"), False, "tiktok has no chapters")
    eq(E.CHAPTERS_ONLY in E.site_modes(""), True, "other sites may have chapters")
    eq(E.fit_mode("soundcloud", "Video + audio"), "Audio only", "fit_mode soundcloud")
    eq(E.fit_mode("x", E.CHAPTERS_ONLY), "Video + audio", "fit_mode x")
    eq(E.defaults_key("pornhub"), "other", "pornhub uses Other sites' defaults")
    eq(E.defaults_key("tiktok"), "tiktok", "tiktok has its own defaults")
    eq(bool(E.login_options("https://www.youtube.com/watch?v=x")), False, "youtube never gets sign-ins")
    eq(E.spankbang_title({"id": "a5nfp", "title": "a5nfp"}, "https://spankbang.com/a5nfp/video/teasing+you"),
       "Teasing you", "spankbang title from the link")
    eq(E.spankbang_title({"id": "a5nfp", "title": "Real title"}, "https://spankbang.com/a5nfp/video/x"),
       "Real title", "spankbang keeps a real title")
    from ytdown import sites as S
    for s in S.SITES:
        need(S.site_of(f"https://www.{s.hosts[0]}/") == s.key, f"site_of host {s.hosts[0]}")
    eq(S.error_site("ERROR: [RedTube] 123: HTTP Error 404"), "redtube", "error_site")
    eq(E._error_site("ERROR: [youtube] abc: Sign in"), "", "_error_site leaves YouTube")
    eq(E.clean_error("ERROR: [Iwara] abc: Video may need login"),
       f"Iwara only shows this when signed in (or it's gone). {E.login_hint()}", "iwara login error")
    need(E.clean_error("ERROR: [SpankBang] a5nfp: Unable to download webpage: HTTP Error 403: Forbidden (caused by "
                       "<HTTPError 403: Forbidden>)").startswith("SpankBang refused the request (HTTP 403)"),
         "403 page = refused, not gone")
    need(E.clean_error("ERROR: [SomeSite] Some Video Title: Unable to download webpage: HTTP Error 403: Forbidden "
                       "(caused by <HTTPError 403: Forbidden>)").startswith("The site refused the request (HTTP 403)"),
         "403 from a site the app doesn't list, in plain words too")
    for raw in ("Unable to download webpage: Failed to perform, curl: (60) SSL: unable to obtain common name from "
                "peer certificate", "Unable to download webpage: [SSL: CERTIFICATE_VERIFY_FAILED] certificate verify "
                "failed: self-signed certificate"):  # (the PC's curl and the phone's Python say it differently)
        need(E.clean_error(f"ERROR: [Rule34Video] 4786781: {raw}").startswith("Rule34Video's secure connection "
                                                                              "failed"), "certificate error words")
    need("isn't on RedTube anymore" in E.clean_error("ERROR: [RedTube] 123: Unable to download webpage: HTTP Error 404"),
         "404 page = gone")
    eq(E.block_reason("ERROR: [spankbang] x: HTTP Error 429: Too Many Requests"), "SpankBang is limiting requests "
       "for now", "block_reason other site")
    eq(E.split_part("https://x.com/u/status/1#video-3"), ("https://x.com/u/status/1", 3), "split_part")
    eq(E.split_part("https://x.com/u/status/1"), ("https://x.com/u/status/1", None), "split_part none")
    eq(E.split_part(None), (None, None), "split_part None")
    eq(E.part_url("https://x.com/u/status/1#video-3", 5), "https://x.com/u/status/1#video-5", "part_url")
    # one read cache key for the same video however it's written
    keys = {E._read_key(u) for u in ("https://www.youtube.com/watch?v=abcdefghijk",
                                     "https://youtu.be/abcdefghijk", "https://m.youtube.com/watch?v=abcdefghijk&t=3",
                                     "https://www.youtube.com/shorts/abcdefghijk",
                                     "https://www.youtube.com/embed/abcdefghijk")}
    eq(keys, {"yt:abcdefghijk"}, "_read_key")
    eq(E._read_key("https://x.com/a/status/9#video-2"), "x:9#2", "_read_key x part")
    eq(E.is_stream_link("https://cdn.example/path/index.M3U8?token=1"), True, "is_stream_link")
    eq(E.is_stream_link("https://cdn.example/path/index.mp4"), False, "is_stream_link mp4")
    eq(E.is_stream_link("http://[::1"), False, "is_stream_link bad")
    return f"{len(LINKS)} links"


# ---- times ------------------------------------------------------------------------------------------------------
TIMES = [("0", 0.0), ("75.25", 75.25), ("1:02", 62.0), ("1:02:03.5", 3723.5), ("62:03", 3723.0), ("1h2m3s", 3723.0),
         ("2m", 120.0), ("90s", 90.0), ("1,5", 1.5), (" 4:05 ", 245.0), ("1h", 3600.0), ("0:00:00.001", 0.001),
         ("", None), (None, None), ("abc", None), ("1:60", None), ("1:2:3:4", None), ("-5", None), ("1:-5", None),
         ("nan", None), ("inf", None), ("-inf", None), ("1e3", None), ("1:nan", None), ("infinity", None),
         ("１:０２", None), ("1::2", None), (":", None), ("1.2.3", None), ("h", None), ("m", None), ("s", None),
         ("99999999999999999999", 99999999999999999999.0)]


def times():
    for text, want in TIMES:
        got = E.parse_time(text)
        if want is None:
            eq(got, None, f"parse_time({text!r})")
        else:
            need(got is not None and abs(got - want) < 1e-6, f"parse_time({text!r}): got {got!r}, want {want!r}")
    for t, plain, ms in [(0, "0:00", "0:00.000"), (59.9996, "0:59", "1:00.000"), (3723.5, "1:02:03", "1:02:03.500"),
                         (None, "0:00", "0:00.000"), (-3, "0:00", "0:00.000")]:
        eq(E.fmt_time(t), plain, f"fmt_time({t})")
        eq(E.fmt_time(t, ms=True), ms, f"fmt_time({t}, ms)")
    for t in (0, 1.5, 59.999, 61, 3599.5, 3600, 86399.999, 123456.789):
        back = E.parse_time(E.fmt_time(t, ms=True))
        need(back is not None and abs(back - t) < 0.0011, f"fmt_time/parse_time round trip {t} -> {back}")
    eq(E.fmt_duration(0), "", "fmt_duration 0")
    eq(E.fmt_duration(None), "", "fmt_duration None")
    eq(E.fmt_duration(3725), "1:02:05", "fmt_duration")
    eq(E.fmt_bytes(0), "?", "fmt_bytes 0")
    eq(E.fmt_bytes(1536), "1.5 KB", "fmt_bytes")
    eq(E.fmt_bytes(5 * 1024 ** 4), "5.0 TB", "fmt_bytes TB")
    c = E.Cut(10, 5)
    eq(c.length, 0.0, "Cut length never negative")
    return f"{len(TIMES)} times"


# ---- keys -------------------------------------------------------------------------------------------------------
def keys(workdir):
    k = "0123456789abcdef0123456789ABCDEF"
    eq(E.parse_key(k), k.lower(), "hex key")
    eq(E.parse_key("0x" + k), k.lower(), "0x key")
    eq(E.parse_key(f'  "{k}"  '), k.lower(), "quoted key")
    eq(E.parse_key(""), "", "empty key")
    eq(E.parse_key(None), "", "None key")
    for bad in ("xyz", "0123", k + "0", "0x", "zz" * 16, "01 23", "\x00" * 32):
        try:
            E.parse_key(bad)
        except ValueError:
            continue
        raise C.Fail(f"parse_key({bad!r}) accepted")
    raw_key = os.path.join(workdir, "raw.key")
    with open(raw_key, "wb") as f:
        f.write(bytes(range(16)))
    eq(E.parse_key(raw_key), bytes(range(16)).hex(), "16-byte key file")
    hex_key = os.path.join(workdir, "hex.key")
    with open(hex_key, "w") as f:
        f.write(k + "\n")
    eq(E.parse_key(hex_key), k.lower(), "hex key file")
    junk = os.path.join(workdir, "junk.key")
    with open(junk, "wb") as f:
        f.write(os.urandom(150))
    try:
        E.parse_key(junk)
        raise C.Fail("a random 150-byte file was taken as a key")
    except ValueError:
        pass
    eq(E.parse_iv("1"), "0" * 31 + "1", "short IV padded")
    eq(E.parse_iv("0xABC"), "0" * 29 + "abc", "0x IV")
    eq(E.parse_iv(""), "", "empty IV")
    eq(E.parse_iv(None), "", "None IV")
    for bad in ("g", "1" * 33, "0x" + "1" * 33, "12 34"):
        try:
            E.parse_iv(bad)
        except ValueError:
            continue
        raise C.Fail(f"parse_iv({bad!r}) accepted")


# ---- names ------------------------------------------------------------------------------------------------------
def names():
    cases = [("Normal title", "Normal title", 0), ("A: B?", "A： B？", 1), ("  spaces  ", "spaces", 0),
             ("ends with dot.", "ends with dot", 1), ("dots...", "dots", 1), ("CON", "CON_", 1), ("con.txt", "con_.txt", 1),
             ("LPT9", "LPT9_", 1), ("COM10", "COM10", 0), ("nul ", "nul_", 1), ("tab\there", "tabhere", 1),
             ("a/b\\c", "a⧸b⧹c", 1), ("", "fb", 1), ("   ", "fb", 1), ("...", "fb", 2), ("\x00\x01", "fb", 2),
             ("😀" * 100, "😀" * 90, 1), ("é" * 300, "é" * 180, 1)]
    for raw, want, nproblems in cases:
        got, problems = N.check(raw, "fb")
        eq(got, want, f"check({raw[:20]!r})")
        need(len(problems) >= nproblems, f"check({raw[:20]!r}) problems {problems}")
        if nproblems == 0:
            eq(problems, [], f"check({raw!r}) gave problems")
        need(N.length(got) <= N.MAX_LEN, f"check({raw[:20]!r}) too long")
        need(got == got.strip() and not got.endswith("."), f"check({raw[:20]!r}) ends badly: {got!r}")
        need(not any(c in got for c in '<>:"/\\|?*') and not any(ord(c) < 32 for c in got),
             f"check({raw[:20]!r}) kept a forbidden character: {got!r}")
    # a cut through an emoji ZWJ sequence leaves no loose joiner
    family = "👨\u200d👩\u200d👧" * 60
    got = N.shorten(family, 50)
    need(not got.endswith(("\u200d", "\ufe0f")), f"shorten left a joiner: {got[-3:]!r}")
    need(N.length(got) <= 50, "shorten too long")
    # plan: duplicates in the queue and files in the folder
    files = {"song.mp3", "song (2).mp3", "clip.en.srt"}
    p = N.plan([(1, "Song", "t", "mp3"), (2, "song", "t", "mp3"), (3, "Song", "t", "mp4"), (4, "clip", "t", "mp4",
                                                                                          ["en.srt"]),
                (5, "", "Title?", "mp3"), (6, "", "", "mp3")], "C:\\Out", files)
    eq(p[1].final, "Song (3)", "plan existing")
    eq(p[2].final, "song (4)", "plan dup after existing")
    eq(p[3].final, "Song", "plan other ext")
    eq(p[4].final, "clip (2)", "plan subtitle file taken")
    eq(p[5].final, "Title？", "plan empty name takes title")
    eq(p[6].final, "video", "plan nothing at all")
    # a deep folder leaves less room for the name
    deep = "C:\\" + "\\".join(["folder"] * 30)
    r = N.room(deep)
    need(10 <= r < N.MAX_LEN, f"room({len(deep)} chars) = {r}")
    long_plan = N.plan([(1, "x" * 300, "t", "mp4")], deep, set())
    need(len(deep) + 1 + len(long_plan[1].final) + 4 <= 260 or r == 10, "plan in a deep folder goes over 260")
    eq(E.safe_filename(None), "video", "safe_filename None")
    return f"{len(cases)} names"


# ---- chapters ---------------------------------------------------------------------------------------------------
def chapters():
    ch = [dict(c) for c in C.CHAPTERS]
    eq([(c["start_time"], c["end_time"], c["title"]) for c in E.clip_chapters(ch, E.Cut(2, 10))],
       [(0.0, 2.0, "Intro"), (2.0, 6.0, "Middle part"), (6.0, 8.0, "End")], "clip_chapters")
    eq(len(E.clip_chapters(ch, E.Cut(3.5, 10))), 2, "a sliver under 1 s at the start is dropped")
    eq([c["title"] for c in E.clip_chapters(ch, E.Cut(5, 5.5))], ["Middle part"], "cut shorter than a second")
    eq(E.clip_chapters(None, E.Cut(0, 5)), [], "no chapters")
    eq(E.clip_chapters([], E.Cut(0, 5)), [], "empty chapters")
    eq(E.clip_chapters(ch, E.Cut(20, 30)), [], "cut past the end")
    open_end = [{"start_time": 0, "title": "a"}, {"start_time": 5, "title": "b"}]
    eq([(c["start_time"], c["end_time"]) for c in E.clip_chapters(open_end, E.Cut(0, 9), 9)], [(0.0, 5.0), (5.0, 9.0)],
       "chapters without end times")
    meta = {"title": 'T "q" & <x>', "channel": "Ch; = #", "url": "https://u"}
    weird = ch + [{"start_time": 3700.0, "end_time": None, "title": "A --> B\nnew line"},
                  {"start_time": None, "title": ""}]
    for fmt, _label in E.CHAPTER_FORMATS:
        for rows in (ch, weird, []):
            text = E.chapters_text(rows, fmt, meta, duration=4000, audio_file="a.mp3")
            need(isinstance(text, str), f"chapters_text {fmt}")
            if fmt == "JSON":
                import json

                data = json.loads(text)
                eq(len(data["chapters"]), len(rows), "JSON chapter count")
            if fmt == "Matroska XML" and rows:
                import xml.dom.minidom

                xml.dom.minidom.parseString(text.split("\n", 2)[2] if False else text.replace(
                    '<!DOCTYPE Chapters SYSTEM "matroskachapters.dtd">', ""))
            if fmt == "WebVTT" and rows is weird:
                need(text.count("-->") == len(rows), "WebVTT: a title with --> broke the cue lines")
    yt = E.chapters_text(ch, "YouTube")
    eq(yt.splitlines(), ["0:00 Intro", "0:04 Middle part", "0:08 End"], "YouTube chapters")
    cue = E.chapters_text([{"start_time": 61.52, "end_time": 70, "title": "x"}], "CUE", {}, 70, "a.flac")
    need("INDEX 01 01:01:39" in cue and 'FILE "a.flac" WAVE' in cue, f"CUE times: {cue}")
    return ""


# ---- subtitles --------------------------------------------------------------------------------------------------
def subtitles():
    srt = ("1\n00:00:01,000 --> 00:00:03,000\nOne\n\n2\n00:00:05,000 --> 00:00:07,500\nTwo\nlines\n\n"
           "3\n00:00:09,000 --> 00:00:11,000\nThree\n")
    out = E.clip_srt(srt, 2, 10)
    eq(out.count("-->"), 3, "clip_srt keeps cues over the edges")
    need("00:00:00,000 --> 00:00:01,000" in out and "00:00:07,000 --> 00:00:08,000" in out, f"clip_srt times {out}")
    eq(E.clip_srt(srt, 20, 30), "", "clip_srt past the end")
    eq(E.clip_srt("", 0, 5), "", "clip_srt empty")
    eq(E.clip_srt("garbage\n\nmore garbage", 0, 5), "", "clip_srt garbage")
    eq(E.clip_srt(srt.replace("\n", "\r\n"), 0, None).count("-->"), 3, "clip_srt CRLF, open end")
    s = E.Settings(subs_prefs=["es", "en", "EN"])
    eq(E.pick_subtitles(s, ["en-US", "es-419", "fr"]), ["es-419", "en-US"], "pick_subtitles prefix")
    s.subs_langs = ["fr", "de"]
    eq(E.pick_subtitles(s, ["en", "fr"]), ["fr"], "pick_subtitles chosen")
    eq(E.pick_subtitles(E.Settings(subs_prefs=None), ["en"]), [], "pick_subtitles None prefs")
    eq(E.iso639_2("en-US"), "eng", "iso639_2")
    eq(E.iso639_2("iw"), "heb", "iso639_2 old code")
    eq(E.iso639_2("xx"), "und", "iso639_2 unknown")
    eq(E.iso639_2("fil"), "fil", "iso639_2 3-letter")
    eq(E.iso639_2(""), "und", "iso639_2 empty")
    eq(E.wants_subs(E.Settings(mode="Audio only", subs_embed=True)), False, "no subtitles in audio")
    eq(E.wants_subs(E.Settings(mode="Audio only", subs_file=True)), True, "subtitle files with audio")


# ---- errors and other text ---------------------------------------------------------------------------------------
def errors():
    eq(E.clean_error("ERROR: [youtube] dQw4w9WgXcQ: Video unavailable. This video is private"),
       "Video unavailable. This video is private", "clean_error")
    eq(E.clean_error(""), "Unknown error", "clean_error empty")
    eq(E.clean_error("\x1b[0;31mERROR:\x1b[0m unable to download video data: HTTP Error 403: Forbidden"),
       "unable to download video data: HTTP Error 403: Forbidden", "clean_error terminal colours")
    eq(E.clean_error("ERROR: "), "Unknown error", "clean_error only ERROR")
    need("cookies" not in E.clean_error("ERROR: [youtube] abcdefg: Sign in. Use --cookies-from-browser"),
         "clean_error kept command-line advice")
    eq(E.block_reason("ERROR: [youtube] x: Sign in to confirm you're not a bot"),
       "YouTube wants to confirm you're not a bot", "block_reason bot")
    eq(E.block_reason("HTTP Error 429: Too Many Requests"), "YouTube is limiting requests for now", "block 429")
    eq(E.block_reason("ERROR: [instagram] x: HTTP Error 429"), "Instagram is limiting requests for now",
       "block instagram")
    eq(E.block_reason("Sign in to confirm your age"), "", "age is not a block")
    eq(E.block_reason(""), "", "block empty")
    need("no video" in E.clean_error("ERROR: [twitter] 123: No video could be found in this tweet"),
         "x no video")
    raw = {"uploader": "Name", "description": "First line https://t.co/abc\nsecond"}
    eq(E.social_title(raw), "Name - First line", "social_title")
    eq(E.social_title(raw, 2, 3), "Name - First line (2 of 3)", "social_title part")
    eq(E.social_title({}), "Video", "social_title empty")
    eq(E.social_title({"description": "x" * 200}).endswith("…"), True, "social_title long")
    eq(E.stream_title("https://cdn.example/My%20Show/ep1/index.m3u8", "index"), "ep1", "stream_title folder")
    eq(E.stream_title("https://cdn.example/1080p/abcdef0123456789abcdef/index.m3u8", "index"), "cdn.example",
       "stream_title host")
    eq(E.stream_title("https://cdn.example/index.m3u8", "Real name"), "Real name", "stream_title real")
    tags = E.source_tags({"webpage_url": "u", "title": "t\0x", "uploader_url": "https://www.youtube.com/@a%20b"})
    eq(tags.get("CHANNEL_HANDLE"), "@a b", "source_tags handle")
    eq(tags.get("ORIGINAL_TITLE"), "tx", "source_tags drops NUL")
    eq(E.source_tags({}), {}, "source_tags empty")
    eq(E.short_side({"width": 720, "height": 1280}), 720, "short_side portrait")
    eq(E.short_side({"width": 1920, "height": 888}), 1080, "short_side wide film")
    eq(E.short_side({"height": 480}), 480, "short_side no width")
    eq(E.is_portrait({"formats": [{"width": 720, "height": 1280}, {"width": 100}]}), True, "is_portrait")
    eq(E.is_portrait(None), False, "is_portrait None")


# ---- settings --------------------------------------------------------------------------------------------------
def settings():
    for mode in E.MODES:
        for vf in E.VIDEO_FORMATS:
            for af in E.AUDIO_FORMATS:
                s = E.Settings(mode=mode, video_format=vf, audio_format=af, quality="720p")
                ext = E.final_ext(s)
                need(ext and ext.isalnum(), f"final_ext {mode} {vf} {af} = {ext!r}")
                if mode != E.CHAPTERS_ONLY:
                    o = E.build_options(s, "C:\\x", "media")
                    need(o.get("format"), f"build_options {mode} {vf} {af}: no format")
    raw = {"formats": [{"vcodec": "avc1", "width": 1920, "height": 1080}, {"vcodec": "vp9", "width": 1280,
                                                                           "height": 720}]}
    eq(E.needs_vp9_conversion(raw, E.Settings(video_format="WebM · VP9/AV1")), True, "vp9 conversion needed")
    eq(E.needs_vp9_conversion(raw, E.Settings(video_format="WebM · VP9/AV1", quality="720p")), False,
       "vp9 conversion not needed at 720p")
    eq(E.needs_vp9_conversion(None, E.Settings(video_format="WebM · VP9/AV1")), False, "vp9 None raw")
    # Threads / Instagram: the picture is VP9 already but the only sound is AAC, which WebM can't hold
    vp9 = {"vcodec": "vp09.00.40.08", "acodec": "none", "width": 1920, "height": 1080}
    raw = {"formats": [vp9, {"vcodec": "none", "acodec": "mp4a.40.5"}]}
    eq(E.needs_vp9_conversion(raw, E.Settings(video_format="WebM · VP9/AV1")), True, "WebM: only AAC sound")
    eq(E.needs_vp9_conversion(raw, E.Settings(video_format="MP4 · H.264")), False, "MP4 keeps AAC sound")
    raw = {"formats": [vp9, {"vcodec": "none", "acodec": "mp4a.40.2"}, {"vcodec": "none", "acodec": "opus"}]}
    eq(E.needs_vp9_conversion(raw, E.Settings(video_format="WebM · VP9/AV1")), False, "WebM: Opus sound there")
    eq(E.needs_vp9_conversion({"formats": [vp9]}, E.Settings(video_format="WebM · VP9/AV1")), False,
       "WebM: a video without sound")
    # X: a GIF's /video/1 link is refused by yt-dlp ("Media #1 is not a video"): read again as the plain post
    eq(E._x_without_media("https://x.com/a/status/12/video/1"), "https://x.com/a/status/12", "X link without media")
    eq(E._x_without_media("https://x.com/a/status/12/video/1#video-2"), "https://x.com/a/status/12#video-2",
       "X link without media keeps the part")
    eq(E._x_without_media("https://x.com/a/status/12"), None, "X plain link")
    eq(E._x_without_media("https://example.com/a/status/12/video/1"), None, "not X")
    real, asked = E._read_once, []

    def fake(url, *a, **k):
        asked.append(url)
        if url.endswith("/video/1"):
            raise RuntimeError("ERROR: [twitter] 12: Media #1 is not a video")
        if "status/13" in url:
            raise RuntimeError("ERROR: [twitter] 13: No video could be found in this tweet")
        return {"id": "12"}
    E._read_once = fake
    try:
        eq(E._read_now("https://x.com/a/status/12/video/1"), {"id": "12"}, "X GIF link read as the post")
        eq(asked, ["https://x.com/a/status/12/video/1", "https://x.com/a/status/12"], "X GIF link: two reads")
        try:
            E._read_now("https://x.com/a/status/13/video/2")
            need(False, "X: another error must stay")
        except RuntimeError as ex:
            need("No video" in str(ex), "X: another error stays as it is")
    finally:
        E._read_once = real
    s = E.Settings(subs_prefs=["en"])
    t = s.copy()
    t.subs_prefs.append("ja")
    eq(s.subs_prefs, ["en"], "Settings.copy shares lists")


def spotify():
    """Which YouTube search result is a Spotify track (no network: made-up results)."""
    from ytdown import spotify as S
    t = {"title": "Get Lucky (Radio Edit) [feat. Pharrell Williams]", "artists": ["Daft Punk", "Pharrell Williams"],
         "duration": 248, "album": "Get Lucky"}

    def r(i, title, channel, d):
        return {"id": i, "title": title, "channel": channel, "duration": d}
    results = [r("cover", "Get Lucky - Daft Punk (Piano Cover)", "PianoGuy", 248),
               r("live", "Daft Punk - Get Lucky (Live at the Grammys)", "Daft Punk", 250),
               r("long", "Daft Punk - Get Lucky (Full Album Version)", "Daft Punk", 369),
               r("other", "Get Lucky", "Someone Else", 248),
               r("sped", "daft punk get lucky sped up", "nightcorez", 200),
               r("ok", "Daft Punk - Get Lucky (Official Audio) ft. Pharrell Williams", "Daft Punk", 249),
               r("topic", "Get Lucky (Radio Edit)", "Daft Punk - Topic", 248)]
    eq([e["id"] for e in S.candidates(t, results)], ["topic", "ok"], "spotify candidates")
    eq(S.pick(t, results[:5]), None, "spotify: no right upload")
    live = dict(t, title="Get Lucky - Live")  # a live track takes the live upload
    eq(S.pick(live, results)["id"], "live", "spotify live track")
    jp = {"title": "夜に駆ける", "artists": ["YOASOBI"], "duration": 261}
    eq(S.pick(jp, [r("a", "YOASOBI「夜に駆ける」 Official Music Video", "Ayase / YOASOBI", 274)])["id"], "a",
       "spotify japanese title")
    # romanized another way, title in brackets, artist with a space, official upload in Japanese script
    hero = {"title": "Hero no Joken", "artists": ["yanaginagi", "Jun Maeda"], "duration": 303.7}
    found = S.candidates(hero, [
        r("lyr", "[Flaming June] Maeda Jun x yanagi nagi [Hero no Jouken] - romaji lyrics - English translation",
          "Clovered Cinnamon", 305),
        r("ks", "Killer Song", "yanaginagi official", 276),
        r("jp", "Heroの条件", "yanaginagi official", 304),
        r("other", "[Flaming June] Maeda Jun x Yanagi Nagi [Muteki no Soldier] -romaji lyrics-", "Clovered Cinnamon",
          324)])
    eq([e["id"] for e in found], ["jp", "lyr"], "spotify romaji / brackets / original script")
    eq(S.pick(hero, [r("x", "Heroの条件", "someone else", 304)]), None, "loose match needs the artist's channel")
    # YouTube Music song results: credited artists and album decide, not the uploader's name
    ashe = {"title": "Stop The Wedding!", "artists": ["Ashe"], "duration": 198.8, "album": "Stop The Wedding!"}

    def m(i, title, artists, album, d):
        return {"id": i, "title": title, "artists": artists, "channel": " & ".join(artists), "album": album,
                "duration": d, "catalog": True}
    ytm = [m("fr", "Stop The Wedding! (French Version)", ["Chloe Elodie"], "Stop The Wedding!", 220),
           m("other", "Stop The Wedding!", ["Mack Roy"], "Stop The Wedding!", 193),
           m("albumcut", "Stop The Wedding!", ["Ashe"], "The Girl Of Your Dreams", 199),
           m("single", "Stop The Wedding!", ["Ashe"], "Stop The Wedding!", 200),
           m("live", "Stop The Wedding!", ["Ashe"], "Live at the Greek", 199)]
    eq([e["id"] for e in S.candidates(ashe, ytm)], ["single", "albumcut"], "spotify youtube music ranking")
    eq(S.official(ashe, ytm[3]), True, "youtube music song by the artist is official")
    row = {"playlistItemData": {"videoId": "QNpdj3gzyq8"}, "flexColumns": [
        {"musicResponsiveListItemFlexColumnRenderer": {"text": {"runs": [{"text": "Heroの条件 - Hero no Joken"}]}}},
        {"musicResponsiveListItemFlexColumnRenderer": {"text": {"runs": [
            {"text": "yanaginagi", "navigationEndpoint": {"browseEndpoint": {"browseEndpointContextSupportedConfigs": {
                "browseEndpointContextMusicConfig": {"pageType": "MUSIC_PAGE_TYPE_ARTIST"}}}}},
            {"text": " • "},
            {"text": "Owari no Hoshi no Love Song", "navigationEndpoint": {"browseEndpoint": {
                "browseEndpointContextSupportedConfigs": {"browseEndpointContextMusicConfig": {
                    "pageType": "MUSIC_PAGE_TYPE_ALBUM"}}}}},
            {"text": " • "}, {"text": "5:04"}]}}}]}
    got = E._ytmusic_row(row)
    eq((got["id"], got["artists"], got["album"], got["duration"]),
       ("QNpdj3gzyq8", ["yanaginagi"], "Owari no Hoshi no Love Song", 304.0), "youtube music row")
    eq(E._ytmusic_row({"flexColumns": "junk"}), None, "youtube music row junk")
    yoru = {"title": "夜に駆ける", "artists": ["YOASOBI"], "duration": 258.8, "album": "THE BOOK"}
    single = m("single", "夜に駆ける", ["YOASOBI"], "夜に駆ける", 262)
    fan = {"id": "fan", "title": "【Vietsub】Yoru ni Kakeru「夜に駆ける」YOASOBI", "channel": "Ngô Bắp", "duration": 261}
    eq([e["id"] for e in S.candidates(yoru, [fan, single])], ["single", "fan"], "catalog single before a fan upload")
    eq(S.official(yoru, single), True, "catalog song within 10 s is official")
    two = {"title": "2.0", "artists": ["BTS"], "duration": 194}
    eq([e["id"] for e in S.candidates(two, [m("a", "2.0", ["BTS"], "ARIRANG", 194),
                                            m("b", "20", ["BTS"], "ARIRANG", 194)])], ["a"], "short title in words")
    eq(S.normalize("Beyoncé – Halo (feat. X) [Official]"), "beyonce halo", "normalize")
    eq(S.parse("https://open.spotify.com/intl-pt-BR/track/4PTG3Z6ehGkBFwjybzWkR8"), ("track", "4PTG3Z6ehGkBFwjybzWkR8"),
       "spotify parse intl")
    eq(S.parse("https://example.com/track/abc"), (None, None), "spotify parse other site")
    raw = S.merge({"title": "x", "channel": "Ch", "webpage_url": "https://www.youtube.com/watch?v=a"},
                  {"title": "Song", "artists": ["A", "B"], "album": "Alb", "date": "20200102", "number": 3,
                   "cover": "https://i.scdn.co/c"}, "https://open.spotify.com/track/t")
    eq((raw["title"], raw["track"], raw["artist"], raw["album"], raw["track_number"], raw["upload_date"],
        raw["channel"], raw["thumbnail"]), ("A, B - Song", "Song", "A, B", "Alb", 3, "20200102", "Ch",
                                            "https://i.scdn.co/c"), "spotify merge")


def review_fixes(workdir):
    """Bugs found in the December 2026 review: each case is the input that went wrong."""
    import subprocess

    from ytdown import queue_store as Q
    from ytdown import spotify as S
    from ytdown import ui
    from ytdown.queue_view import Item

    # half an emoji (Backspace next to one in Tk's name box) made queue.json unwritable
    eq(E.clean_text("Summer mix \udced\udca0\udcbc"), "Summer mix ", "clean_text drops a cut emoji")
    eq(E.clean_text("Party \ud83c\udf34"), "Party \U0001f334", "clean_text joins a whole pair")
    eq(E.clean_text("plain"), "plain", "clean_text plain")
    it = Item("https://www.youtube.com/watch?v=abcdefghijk", "Summer mix \ud83d")
    it.status, it.filename, it.settings = "ready", "Summer mix \udced\udca0", E.Settings()
    store = Q.QueueStore(os.path.join(workdir, "store"))
    try:
        need(store.save([it]), "queue with half an emoji not saved")
        back = Q.read_rows(store.path)[1]
        eq(len(back), 1, "queue with half an emoji read back")
        eq(Q.from_dict(back[0]).filename, "Summer mix ", "half an emoji left out when read")
    finally:
        store.release()
    # other sites' 429 named as YouTube's, and a run stopped for every site
    eq(E.block_reason("ERROR: [vimeo] 123: Unable to download JSON metadata: HTTP Error 429: Too Many Requests"),
       "Vimeo is limiting requests for now", "block_reason vimeo")
    eq(E.block_reason("ERROR: [generic] x: HTTP Error 429"), "The site is limiting requests for now", "block generic")
    eq(E.block_reason("ERROR: [download] Got error: HTTP Error 429"), "YouTube is limiting requests for now",
       "block_reason download tag is not a site")
    eq(E.block_reason("ERROR: [vimeo] 123: Video unavailable"), "", "block_reason vimeo other error")
    eq(E.limit_key("https://open.spotify.com/track/4PTG3Z6ehGkBFwjybzWkR8"), "youtube", "limit_key spotify")
    eq(E.limit_key("https://www.youtube.com/watch?v=abcdefghijk"), "youtube", "limit_key youtube")
    eq(E.limit_key("https://www.vimeo.com/123"), "vimeo.com", "limit_key other site")
    # a read that failed for the connection made the card Unavailable (and it was dropped)
    for msg in ("[Errno 11001] getaddrinfo failed", "The read operation timed out", "HTTP Error 503: Service Unavailable",
                "<urlopen error [WinError 10061] No connection could be made>"):
        need(E.is_transient(msg), f"is_transient {msg!r}")
    for msg in ("Video unavailable. This video is private", "HTTP Error 404: Not Found", "Unsupported URL"):
        need(not E.is_transient(msg), f"not is_transient {msg!r}")
    # a key file of 32 hex digits without a line break was taken as 32 raw bytes
    k = "0123456789abcdef0123456789abcdef"
    for name, data in (("nonl.key", k.encode()), ("crlf.key", (k + "\r\n").encode()),
                       ("utf16.key", ("\ufeff" + k).encode("utf-16-le")), ("spaced.key", " ".join(
                           k[i:i + 2] for i in range(0, 32, 2)).encode())):
        path = os.path.join(workdir, name)
        with open(path, "wb") as f:
            f.write(data)
        eq(E.parse_key(path), k, f"parse_key {name}")
    for bad in ("ab" * 24, "ab" * 32):  # 24- and 32-byte keys: HLS is AES-128
        try:
            E.parse_key(bad)
            raise C.Fail(f"parse_key took a {len(bad) // 2}-byte key")
        except ValueError:
            pass
    # an audio quality in "quality" (older files) broke the video download
    s = E.Settings.from_dict({"quality": "192 kbps"})
    eq((s.quality, s.audio_quality), ("Best", "192 kbps"), "legacy audio quality in quality")
    eq(ui.pick_quality(s.quality, [1080, 720]), "Best", "pick_quality after legacy value")
    # % in the save folder was read as part of yt-dlp's template
    o = E.build_options(E.Settings(), r"C:\x\100%% done", "media")
    eq(o["outtmpl"], r"C:\x\100%%%% done" + "\\media.%(ext)s", "outtmpl escapes %")
    # Spotify: cards downloaded as plain YouTube videos, playlist rows with YouTube thumbnails, other link forms
    raw = S.merge({"id": "vid12345678", "title": "Some upload", "webpage_url": "https://www.youtube.com/watch?v=vid12345678",
                   "extractor_key": "Youtube"},
                  {"title": "Song", "artists": ["Artist"]}, "https://open.spotify.com/track/4PTG3Z6ehGkBFwjybzWkR8")
    eq(E.video_info(raw, "https://open.spotify.com/track/4PTG3Z6ehGkBFwjybzWkR8").url,
       "https://open.spotify.com/track/4PTG3Z6ehGkBFwjybzWkR8", "spotify card keeps the spotify link")
    e = E.Entry(1, "4PTG3Z6ehGkBFwjybzWkR8", "https://open.spotify.com/track/4PTG3Z6ehGkBFwjybzWkR8", "x",
                youtube=False)
    eq(e.thumb_url, None, "spotify entry has no youtube thumbnail")
    eq(S.parse("https://open.spotify.com/user/someone/playlist/37i9dQZF1DXcBWIGoYBM5M"),
       ("playlist", "37i9dQZF1DXcBWIGoYBM5M"), "spotify user playlist link")
    eq(S.parse("https://open.spotify.com/episode/4rOoJ6Egrf8K2IrywzwOMk")[0], "episode", "spotify episode link")
    eq(E.classify_link("https://open.spotify.com/episode/4rOoJ6Egrf8K2IrywzwOMk"), "video", "podcast gets a card")
    # pasted text: punctuation after a link, and words that aren't links
    eq(ui.trim_link("https://youtu.be/abc,"), "https://youtu.be/abc", "trim_link comma")
    eq(ui.trim_link("https://youtu.be/abc)."), "https://youtu.be/abc", "trim_link bracket and dot")
    eq(ui.trim_link("https://en.wikipedia.org/wiki/A_(b)"), "https://en.wikipedia.org/wiki/A_(b)",
       "trim_link keeps its own bracket")
    # XVideos' / XNXX's HLS formats have heights but no codec name: the card offered only Best
    fmts = [{"format_id": "mp4-high"}, {"format_id": "hls-360p", "height": 360, "width": 640},
            {"format_id": "hls-720p", "height": 720, "width": 1280}, {"format_id": "a", "vcodec": "none", "height": 0}]
    eq(E.video_info({"id": "x", "formats": fmts}, "https://www.xvideos.com/video.x/y").heights, [720, 360],
       "heights without a codec name")
    # Niconico's comments are no subtitle language
    eq(E.subtitle_languages({"subtitles": {"comments": [{"ext": "json"}], "en": [{"ext": "vtt", "name": "English"}]}}),
       [("en", "English")], "niconico comments left out")
    # SourceTagsPP never wrote anything (its _vorbis was on another class)
    ff = E.find_ffmpeg() or "ffmpeg"
    tags = {"VIDEO_URL": "https://www.youtube.com/watch?v=abcdefghijk", "CHANNEL": "Ch"}
    import mutagen

    with E.new_ydl({}) as ydl:
        for ext, codec in (("m4a", "aac"), ("mp3", "libmp3lame"), ("opus", "libopus"), ("flac", "flac")):
            path = os.path.join(workdir, f"tags.{ext}")
            subprocess.run([ff, "-y", "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i",
                            "sine=frequency=440:duration=1", "-c:a", codec, path], check=True,
                           creationflags=0x08000000)
            pp = E.SourceTagsPP(ydl, tags)
            warnings = []
            pp.report_warning = warnings.append
            pp.run({"filepath": path})
            eq(warnings, [], f"SourceTagsPP {ext} warnings")
            f = mutagen.File(path)
            text = str(f.tags)
            need("abcdefghijk" in text, f"SourceTagsPP {ext}: no source link in the tags")


def js_on_demand():
    """YouTube is read without a JavaScript runtime, and again with one only when YouTube held formats back; deno
    isn't even looked for otherwise (offline: the single read is a stand-in)."""
    calls, found = [], []
    real = E._read_once, E.js_runtime
    plan = {}

    def fake_read(url, js=False, logger=None):
        calls.append((url, js, logger is not None))
        step = plan["js" if js else "plain"]
        if logger is not None:
            logger.warnings.extend(step.get("warnings", []))
        if "error" in step:
            raise RuntimeError(step["error"])
        return {"id": "js" if js else "plain", "webpage_url": url}

    def fake_runtime():
        found.append(1)
        return plan.get("runtime")
    E._read_once, E.js_runtime = fake_read, fake_runtime
    yt = "https://www.youtube.com/watch?v=abcdefghijk"
    always = "No supported JavaScript runtime could be found. Only deno is enabled by default; ... some formats may be missing."
    try:
        def run(what, **p):
            calls.clear()
            found.clear()
            plan.clear()
            plan.update(p)
            try:
                return E._read_now(p.get("url", yt))["id"]
            except RuntimeError as ex:
                return f"error: {ex}"

        eq(run("plain", plain={"warnings": [always]}, runtime={"deno": {}}), "plain", "normal read")
        eq((len(calls), found), (1, []), "normal read: one read, no runtime looked for")
        eq(run("held", plain={"warnings": ["n challenge solving failed: Some (or all) formats may be missing."]},
               js={}, runtime={"deno": {}}), "js", "held back: read again with the runtime")
        eq([c[1] for c in calls], [False, True], "held back: second read with js")
        eq(run("no runtime", plain={"warnings": ["This video is age-restricted; some (or all) formats may be missing"]},
               runtime=None), "plain", "held back, no runtime: the first read stands")
        eq(len(calls), 1, "no runtime: one read")
        eq(run("format", plain={"error": "ERROR: [youtube] x: Requested format is not available."}, js={},
               runtime={"quickjs": {}}), "js", "format error: read again with the runtime")
        eq(run("private", plain={"error": "ERROR: [youtube] x: Private video"}, runtime={"deno": {}}),
           "error: ERROR: [youtube] x: Private video", "a private video isn't read twice")
        eq((len(calls), found), (1, []), "private: one read, no runtime looked for")
        eq(run("js fails", plain={"warnings": ["Signature solving failed: Some (or all) formats may be missing."]},
               js={"error": "deno crashed"}, runtime={"deno": {}}), "plain", "runtime read fails: the first stands")
        eq(run("other site", url="https://soundcloud.com/a/b", plain={}, runtime={"deno": {}}), "plain", "other site")
        eq((calls[0][2], found), (False, []), "other site: no warnings kept, no runtime looked for")
    finally:
        E._read_once, E.js_runtime = real
    # building options never looks for a runtime unless asked
    E.js_runtime = lambda: (_ for _ in ()).throw(AssertionError("looked for a runtime"))
    try:
        eq(E.base_options()["js_runtimes"], {}, "base_options: no runtime (yt-dlp would look for deno on the PATH)")
    finally:
        E.js_runtime = real[1]
    # which runtime: deno first (quicker), the built-in QuickJS without it, nothing when neither is there
    import shutil
    saved = E.find_deno, E.find_quickjs, shutil.which
    try:
        for deno, on_path, qjs, want in (("C:/app/deno.exe", None, "C:/q/qjs.exe", "deno"),
                                         (None, "C:/bin/deno.exe", "C:/q/qjs.exe", "deno"),
                                         (None, None, "C:/q/qjs.exe", "quickjs"), (None, None, None, None)):
            E.find_deno, E.find_quickjs = (lambda d=deno: d), (lambda q=qjs: q)
            shutil.which = lambda name, p=on_path: p
            got = E.js_runtime()
            eq(next(iter(got)) if got else None, want, f"js_runtime with deno={deno} PATH={on_path} qjs={qjs}")
    finally:
        E.find_deno, E.find_quickjs, shutil.which = saved
    need(E._held_back("n challenge solving failed: Some (or all) formats may be missing."), "_held_back n")
    need(not E._held_back(always), "_held_back ignores the every-read warning")


def deno_download(workdir):
    """Help > Download deno, offline: the checksum file's two layouts, a wrong checksum, a file that isn't a release,
    the old deno running while it's replaced, and Remove (the network is a stand-in serving made-up files)."""
    import hashlib
    import io
    import zipfile

    from ytdown import deno_loader as D

    h = "EFDEB5D780FABA02B4AF2DDDAAAE6B360C188F97F0E43774DF56E0240B7AEADE"
    eq(D.expected_sha256(f"\nAlgorithm : SHA256\nHash      : {h}\nPath      : C:\\a\\deno.zip\n"), h.lower(),
       "PowerShell layout")
    eq(D.expected_sha256(f"{h.lower()} *deno-x86_64-pc-windows-msvc.zip"), h.lower(), "sha256sum layout")
    eq(D.expected_sha256("nothing here"), None, "no checksum")

    folder = os.path.join(workdir, "deno_app")
    os.makedirs(folder, exist_ok=True)
    real = D.app_dir, D._get, D.version_of
    D.app_dir = lambda: folder
    served = {}

    class Reply(io.BytesIO):
        headers = {}

        def __enter__(self):
            self.headers = {"Content-Length": str(len(self.getvalue()))}
            return self

        def __exit__(self, *a):
            self.close()
    D._get = lambda url, timeout=30: Reply(served[url.rsplit("/", 1)[-1]])
    D.version_of = lambda exe: "9.9.9" if os.path.isfile(exe) and open(exe, "rb").read(4) == b"MZ\x90\x00" else None

    def release(exe=b"MZ\x90\x00 fake deno", name="deno.exe", good_sum=True):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr(name, exe)
        data = buf.getvalue()
        served[D.ASSET] = data
        digest = hashlib.sha256(data if good_sum else b"other").hexdigest().upper()
        served[D.ASSET + ".sha256sum"] = f"Algorithm : SHA256\nHash      : {digest}\n".encode()

    def leftovers():
        return sorted(n for n in os.listdir(folder) if n != "deno.exe")
    try:
        release()
        eq(D.download(), "9.9.9", "download: version")
        need(os.path.isfile(D.path()), "download: deno.exe next to the app")
        eq(leftovers(), [], "download: nothing else left")
        for what, kw, msg in (("wrong checksum", {"good_sum": False}, "checksum"),
                              ("not a release", {"name": "other.exe"}, "isn't a deno release"),
                              ("doesn't start", {"exe": b"not an exe"}, "doesn't start")):
            release(**kw)
            try:
                D.download()
                need(False, f"{what}: no error")
            except RuntimeError as ex:
                need(msg in str(ex), f"{what}: said {ex}")
            eq(leftovers(), [], f"{what}: nothing left behind")
            need(open(D.path(), "rb").read() == b"MZ\x90\x00 fake deno", f"{what}: the good deno stays")
        # the old one running (held open: Windows won't replace it): the new one waits, then goes in place
        release(exe=b"MZ\x90\x00 newer deno")
        held = open(D.path(), "rb")
        try:
            eq(D.download(), "9.9.9", "while running: version")
            eq(leftovers(), ["deno.exe.new"], "while running: the new one waits")
        finally:
            held.close()
        real_app = E.app_dir
        E.app_dir = lambda: folder
        try:
            eq(E.find_deno(), D.path(), "find_deno after the old one stopped")
        finally:
            E.app_dir = real_app
        need(open(D.path(), "rb").read() == b"MZ\x90\x00 newer deno", "the waiting one is in place")
        eq(leftovers(), [], "nothing waiting any more")
        D.remove()
        eq(os.listdir(folder), [], "Remove deletes deno")
        D.remove()  # (nothing there: no error)
    finally:
        D.app_dir, D._get, D.version_of = real


def site_signins(workdir):
    """The Android app's own sign-in per site (engine.site_logins): used for that site only, before the shared one;
    YouTube never; its words when the file is gone or the site still wants a sign-in."""
    path = os.path.join(workdir, "x-cookies.txt")
    with open(path, "w", encoding="utf-8") as f:
        f.write("# Netscape HTTP Cookie File\n.x.com\tTRUE\t/\tTRUE\t2000000000\tauth_token\tabc\n")
    old = dict(E.logins), dict(E.site_logins), E.SIGNINS_MENU
    try:
        E.logins.update(browser="", file="")
        E.site_logins.clear()
        E.site_logins["x"] = path
        E.SIGNINS_MENU = "Menu > Sign-ins"
        eq(E.login_options("https://x.com/a/status/1"), {"cookiefile": path}, "x uses its own sign-in")
        eq(E.login_options("https://www.instagram.com/reel/a/"), {}, "instagram doesn't get x's")
        eq(E.login_options("https://www.youtube.com/watch?v=x"), {}, "youtube never gets a sign-in")
        E.logins["file"] = path + ".shared"
        open(E.logins["file"], "w").close()
        eq(E.login_options("https://x.com/a/status/1"), {"cookiefile": path}, "own sign-in before the shared file")
        eq(E.login_options("https://www.tiktok.com/@a/video/1"), {"cookiefile": E.logins["file"]},
           "other sites get the shared file")
        E.logins["file"] = ""
        need("in Menu > Sign-ins" in E.clean_error("ERROR: [twitter] 1: NSFW tweet requires authentication"),
             "signed-in failure names the phone's menu")
        need("sign out of X and in again" in E.clean_error("ERROR: [twitter] 1: NSFW tweet requires authentication"),
             "signed-in failure says to sign in again")
        eq(E.clean_error("ERROR: [Instagram] a: Requested content is not available, rate-limit reached or login "
                         "required"),
           f"Instagram only shows this when signed in (or the post is gone). Sign in with Menu > Sign-ins.",
           "not signed in to instagram")
        need(E.clean_error("ERROR: [twitter] 1: HTTP Error 401: Unauthorized").startswith(
            "X refused the sign-in, and the post isn't public"), "x refused its own sign-in")
        os.remove(path)
        try:
            E.login_options("https://x.com/a/status/1")
            need(False, "a gone sign-in file is said")
        except RuntimeError as ex:
            eq(str(ex), "The X sign-in is gone: sign in again in Menu > Sign-ins.", "gone sign-in words")
    finally:
        E.logins.clear()
        E.logins.update(old[0])
        E.site_logins.clear()
        E.site_logins.update(old[1])
        E.SIGNINS_MENU = old[2]


MOON_PAGE = """<meta property="video:duration" content="1245"/>
<video class="ad-video" src="https://cloudnet.hentai-moon.com/candyai/advert.mp4"></video>
<script>var flashvars = { video_id: '7806', video_title: 'Pure x Holic: What\\'s this!? - Ep.2',
video_categories: 'Ahegao, Harem', license_code: '$1',
video_url: 'https://hentai-moon.com/get_file/1/aa/7000/7806/7806.mp4/?v-acctoken=x', video_url_text: '480p',
video_alt_url: 'https://hentai-moon.com/get_file/1/bb/7000/7806/7806_720p.mp4/?v-acctoken=y',
video_alt_url_text: '720p', video_alt_url2: 'https://hentai-moon.com/videos/7806/pure-x-holic-ep-2/',
video_alt_url2_text: 'More', preview_url: 'https://hentai-moon.com/contents/videos_screenshots/7000/7806/preview.jpg'
};</script>"""


def own_readers():
    """The app's readers for sites yt-dlp doesn't know, and the length of a video that's streamed in pieces."""
    from ytdown import extractors as X

    import base64
    episode = "https://www.todo-anime.net/ver/20808/example/episodio-1"
    player = "https://www.mp4upload.com/embed-31pxyj6166fi.html"
    media = "https://a4.mp4upload.com:183/d/sample.mp4"
    encoded = base64.b64encode(player.encode()).decode()
    pages = {episode: f'<title>Example | Todo-Anime</title><button data-player="{encoded}">',
             player: f'<video src="{media}">'}
    reader = X.TodoAnimeIE(E.new_ydl({}))
    reader._download_webpage = lambda url, *a, **kw: pages[url]
    eq(E.classify_link(episode), "video", "Todo Anime episode")
    result = reader._real_extract(episode)
    preview, = result["formats"]
    eq((result["title"], preview["url"], preview["http_headers"]["Referer"]),
       ("Example", media, player), "Todo Anime preview format and referer")

    eq(result["thumbnail"], None, "missing episode poster")
    poster = "https://a4.mp4upload.com/i/episode.jpg"
    pages[player] = f'<video src="{media}" poster="{poster}">'
    eq(reader._real_extract(episode)["thumbnail"], poster, "episode poster")

    series = "https://www.todo-anime.net/anime/976/example/?lang=es"
    eq(E.classify_link(series), "playlist", "Todo Anime series")
    listing = X.TodoAnimeSeriesIE(E.new_ydl({}))
    html = ('<title>Example - Todo-Anime</title>'
            f'<a href="{episode}">First</a><a href="{episode}?duplicate">First</a>'
            '<a href="/ver/20809/example/episodio-2/">Next</a>'
            '<a href="/ver/99/another/episodio-1">Related</a>'
            '<a href="https://invalid.example/ver/1/example/episodio-3">External</a>')
    listing._download_webpage = lambda *a, **kw: html
    result = listing._real_extract(series)
    eq(result["title"], "Example", "series title")
    eq([(e["id"], e["title"]) for e in result["entries"]],
       [("20808", "Example episodio 1"), ("20809", "Example episodio 2")], "unique episodes in page order")
    eq(result["entries"][0]["url"], episode, "episode link")
    row = E.Entry(1, "20808", episode, "Example", youtube=False)
    eq(row.poster_episode, episode, "resolve episode poster for the picker")
    row.thumb = poster
    eq(row.poster_episode, None, "use an existing poster directly")
    row.thumb, row.unavailable = "", "Unavailable"
    eq(row.poster_episode, None, "skip unavailable episodes")

    page = "https://ahetxy.org/a3b/6plzgxax11pm"
    link = "https://ahetxy.org/api/videos/stream/sample.token"
    eq(E.classify_link(page), "video", "Ahetxy watch page")
    reader = X.AhetxyIE()
    need(not reader.authorize(page, link.replace("ahetxy.org", "example.org")), "reject unrelated links")
    need(reader.authorize(page, link), "accept Ahetxy file link")
    try:
        reader._download_json = lambda *a, **kw: {"title": "Sample"}
        result = reader._real_extract(page)
        eq((result["title"], result["url"]), ("Sample", link), "Ahetxy authorized file")
        eq(reader._real_extract(link)["url"], link, "Ahetxy direct link")
    finally:
        reader._links.pop(page, None)

    from ytdown import media as M
    with E.new_ydl(dict(E.base_options(), quiet=True)) as ydl:
        keys = list(ydl._ies)
        eq(keys[-1], "Generic", "yt-dlp's catch-all reader is asked last")
        need("HentaiMoon" in keys, "the hentai-moon reader is in the list")
        ie = ydl.get_info_extractor("HentaiMoon")
        need(isinstance(ie, X.HentaiMoonIE), "the app's hentai-moon reader is the one used")
        for link, fits in (("https://hentai-moon.com/videos/7806/pure-x-holic-ep-2/", True),
                           ("https://www.hentai-moon.com/embed/7806", True),
                           ("https://hentai-moon.com/tags/big-boobs/", False),
                           ("https://hentai-moon.com/", False)):
            eq(ie.suitable(link), fits, f"hentai-moon reader takes {link}")
        asked = []
        ie._download_webpage = lambda url, *a, **kw: asked.append(url) or MOON_PAGE
        got = ie._real_extract("https://hentai-moon.com/videos/7806/pure-x-holic-ep-2/")
        eq(got["title"], "Pure x Holic: What's this!? - Ep.2", "hentai-moon title")
        eq(got["duration"], 1245, "hentai-moon length")
        eq([(f["format_id"], f["height"]) for f in got["formats"]], [("480p", 480), ("720p", 720)],
           "hentai-moon files: the two files, not the advert and not the link to a page")
        eq(got["categories"], ["Ahegao", "Harem"], "hentai-moon categories")
        del asked[:]
        got = ie._real_extract("https://hentai-moon.com/embed/7806")  # (the page names the video's own page)
        eq(asked, ["https://hentai-moon.com/embed/7806", "https://hentai-moon.com/videos/7806/pure-x-holic-ep-2/"],
           "an embed link reads the video's page")
        ie._download_webpage = lambda url, *a, **kw: "<html>nothing here</html>"
        try:
            ie._real_extract("https://hentai-moon.com/videos/1/gone/")
            need(False, "a page without files is an error")
        except Exception as ex:
            need("No video files on the page" in str(ex), f"a page without files says so: {ex}")

        # which reader takes which link (the first in yt-dlp's order that says yes)
        def reader_of(link):
            return next(key for key, one in ydl._ies.items() if one.suitable(link))
        for link, want in (
                ("https://hentaila.com/media/muramata-san-no-aijou/3", "HentaiLa"),
                ("https://www.hentaila.com/media/muramata-san-no-aijou/3/", "HentaiLa"),
                ("https://hentaila.com/media/muramata-san-no-aijou", "HentaiLaSeries"),
                ("https://hentaila.com/hub", "Generic"),
                ("https://hentaimama.io/episodes/sare-tsuma-wa-ubawaretai-episode-2/", "HentaiMama"),
                ("https://hentaimama.io/tvshows/sibling-secret/", "HentaiMamaSeries"),
                ("https://hentaimama.io/genre/uncensored/", "Generic"),
                ("https://watchhentai.net/videos/sare-tsuma-wa-ubawaretai-episode-2-id-01/", "WatchHentai"),
                ("https://watchhentai.net/series/sakura-saku-chiru-hanabira/", "WatchHentaiSeries"),
                ("https://watchhentai.net/genre/ahegao/", "Generic"),
                ("https://aki-h.com/videos/E8yhjF3Hyc/", "AkiH"),
                ("https://aki-h.com/watch/aL9DGYSPCM/", "AkiH"),
                ("https://aki-h.com/episode/mankitsu-happening/", "AkiHSeries"),
                ("https://aki-h.com/mankitsu-happening/", "AkiHSeries"),
                ("https://aki-h.com/genre/2d/", "Generic"),
                ("https://aki-h.com/az-list/other/", "Generic"),
                ("https://aki-h.com/popular/", "Generic"),
                ("https://aki-h.com/", "Generic")):
            eq(reader_of(link), want, f"reader for {link}")
            # (a series link is known as a list before it's read, so the picker opens at once)
            eq(E.classify_link(link), "playlist" if want.endswith("Series") else "other" if want == "Generic"
               else "video", f"kind of {link}")
        eq(E.classify_link("https://hentai-moon.com/videos/7806/some-title/"), "video", "kind of a hentai-moon link")

        # watchhentai: the scrambled file links, and the page's own length left out
        import base64

        def scramble(link):  # (what the site does: base64, reversed, XOR, URL-safe base64)
            back = base64.b64encode(link.encode()).rstrip(b"=")[::-1]
            return base64.urlsafe_b64encode(bytes(b ^ (13 + i % 17) for i, b in enumerate(back))).decode().rstrip("=")
        files = ["https://userfiles.net/files/S/some-show/some-show-2_1080p.mp4",
                 "https://userfiles.net/files/S/some-show/some-show-2_720p.mp4"]
        for link in files + ["https://userfiles.net/a.mp4", "https://userfiles.net/files/X/" + "y" * 61 + ".mp4"]:
            eq(X._watchhentai_link(scramble(link)), link, "watchhentai link unscrambled")
        eq(X._watchhentai_link("not a link!"), None, "watchhentai: garbage is no link")
        eq(X._watchhentai_link(""), None, "watchhentai: nothing is no link")
        pages = {
            "https://watchhentai.net/videos/some-show-episode-2-id-01/":
                "<title>Some Show - Episode 2 - Watch Hentai, Stream Online English Subbed</title>"
                "<iframe class='metaframe rptss' data-primary-player-url=\"https://watchhentai.net/player/71688/1/mp4/\">",
            "https://watchhentai.net/player/71688/1/mp4/":
                '"duration":"PT24M50S" var whJwSources = [{"file":"%s","type":"video/mp4","label":"1080p","default":true},'
                '{"file":"%s","type":"video/mp4","label":"720p"},{"file":"junk"}];' % tuple(map(scramble, files)),
        }
        ie = ydl.get_info_extractor("WatchHentai")
        ie._download_webpage = lambda url, *a, **kw: pages[url]
        got = ie._real_extract("https://watchhentai.net/videos/some-show-episode-2-id-01/")
        eq(got["title"], "Some Show - Episode 2", "watchhentai title")
        eq([(f["format_id"], f["url"], f["http_headers"]["Referer"]) for f in got["formats"]],
           [("1080p", files[0], "https://watchhentai.net/"), ("720p", files[1], "https://watchhentai.net/")],
           "watchhentai files, each with the site as Referer")
        need("duration" not in got, "watchhentai: the page's (wrong) length isn't taken")

        # hentaimama: the player tabs in the page's order, the first one that has files is taken
        asked = []
        tabs_page = ('<meta itemprop="name" content="Some Show Episode 2"> postid-84839 '
                     '<a class="options" href="#option-5">mi-1</a><a class="options" href="#option-3">mi-2</a>')

        def mama(url, video_id, note=None, *a, **kw):
            asked.append((url, (kw.get("data") or b"").decode()))
            if url.endswith("admin-ajax.php"):
                tab = kw["data"].decode().rsplit("i=", 1)[1]
                return ('["","","%s","","%s"]' % (
                    '<iframe src=\\"https://other.example/player\\">',
                    '<iframe src=\\"https://hentaimama.io/?dt_embed=r2-mp4&#038;p=abc&#038;ep=84839\\">')
                    if tab == "5" else "[]")
            if "dt_embed" in url:
                return ('jwplayer("x").setup({sources: [{"file":"https://gdvid.info/a/1080p/a-1080p.mp4","label":"1080p",'
                        '"type":"mp4"},{"file":"https://gdvid.info/a/480p/a-480p.mp4","label":"480p","type":"mp4"}], '
                        'tracks: []})')
            return tabs_page
        ie = ydl.get_info_extractor("HentaiMama")
        ie._download_webpage = mama
        got = ie._real_extract("https://hentaimama.io/episodes/some-show-episode-2/")
        eq(got["title"], "Some Show Episode 2", "hentaimama title")
        eq([(f["format_id"], f["height"]) for f in got["formats"]], [("1080p", 1080), ("480p", 480)],
           "hentaimama files")
        eq([a for a in asked if a[1]], [("https://hentaimama.io/wp-admin/admin-ajax.php",
                                         "action=get_player_contents&a=84839&i=5")],
           "hentaimama: the first tab had the files, the second wasn't asked")
        need(not any("other.example" in a[0] for a in asked), "hentaimama: another site's player isn't opened")

        # threads: the post of the link among the page's other posts; a quoted video; several videos = a list
        import json as _json

        def thread_page(*posts):
            data = {"require": [["x", None, None, [{"__bbox": {"result": {"data": {
                "relatedPosts": [posts[-1]], "media": posts[0], "replies": list(posts[1:])}}}}]]]}
            return ('<script type="application/json" data-sjs>{"other":1}</script>'
                    f'<script type="application/json" data-sjs>{_json.dumps(data, separators=(",", ":"))}</script>')

        def tpost(code, files=None, **more):
            return dict({"code": code, "taken_at": 1797969648, "like_count": 4, "original_width": 1920,
                         "original_height": 1080, "user": {"username": "someone", "full_name": "Some One"},
                         "caption": {"text": "First line  of the post\nsecond line"},
                         "video_versions": [{"type": 101, "url": u, "width": 1280, "height": 720} for u in files or []]
                         or None, "image_versions2": {"candidates": [{"url": f"https://cdn.example/{code}.jpg"}]}},
                        **more)

        pages = {}
        ie = ydl.get_info_extractor("Threads")
        ie._download_webpage = lambda url, *a, **kw: pages[url]
        other = tpost("OTHERcode12", ["https://cdn.example/other.mp4"])
        pages["https://www.threads.com/@someone/post/MYcode_1234"] = thread_page(
            tpost("MYcode_1234", ["https://cdn.example/mine.mp4", "https://cdn.example/mine.mp4"]), other, other)
        got = ie._real_extract("https://www.threads.net/@someone/post/MYcode_1234/?xmt=abc&slof=1")
        eq((got["id"], got["title"], got["uploader"], got["uploader_id"], got["timestamp"]),
           ("MYcode_1234", "First line of the post", "Some One", "someone", 1797969648), "threads post")
        eq([(f["url"], f["width"], f["height"]) for f in got["formats"]], [("https://cdn.example/mine.mp4", 1280, 720)],
           "threads: the link's post, not the reply's; the same file once")
        eq(got["webpage_url"], "https://www.threads.com/@someone/post/MYcode_1234", "threads link without tracking")
        # (no video of its own: the quoted post's)
        pages["https://www.threads.com/t/QUOTEcode12"] = thread_page(
            tpost("QUOTEcode12", caption=None, text_post_app_info={"share_info": {"quoted_post": other}}), other)
        got = ie._real_extract("https://www.threads.com/t/QUOTEcode12")
        eq((got["title"], got["formats"][0]["url"]), ("Post by @someone", "https://cdn.example/other.mp4"),
           "threads: a quoted video, and a post without text")
        # (the usual quote of a video: an attachment under the text)
        pages["https://www.threads.com/t/ATTACHcode1"] = thread_page(
            tpost("ATTACHcode1", text_post_app_info={"share_info": {"quoted_post": None,
                                                                    "quoted_attachment_post": other}}), other)
        got = ie._real_extract("https://www.threads.com/t/ATTACHcode1")
        eq(got["formats"][0]["url"], "https://cdn.example/other.mp4", "threads: a video quoted as an attachment")
        # (the Threads app's Share link: another code, which leads on to the post)

        class Landed:
            def __init__(self, url):
                self.url = url
        ie._request_webpage = lambda url, *a, **kw: Landed(
            "https://www.threads.com/@someone/post/MYcode_1234?xmt=AQG0&slof=1" if url.endswith("/SHAREcode1")
            else "https://www.threads.com/login")
        got = ie._real_extract("https://www.threads.com/share/SHAREcode1?xmt=1")
        eq((got["_type"], got["url"]), ("url", "https://www.threads.com/@someone/post/MYcode_1234"),
           "threads: a share link leads on to its post")
        try:
            ie._real_extract("https://www.threads.com/share/GONEshare12")
            need(False, "threads: a share link that leads nowhere should fail")
        except Exception as ex:
            need("doesn't lead to a post" in str(ex), f"threads: a dead share link says so ({ex})")
        eq((reader_of("https://www.threads.com/share/BpN2-MBZla"),
            E.classify_link("https://www.threads.com/share/BpN2-MBZla")), ("Threads", "video"), "threads share link")
        # (signed in, the post has a list of more qualities too; one that can't be read leaves the plain file)
        mpd = ('<?xml version="1.0"?><MPD xmlns="urn:mpeg:dash:schema:mpd:2011" type="static" '
               'mediaPresentationDuration="PT32.8S"><Period duration="PT32.8S">'
               '<AdaptationSet contentType="video"><Representation id="v1080" mimeType="video/mp4" '
               'codecs="vp09.00.40.08" width="1920" height="1080" bandwidth="2000000">'
               '<BaseURL>https://cdn.example/dash-1080.mp4</BaseURL></Representation></AdaptationSet>'
               '<AdaptationSet contentType="audio"><Representation id="a1" mimeType="audio/mp4" codecs="mp4a.40.5" '
               'audioSamplingRate="44100" bandwidth="90000"><BaseURL>https://cdn.example/dash-audio.mp4</BaseURL>'
               '</Representation></AdaptationSet></Period></MPD>')
        for code, text, want in (("DASHcode123", mpd, [720, 1080, None]), ("BADdash1234", "<MPD", [720])):
            pages[f"https://www.threads.com/t/{code}"] = thread_page(
                tpost(code, ["https://cdn.example/plain.mp4"], video_dash_manifest=text), other)
            got = ie._real_extract(f"https://www.threads.com/t/{code}")
            eq(sorted((f.get("height") for f in got["formats"]), key=lambda h: h or 9999), want,
               f"threads: the qualities of a signed-in page ({code})")
        # (several videos: a list of ?video=n links, each read as one video)
        many = tpost("MANYcode123", carousel_media=[
            tpost("x1", ["https://cdn.example/one.mp4"]), {"video_versions": None},
            tpost("x2", ["https://cdn.example/two.mp4"])])
        pages["https://www.threads.com/@someone/post/MANYcode123"] = thread_page(many, other)
        got = ie._real_extract("https://www.threads.com/@someone/post/MANYcode123")
        eq((got["_type"], [e["url"] for e in got["entries"]]),
           ("playlist", ["https://www.threads.com/@someone/post/MANYcode123?video=1",
                         "https://www.threads.com/@someone/post/MANYcode123?video=2"]), "threads: several videos")
        got = ie._real_extract("https://www.threads.com/@someone/post/MANYcode123?video=2")
        eq((got["id"], got["title"], got["formats"][0]["url"]),
           ("MANYcode123_2", "First line of the post (2)", "https://cdn.example/two.mp4"), "threads: video 2 of a post")
        for link, words in (("https://www.threads.com/@someone/post/MANYcode123?video=3", "no video 3"),
                            ("https://www.threads.com/t/GONEcode123", "without signing in")):
            pages.setdefault("https://www.threads.com/t/GONEcode123", thread_page(other, other))
            try:
                ie._real_extract(link)
                need(False, f"threads: {link} should fail")
            except Exception as ex:
                need(words in str(ex), f"threads: {link} says '{words}' ({ex})")
        pages["https://www.threads.com/t/TEXTcode123"] = thread_page(tpost("TEXTcode123"), other)
        try:
            ie._real_extract("https://www.threads.com/t/TEXTcode123")
            need(False, "threads: a post without a video should fail")
        except Exception as ex:
            need("no video" in str(ex), f"threads: a text post says so ({ex})")
        # (a sign-in Threads refuses shows no post at all: said in the words that make the engine read without it;
        # a signed-in page without the post is the account's not being let in)
        ie._get_cookies = lambda url: {"sessionid": "x"}
        for user, words, refused in (("0", "Unauthorized", True), ("17841400000", "to this account", False)):
            pages["https://www.threads.com/t/GONEcode123"] = thread_page(other, other) + f'{{"USER_ID":"0","actorID":"{user}"}}'
            try:
                ie._real_extract("https://www.threads.com/t/GONEcode123")
                need(False, "threads: a post that isn't in the page should fail")
            except Exception as ex:
                need(words in str(ex), f"threads, signed in as {user}: says '{words}' ({ex})")
                eq(E._signin_refused(ex), refused, f"threads, signed in as {user}: read again without the sign-in")
        eq(E.login_options("https://www.threads.com/t/GONEcode123"), {}, "threads: no sign-in chosen, none sent")
        need(E.site_info("https://threads.net/t/abc").login, "threads is a sign-in site")
        for link, want in (("https://www.threads.com/@a.b_c/post/DhQ3MK2geds", "Threads"),
                           ("https://threads.net/t/DhQ3MK2geds?xmt=1", "Threads"),
                           ("https://www.threads.com/@netflix", "Generic")):
            eq(reader_of(link), want, f"reader for {link}")
        eq(E.classify_link("https://www.threads.com/@a.b_c/post/DhQ3MK2geds"), "video", "kind of a threads post")

        # hentaila's page data (every value a place in one list), and a list of pieces' length
        flat = [{"media": 1, "embeds": 6}, {"id": 2, "title": 3, "episodes": 4}, 1230, " Some Show", [5], {"number": 6},
                {"SUB": 7}, [8], {"server": 9, "url": 10}, "VIP", "https://cdn.example.net/play/" + "ab" * 16]
        flat[5] = {"number": 11}
        flat.append(3)
        got = X._devalue(flat)
        eq(got["media"], {"id": 1230, "title": " Some Show", "episodes": [{"number": 3}]}, "hentaila page data")
        eq(got["embeds"]["SUB"][0]["url"], "https://cdn.example.net/play/" + "ab" * 16, "hentaila player link")
        eq(X._devalue([{"a": -1, "b": 1}, ["Date", "2026-12-23T00:00:00Z"]]), {"a": None, "b": "2026-12-23T00:00:00Z"},
           "hentaila page data: nothing there, and a date")
        eq(X._extinf_total("#EXTM3U\n#EXTINF:10.01,\na.ts\n#EXTINF: 9.5,\nb.ts\n#EXT-X-ENDLIST"), 19.51,
           "length of a list of pieces")
        eq(X._extinf_total("#EXTM3U\n"), None, "a list without pieces has no length")
        eq(X._extinf_total(None), None, "no list has no length")

    # a video streamed in pieces, its page silent about the length: the lists are asked, smallest picture first
    old, asked = M.probe_stream, []
    try:
        lengths = {"https://x/240.m3u8": 0, "https://x/480.m3u8": 437.77}
        M.probe_stream = lambda url, headers=None: asked.append(url) or {"duration": lengths.get(url, 99)}
        info = {"formats": [{"url": "https://x/1080.m3u8", "protocol": "m3u8_native", "height": 1080},
                            {"url": "https://x/480.m3u8", "protocol": "m3u8_native", "height": 480},
                            {"url": "https://x/240.m3u8", "protocol": "m3u8", "height": 240},
                            {"url": "https://x/sound.m3u8", "protocol": "m3u8_native", "vcodec": "none"},
                            {"url": "https://x/file.mp4", "protocol": "https", "height": 144}]}
        eq(M.pieces_length(info), 437.77, "length from the list of pieces")
        eq(asked, ["https://x/240.m3u8", "https://x/480.m3u8"], "which lists were asked")
        del asked[:]
        lengths["https://x/480.m3u8"] = 0
        eq(M.pieces_length(info), 0, "no list says the length (a live stream)")
        eq(len(asked), 2, "two tries at most")
        eq(M.pieces_length({"formats": [{"url": "https://x/file.mp4", "protocol": "https", "height": 144}]}), 0,
           "nothing streamed in pieces")
        eq(M.pieces_length({}), 0, "no formats at all")
    finally:
        M.probe_stream = old


def main():
    workdir = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.environ.get("TEMP", "."), "ytd_units")
    r = C.Results(workdir, "units")
    r.case("links", links)
    r.case("times", times)
    r.case("keys", keys, workdir)
    r.case("names", names)
    r.case("chapters", chapters)
    r.case("subtitles", subtitles)
    r.case("errors", errors)
    r.case("settings", settings)
    r.case("spotify", spotify)
    r.case("review fixes", review_fixes, workdir)
    r.case("js on demand", js_on_demand)
    r.case("site sign-ins", site_signins, workdir)
    r.case("own readers", own_readers)
    r.case("deno download", deno_download, workdir)
    r.finish()


if __name__ == "__main__":
    main()
