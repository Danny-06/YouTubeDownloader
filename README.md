# YouTube Downloader

A Windows app built on [yt-dlp](https://github.com/yt-dlp/yt-dlp). `dist\YouTubeDownloader.exe` has ffmpeg and QuickJS built in. yt-dlp is the separate file `dist\yt-dlp` next to it, so it can be updated or replaced without rebuilding. Copy both files anywhere; nothing else needs installing. If `yt-dlp` is missing, the exe offers to download it.

## Using it

- **Add links:** paste a video, playlist or channel link (several at once works) and press Add or Enter.
- **Playlists** open a picker window: tick the videos you want, filter by title, Select all / none. Private, deleted and other unavailable videos are counted in the header and listed greyed out. Show *All / Available / Can't download*; each unavailable row has *Copy link* (right-click any row for Copy link / Copy title / Copy channel / Open in browser), and *Copy N unavailable links* copies them all, one per line. A link to a video inside a playlist asks: *Just this video* or *Choose from playlist*.
- **Queue:** every video gets a card, numbered with its place in the queue (*12 / 459*) and with an icon for what's saved (video with sound, video without sound, audio only), where you can set its own:
  - file name
  - mode: Video + audio / Video only (no audio) / Audio only
  - quality: only the resolutions that video actually has
  - format:
    - video: MP4 · H.264 (plays everywhere, up to 1080p), MP4 · Best, MKV · Best, WebM · VP9/AV1
    - audio: MP3, M4A, Opus, WAV, FLAC
  - audio language, for videos with dubbed tracks
  - cover art for audio, so players like VLC show a picture: the video thumbnail with black bars cut off (16:9), also cropped to a square, the original thumbnail as it is, or none. WAV can't hold one.
  - your own image as the thumbnail: click the card's picture, or right-click the card (for audio, also *Custom image…* in the cover list). It's saved in the file, in MP4 and MKV videos and in every audio type except WAV; WebM can't hold one. JPG, PNG, WebP, AVIF, BMP, GIF and TIFF work; it isn't cropped, and only made smaller when it's over 2000 px.
  - video info in the file's tags (*Save video info in the file*, on by default, in the Defaults panel): title, artist, date and description, plus `VIDEO_URL`, `ORIGINAL_TITLE`, `CHANNEL`, `CHANNEL_HANDLE` (@name), `CHANNEL_ID` and `CHANNEL_URL`. The same six are also written as text in the comment, which is where a WAV has them (it can't hold custom tags).
  - **Cut** (✂): a window to choose where the video starts and ends:
    - frame preview and **Play** with sound, streamed from YouTube without downloading (through a small local relay that asks YouTube for chunks, because YouTube slows down plain streaming) (if a video can't be streamed, a small one, up to 120 MB, is downloaded for the preview; bigger ones get no preview); volume slider (click the speaker to mute). If data runs out it shows *Loading…* and carries on by itself; *Play* stops at the end marker (from the marker on it plays past it); the loop button (L) plays the cut from start marker to end marker over and over; *Play the start* plays the cut from its start to its end, *Play the end* its last few seconds
    - a timeline with YouTube's preview images and the audio waveform (silence shows as a flat line)
    - zoom with the mouse wheel down to single frames, so hour-long videos stay precise; Shift+wheel scrolls, Shift+drag moves a handle finely
    - exact time boxes (`1:02:15.250`), ←/→ steps a frame (Shift 1 s, Ctrl 10 s), I / O (*Mark start* / *Mark end*) set start / end at the playhead
    - *Trim silence* finds where the sound starts and ends
    - *Exact* re-encodes for a frame-exact start; *Fast* skips re-encoding but starts at the previous keyframe. Audio cuts are always exact.
    - only the kept part ends up in the file; the whole video is downloaded first, then cut
- **Other sites:** TikTok, Facebook, Threads, SoundCloud, Twitch (videos and clips), Dailymotion, Niconico, Iwara, Pornhub, XVideos, XNXX, xHamster, RedTube, YouPorn, SpankBang, Eporner, TNAFlix, Txxx, Rule34Video and PeekVids each get their own tile on the card (`ytdown/sites.py`), their own reading lane, and the playlist picker for channel / user / set links; most other sites yt-dlp knows work too, as *Other sites*. SoundCloud cards are Audio only; sites without chapters or subtitles show neither button. TikTok, Facebook, SoundCloud, Spotify and Other sites have their own defaults. *File > Sign-ins* is used for X, Instagram, TikTok, Facebook, Twitch, Niconico and Iwara (never YouTube). Where yt-dlp's extractor is broken the app has its own (`ytdown/extractors.py`: Rule34Video after its 2026-10 redesign, PeekVids / PlayVids; and six sites yt-dlp doesn't know: Threads (posts; File > Sign-ins for private accounts; a post with several videos opens the playlist picker), hentai-moon.com, which it read as its advert, and hentaila.com, hentaimama.io, watchhentai.net and aki-h.com, whose series pages open the playlist picker), SpankBang's page is asked again as another browser when its bot check refuses one (HTTP 403), and its titles come from the link; adult sites' formats get the page as Referer (RedTube's stream pieces answer 410 without it). Dailymotion needs `curl_cffi` (browser impersonation), which the build installs.
- **Spotify:** track, album, playlist and artist links (`open.spotify.com/…` or `spotify:…`; albums, playlists and artists open the playlist picker). Spotify's audio is DRM-protected, so each track is downloaded from YouTube: the app reads the track from Spotify's public embed page (no account), searches YouTube Music first (the labels' own songs, with credited artists, album and length: a song by the track's artist within 10 s is taken, one on the track's album first; idea from [Downtify](https://github.com/henriquesebastiao/downtify), own code), then YouTube, and takes the upload whose title holds the track's title, that names the artist (in the title or as the channel), lasts within 30 s of it, and isn't another cut (cover, live, remix, sped up, instrumental…) unless the track is one (`ytdown/spotify.py`, an approach taken from reading [Sunnify](https://github.com/sunnypatell/sunnify-spotify-downloader), no code copied). The file gets Spotify's title, artists, album, track number, date and cover; `SPOTIFY_URL` and the YouTube source are in its tags and comment.
- **Stream links (m3u8):** an HLS playlist link can be pasted like any link. *File > Add stream link (m3u8)…* also takes a name, the AES-128 key (hex, or a `.key` file) for an encrypted stream whose key URL doesn't give it out, an IV, and a Referer for sites that only serve their streams to their own page; right-click a stream card > *Stream key and Referer…* changes them. They go to yt-dlp's generic extractor (`hls_key`, `http_headers`) and are kept with the card in `queue.json` and exported queues. DRM streams (Widevine, FairPlay, PlayReady) stay refused.
- **Defaults** (right panel) apply to newly added videos; *Apply to all in queue* copies them onto every card.
- **Download all** runs the queue one by one. Cancelled downloads resume on Retry. Finished cards get Open / Show in folder. The chain button copies a video's link whatever its status; right-click a card for *Copy link* / *Copy title* / *Copy channel* / *Open in browser*.
- **File names are checked as you type:** characters Windows doesn't allow, reserved names (CON, NUL…), a trailing dot or space, names that are too long, the same name as another video in the queue, or a file already in the save folder. The card says what will happen (for example *will be saved as 'name (2).mp4'*). Before downloading, a window lists every name that will change: *Fix and download* or *Let me rename them*, which shows only those videos until each name is fine. Files are never overwritten. Ctrl+Z / Ctrl+Y undo and redo changes in the name box (also an automatic fix).
- **Activity** (bottom) logs what happened, color-coded. Copy puts the log on the clipboard. Drag the grip above it to make it taller.
- **Closing** with videos still to download warns first and keeps them (names, settings, cuts, partial downloads) in `%APPDATA%\YouTubeDownloader\queue.json`. The next time they're shown without any request to YouTube; only videos whose info was never read are loaded (a few at once), stopping at YouTube's bot check. The queue is also saved every few seconds, in case of a crash or shutdown.
- **Private window** (File > New private window, Ctrl+Shift+N, or `YouTubeDownloader.exe --private`): starts empty and saves nothing, neither its videos nor its settings; closing it deletes its partly downloaded files. Finished downloads stay in the save folder.
- **Help > How to use** (F1) explains all of this inside the app.
- Settings (defaults, folder, theme) are saved in `%APPDATA%\YouTubeDownloader\settings.json`.

## When downloads start failing

YouTube changes often. Use **Help > Update yt-dlp**: it downloads the newest release from GitHub, checks it against the release's SHA-256 list, and switches to it on restart. Or replace the `yt-dlp` file next to the exe with the newest `yt-dlp` (platform-independent) file from the [releases page](https://github.com/yt-dlp/yt-dlp/releases).

The app reads YouTube without a JavaScript runtime first (quicker, and normally the same qualities). When YouTube holds a video's formats back, it reads it again and solves YouTube's JavaScript checks with [QuickJS-ng](https://github.com/quickjs-ng/quickjs), built into the exe (`get_quickjs.py` pins its version and SHA-256), or with [deno](https://deno.com) when there is one, which is about three times as quick. **Help > Download deno** downloads deno from its official GitHub releases (about 45 MB), checks it against the release's SHA-256 and puts `deno.exe` next to the exe; the same window updates or removes it. A `deno.exe` put there by hand works the same.

"Sign in to confirm you're not a bot" means YouTube is limiting this computer for a while, not that the video is gone. Videos hit by it while loading are marked *Not loaded* instead of *Unavailable* and can be loaded again with Retry. During a download run the queue stops and keeps the rest waiting.

To avoid it, the app asks YouTube as little as possible: each video is read once (and reused for the cutter and the download, for two hours), with reads starting 2-4 s apart and at most 3 going at once on each site (every listed site has its own; a Spotify track waits in YouTube's for its search and read); playlist videos are only read when they're downloaded or cut; and there are 5-10 s between downloads. yt-dlp's documented limit without an account is about 300 videos per hour.

## Files

- `ytdl_app.py`: entry point; `--selftest URL OUTDIR` runs the download engine without a window and writes `selftest.txt`; `--selftest-ui OUTDIR` runs the window test
- `ytdown/engine.py`: everything yt-dlp: link types, playlist/video info, option building, downloading, cover art and cutting steps
- `ytdown/sites.py`: the listed sites (hosts, tiles, what each has: sound only, sign-ins, chapters, qualities, own defaults)
- `ytdown/extractors.py`: the app's own extractors for sites whose yt-dlp one is broken (in every YoutubeDL via `engine.new_ydl`)
- `ytdown/spotify.py`: Spotify's embed pages and the YouTube matching
- `ytdown/names.py`: file name rules (valid on Windows, unique in the queue and the folder)
- `ytdown/cutter.py`: the cut window (preview, timeline, waveform, handles)
- `ytdown/media.py`: preview streams, frames, storyboards, waveform and playback (ffmpeg + Windows audio)
- `ytdown/ui.py`: main window, queue cards, defaults panel, activity log
- `ytdown/playlist.py`: playlist picker window (canvas list that draws only the visible rows)
- `ytdown/queue_view.py`: the queue, drawn on one canvas (only visible cards are drawn)
- `ytdown/ytdlp_loader.py`: loads the external `yt-dlp` file, updates it, first-run download
- `ytdown/help.py`: the in-app guide
- `ytdown/procs.py`: the app's child processes (its ffmpeg is stopped when the window closes)
- `ytdown/testkit.py`, `ytdown/uitest.py`: test server, test media and the window test (in the exe for `--selftest-ui`)
- `tests`: the test suites (see Tests)
- `make_ytdlp_deps.py`: lists the standard-library modules yt-dlp needs so the exe includes them (run by build.bat)
- `ytdown/widgets.py`: themed menus, dropdowns, pills, dialogs, thumbnail loader
- `ytdown/theme.py`: colors (light/dark pairs) and fonts
- `icon.ico` / `icon.png`: app icon, drawn by `make_icon.py`
- `build.bat`: builds `dist\YouTubeDownloader.exe` with PyInstaller and downloads `dist\yt-dlp`

Run from source: `.venv\Scripts\python.exe ytdl_app.py`

## Tests

Run with the app's own venv (it has yt-dlp and ffmpeg); each writes its results to `WORKDIR\<suite>.txt` and exits
with code 1 when anything failed. Nothing goes to YouTube except `test_exe.py --live`: the downloads come from a local
test web server that serves made-up videos (`ytdown/testkit.py`) and can misbehave on purpose.

- `tests\test_units.py WORKDIR`: links, names, times, keys, chapters, subtitles, errors and settings, with odd inputs (seconds)
- `tests\test_fuzz.py WORKDIR [--rounds N] [--seed N]`: random text into every parser, and broken `queue.json` /
  `settings.json` files and rows: nothing crashes, names stay valid, readable videos are kept (seconds)
- `tests\test_local.py WORKDIR [--quick] [--cpu]`: every mode, format, quality, cover style, chapters format,
  subtitles choice and cut, downloaded for real and checked with ffmpeg; `--cpu` repeats the re-encodes with the
  graphics card encoders hidden (about 5 minutes)
- `tests\test_robust.py WORKDIR [net,cancel,folders]`: dropped connections, 429/403/404/500, garbage, slow and wrong
  sizes, a failing subtitle language or thumbnail, encrypted HLS (key withheld / given / wrong, Referer); cancelling
  at every step; missing, read-only, deep and odd save folders, a folder deleted mid-download, taken names (about 10
  minutes)
- `tests\test_ui.py WORKDIR`: the real window, kept hidden (`ytdown/uitest.py`): damaged saved files, 500 cards
  (longest freeze), names and cuts kept between runs, downloads, a failure and Retry, closing while processing, every
  dialog (about 2 minutes). The exe runs the same with `YouTubeDownloader.exe --selftest-ui OUTDIR`.
- `tests\live_reads.py [LINKS.json]`: reads one real link per site from `tests\live_links.json` (uses the internet,
  no downloads); the Android app runs the same file.
- `tests\test_exe.py WORKDIR [EXE] [--live] [--x URL] [--ig URL]`: the built exe: the window test, two copies at once,
  unpacked files deleted while it runs, yt-dlp missing or damaged, a pending yt-dlp update; `--live` adds the real
  YouTube self-test and public HLS test streams (about 10 minutes)

Not covered: a disk that fills up mid-download (would need an admin-made virtual disk).
