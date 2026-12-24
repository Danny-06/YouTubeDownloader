# YouTube Downloader for Android: analysis and plan

Written 2026-12-21. Step 0 (the trial) is built: see "Step 0 results" under Steps.

## 1. Is it possible?

Yes. Apps like Seal and YTDLnis already run yt-dlp on Android phones. The question is how much of *this* app can come along.

How the desktop app's ~13,700 lines split up:

| Part | Files | Lines | On Android |
|---|---|---|---|
| Download core | engine, spotify, sites, extractors, playlist, subtitles, queue_store, names, ytdlp_loader | ~4,700 | **Kept as is** (Python, no window code). Small changes: file paths, file-name rules, ffmpeg/JS paths |
| Window (Tk) | ui, widgets, queue_view, cutter, help, logins | ~6,100 | **Rewritten** as Android screens. The logic behind them (what a card shows, name checks, cut times) carries over |
| Windows-only | screen_moves, resize_freeze, selfrepair, media (Windows audio), uitest | ~2,400 | **Dropped** or replaced by Android parts (Media3 player for previews) |
| Tests | tests/test_units, test_fuzz, test_robust | | The core's tests keep running on the PC unchanged |

So the tested core (link reading, the 20 sites, Spotify + YouTube Music matching, retries, the per-site lanes against bot checks) is reused. The screens are new.

### What is harder on a phone

1. **YouTube's JavaScript check.** yt-dlp needs a JavaScript runtime for full YouTube support (since 2025.11). On Windows that's deno.exe. Deno has no maintained Android build, but **QuickJS** (which yt-dlp supports with `--js-runtimes quickjs`) is a small C program that builds for Android. Seal users hit "No supported JavaScript runtime could be found" this year, so this has to be solved from day one. Step 0 proves it.
2. **Running ffmpeg and QuickJS.** Android 10+ won't run programs from the app's own data folder. They must ship inside the APK as "native libraries" (`libffmpeg.so`, `libqjs.so`), which Android unpacks to a folder where running them is allowed. This is what Seal and youtubedl-android do.
3. **Dailymotion.** It needs curl_cffi (browser impersonation), which has no Android build. Dailymotion may simply not work in the first versions.
4. **Background time.** Android 15 gives a download service at most 6 hours per day in the background (`dataSync` type). That's plenty for normal use. Past it, the queue pauses with a notice and goes on the next time the app is opened.
5. **Google Play won't take it.** Play forbids YouTube downloaders, and the adult sites make it worse. It ships as an APK from the GitHub releases, installed by hand. Google's developer verification for installed-by-hand apps (2026) is handled by a free "limited distribution" account (up to 20 devices) or the phone's "advanced flow" switch.
6. **The repo is private.** An in-app "new version" check needs either public releases or a separate public releases repo.

## 2. How it's built

- **Screens:** Kotlin + Jetpack Compose, drawn with the desktop app's own colours and shapes (`ytdown/theme.py`), dark and light. No colours taken from the wallpaper: it should look like the desktop app.
- **Core:** the existing Python package through **Chaquopy** (Python 3.13/3.14 inside the app, open source). Kotlin calls `engine` functions; progress comes back through a callback.
- **yt-dlp:** the same separate `yt-dlp` zip as on Windows, kept in the app's files and loaded by `ytdlp_loader`. *Update yt-dlp* downloads a new one without updating the app, as today.
- **ffmpeg + QuickJS:** own arm64 builds shipped as native libraries.
- **Downloads** run in a foreground service with a notification (progress, Cancel). The queue is saved in the same `queue.json` format.
- **Where files go:** first into the app's cache (ffmpeg needs real paths), then moved into `Download/YouTubeDownloader` (video) or `Music/YouTubeDownloader` (audio) through MediaStore, so no storage permission is needed and they show up in the gallery and music apps. A custom folder can be picked.
- **Previews in the cutter:** Media3 (ExoPlayer) plays the stream directly; storyboard images from yt-dlp as today.
- **Sign-ins:** the site opens in an in-app browser, the user signs in, and the app takes the cookies from it (simpler than on Windows).
- **Size:** about 45 MB (Python ~15, ffmpeg ~20, yt-dlp 3, QuickJS 1), phones with 64-bit ARM only.

Why not the youtubedl-android library (what Seal uses)? It gives yt-dlp + ffmpeg ready-made, but the app's own logic would have to be rewritten in Kotlin: Spotify matching, the site rules, the read cache, the bot-check lanes. Chaquopy keeps that code and its tests.

## 3. Design

The phone app looks like the desktop app (user's choice, 2026-12-21): the same colours (`ytdown/theme.py`, dark and light), the same words, the same icons, the same parts. Only the arrangement changes, because a phone is one narrow column.

- **Pictures:** `android_design/board_1.png` to `board_7.png` (22 screens).
- **Source:** `android_design/index.html`. Open it in a browser: `?s=queue` shows one screen alone at 360 x 800, `?b=2` shows one board.

It is drawn at real phone size: 360 x 800 dp, the most common Android screen, in Roboto (Android's font, and the desktop app's too). Every screen was rendered and looked at, so nothing is cut off at that size. Two earlier tries were dropped: one used Android's stock look with tabs, the other squeezed the desktop window into small frames.

### Where each part of the window goes

| Desktop | Phone |
|---|---|
| Menu bar (File, Queue, View, Help) | The ⋮ menu in the top bar: one list with the entries a phone needs. Left out: Exit, the folder entries (the save folder is on the Defaults screen), Clear finished and Remove all (above the cards), Activity log (the bottom bar) |
| File > New private window | **Private mode**, a switch in the menu, because a phone app has one window. Proposal: while it is on, the queue starts empty and nothing is kept; the normal queue comes back when it is switched off |
| Link row: field, Paste, Add | The same row under the top bar |
| "Queue", the count, Clear finished, Remove all | The same line above the cards |
| Queue card | Thumbnail (site tile, mode icons), title in two lines, channel and length, status pill. Below: one line with what will be saved ("Video + audio · 1080p · MP4 · H.264") and the card's buttons as icons (Download, Retry, Open, Show in folder, with the desktop's own icons) |
| The card's dropdowns, file name, Subtitles, Chapters, Cut, link and trash buttons | The **video sheet**: tap a card and it slides up from below |
| Right-click menu | Long press on a card: a sheet with the same entries, plus Remove (the phone's card has no trash button). Also behind the ⋮ in the video sheet |
| Defaults panel (right side) | The **Defaults** screen, behind the Defaults button in the top bar |
| Summary line, Download all, Cancel | The bottom bar, always on screen |
| Activity log | Pull the bottom bar up, or tap Activity |
| Choose videos, Cut the start and end | Full screens with the same parts |
| Subtitles window, Chapters menu | Sheets from below. Chapters stays open until Done, because it holds two choices |
| File names window (before downloading) | A sheet with the same three answers: Fix and download, Let me rename them, Cancel |
| The bar while renaming | The same bar above the cards; each card shows its name box with the desktop's line under it |
| Sign-ins window | Its own screen, working differently (see "Only on the phone") |
| Add stream link (m3u8) | A full screen with the same five fields; the hints sit under the fields |
| How to use, About | A scrolling page; a small window |
| Dropdown lists | The same short lists, opening under their box |

### Details

- **Modes** are written out as on the desktop cards: Video + audio, Video only, Audio only, Chapters only, as a two-by-two switch. The desktop's Defaults panel shortens them (Video, No audio, Audio, Chapters) because it is narrow. The phone has room for the full names, so the video sheet and Defaults both use them.
- **Card buttons are icons** (user's choice, 2026-12-21). Worded buttons beside the full mode name would need a card about 48 dp taller, so fewer cards would fit. The video sheet keeps a worded Download.
- **Sizes:** fields, dropdowns, list rows, menu entries and the main buttons are 48 dp tall. The card's own row (what will be saved + its buttons) is 40 dp. Titles are 15 sp, other text 13-14 sp, small notes 12 sp.
- **While downloading** the card's bottom line shows the desktop's progress text ("Video · 96.2 MB of 228 MB · 6.3 MB/s · 0:21 left") over the 4 dp bar, and the pill shows the percentage. Download all reads "Downloading…" and Cancel lights up.
- **Errors** show on the card in the desktop's words (two lines at most), with Retry.
- **A long summary** ("1 done · 1 downloading · 1 ready · 1 cancelled") wraps to a second line.
- **A long format** ("Video + audio · 1080p · WebM · VP9/AV1") is cut with "…" on the card; the video sheet shows it in full.

### Only on the phone

- **Sharing** from the YouTube, Spotify or TikTok app adds the link to the queue, as pasting it would, and opens the app. The empty queue says so.
- **A notification** while downloading, with progress and Cancel. Android draws it, so the picture is only roughly right.
- **Long press** takes the place of the right-click.
- **Sign-ins per site.** A phone has no browser whose sign-ins the app could read. So each site (Instagram, X, TikTok, Facebook, Twitch, Niconico, Iwara) has its own Sign in button: the site's page opens inside the app and the app keeps that sign-in. A cookies.txt file can still be chosen.
- **The guide's words** change where the phone differs: tap instead of click, long press instead of right-click, Menu instead of File / Queue / View / Help, no keyboard section.

### Not drawn yet

The tablet layout (from 600 dp wide: the desktop's two columns), how the main screen shows that Private mode is on, the Update yt-dlp window, and queue export / import (Android's own file picker).

## 4. Steps

| Step | What | Done when |
|---|---|---|
| 0. Trial (1-2 sessions) | Bare app: Chaquopy + yt-dlp zip + QuickJS + ffmpeg, one YouTube video at 1080p and one MP3 from Spotify on a real phone | Both files play; formats aren't missing (QuickJS works); APK size and start-up time measured |
| 1. Core | Share from other apps, queue, download service with notification, MediaStore saving, Defaults screen, saved queue | Share a link from YouTube → file in Download; survives closing the app |
| 2. Full features | The video sheet, playlist picker, Spotify albums/playlists, all 20 sites (Dailymotion if curl_cffi can be done), subtitles, covers and tags | The desktop's link list in tests/test_units passes on the phone |
| 3. Cutter | Media3 player, storyboard timeline, handles, Exact/Fast | A cut file starts and ends where chosen |
| 4. Polish | Sign-ins, Update yt-dlp, How to use, About, tablet layout, light mode | — |
| 5. Release | Signed APK on GitHub releases, version check | Installs on the user's phone and updates itself |

### Step 0 results (2026-12-21, Xiaomi 14T Pro, Android 16)

The trial app is in `android/` (Kotlin + Compose screen, Chaquopy 17.2 with Python 3.13, the shared `ytdown/` core copied in at build time, the same `dist/yt-dlp` zip). Debug APK 69 MB.

- **Start:** screen up in 0.8 s; Python + core + yt-dlp ready 1.2-1.7 s after launch.
- **QuickJS:** QuickJS-ng 0.18.0's static Linux build runs on Android as it is (no own build needed). YouTube lists every quality (2160p down), so the JavaScript checks are solved.
- **ffmpeg:** youtubedl-android's ffmpeg 7.1.1 (Maven Central). Its library zip holds file links (unpacked as links, not text files) and needs five libraries it doesn't carry: `libc++_shared.so` (from the NDK) and four from youtubedl-android's Python package (`libandroid-posix-semaphore`, `libandroid-support`, `libcrypto.so.3`, `libexpat.so.1`), which the build takes out into `ffmpeg-extra.zip`.
- **Downloads:** YouTube 1080p H.264 + AAC, 84.5 MB at 17.6 MB/s, 22 s from tap to file in `Download/YouTubeDownloader`. Spotify track → MP3 with cover, 28 s, in `Music/YouTubeDownloader`.
- **Slow part:** reading a YouTube link takes 15-16 s (PC: about 3 s). 8.6 s is QuickJS solving the check, 3.75 s the core's own pauses between requests. yt-dlp's preprocessed-player cache is off for QuickJS (`_ENABLE_PREPROCESSED_PLAYER_CACHE`).
- **Without QuickJS** (2026-12-22, phone unlocked; 3 videos read both ways): the same qualities every time (2160p music video, 2160p film, 240p "Me at the zoo"), 1-8 fewer formats, 3.0-3.9 s instead of 14.7 s. A 1080p download without it: 84.5 MB in 10.3 s with the read, up to 36.8 MB/s, no slowdown. The PC needs no runtime either (yt-dlp only looks for Deno by default and the PC has none). So the core (Windows and Android) now reads YouTube without a JavaScript runtime and reads again with one (deno, or QuickJS on the phone) only when YouTube held formats back (`engine._read_now`, 2026-12-22); QuickJS stays in the app (2.5 MB) for that. After the change on the phone: reads 3.1-3.8 s with every quality and QuickJS never looked for; 1080p download 9.7 s with the read. Not tested: age-restricted, members-only and signed-in videos.
- **Screen off:** with the phone locked, Android cut the app's network a few seconds in (every read failed with "No address associated with hostname"). Step 1's download service with a notification is required, not optional.
- **Test runs from the PC** (step 0's trial screen, replaced in step 1): `--es trial "video|<link>;mp3|<link>;…"`.

### Step 1 results (2026-12-22, same phone)

The app has its real screens now (Compose, the design's sizes and the desktop's colours and words): the link row, the queue cards (thumbnail with site and stream badges, pill, format line, Download / Retry, Play and Folder when done, Remove in the card's menu), the bottom bar with the summary, Activity, Download all (n) and Cancel, and the Defaults screen (site, modes, quality and formats, "Save video info in the file", Apply to … videos in queue). Remove, Remove all and Cancel ask the desktop's questions.

- **Shared code:** the queue is the desktop's: `ytdown/item.py` (Item, trim_link, fit_site, pick_quality, moved out of the window so no Tk is needed) and `queue_store.py` are copied into the app. `android/app/src/main/python/phone.py` does what the window does around the cards (add links, read on 6 threads, per-site defaults in `files/data/settings.json`, the queue in `files/data/queue.json`, download, progress and processing words); Kotlin polls `state(version)` every 300 ms and redraws only when it changed.
- **Download service:** a foreground service (`dataSync`) downloads the queue one by one into the app's cache, then `Saver` puts the file in `Download/YouTubeDownloader` (video) or `Music/YouTubeDownloader` (audio) through MediaStore. Its notification shows the title, the progress line and has Cancel. Android 15+ allows such a service 6 hours a day (`onTimeout`: the rest waits, the Activity says so).
- **Tested on the phone:** share a link with text around it → card with thumbnail, channel, length and format; Download all; app left (Home) and the screen locked mid-download: the 10-minute 4K Big Buck Bunny (1.48 GB) went on at 8-20 MB/s, merged and saved; the notification followed it and went away. App killed mid-download (force-stop) and opened again: the queue came back, the card "Stopped when the app was closed. Continues where it stopped.", and Retry finished it. Defaults: 720p + Apply changed the card's line; the download was 720p (171 MB). Spotify track → MP3 in Music. A name already there gets Android's "(1)". Play opens Android's "Open with" list.
- **Not done yet:** playlists (a card says "later version"), the video sheet, the cutter, sign-ins, the Folder button opens the Downloads app (no folder view for Music). The notification permission is asked at the first download (Android 13+); downloads run without it too, only the notification is hidden.
- **Swiping the app away from Recents** (2026-12-22, default battery settings, not on Android's whitelist): a 12-hour video at 720p went on downloading in the same process (1.0 → 2.5 GB over a minute after the swipe). No battery hint is shown for now; one could be shown only when a download really was stopped.
- **Test runs from the PC:** share a link: `adb shell am start -a android.intent.action.SEND -t text/plain --es android.intent.extra.TEXT "'<link>'" -n app.ytdown/.MainActivity`; `--ez download_all true` starts Download all; screenshots with `adb exec-out screencap -p`; log with `adb logcat -s ytdown`. Unlock the phone first.

### Step 2 so far (2026-12-22, same phone)

- **Back** never leaves the app (main screen); on Defaults it goes back to the queue. Dropdown lists are as wide as their field.
- **Video sheet:** tapping a card opens it (`Sheet.kt`): thumbnail, title, channel · length · "subtitles in N languages" · "N chapters", the file name with its ending, the mode switch (only the modes the video allows), the card's dropdowns two per row, Subtitles and Chapters rows with their labels, and Remove / Copy link / Download (Retry, Queued, Done when it can't). A card that's downloading or done shows why it can't change. The open sheet reloads when its card changes.
- **Subtitles page** (the desktop's Subtitles window): in the file / as files, format SRT/WebVTT/ASS, the video's languages (or preferred languages before it's read), None / Cancel / Done. **Chapters page**: in the file or not, and no file or one of the chapters formats.
- **Shared code:** what a card offers (EDITABLE, controls_for, chapters and subtitles labels and choices, where_text) moved from `queue_view.py` and `subtitles.py` into `ytdown/item.py`, so the phone uses the desktop's rules; `phone.sheet`, `set_choice`, `set_filename`, `subtitles_state`, `set_subtitles`, `chapters_state`, `set_chapters`.
- **Files next to the video:** subtitle files and a chapters file are saved in `Download/YouTubeDownloader` beside it, named after the video as Android saved it ("Name (2).mp4" → "Name (2).en.srt", "Name (2).cue", whose FILE line names "Name (2).mp4"); the card says "+ 2 files". Subtitles that couldn't be had: "⚠ without EN subtitles (see Activity)", as on the desktop.
- **Tested on the phone:** TEDx talk (5 subtitle languages, 9 chapters): English in the file + CUE file at 720p → mov_text English track and 9 chapters in the MP4, CUE beside it; English as an SRT file; 480p chosen in the sheet gave 854x480. "Me at the zoo": Audio only switched the dropdowns to Quality / Audio format / Cover and the name to .mp3; Copy link; Remove asked the desktop's question. The first download with English in the file had no subtitle track and no reason shown (notes weren't shown yet); the two after it had them.
- **Playlists** (`Picker.kt`, phone.py `read_playlist`, `playlist`, `add_entries`, `drop_playlist`, `answer_playlist_question`): a playlist link shows "Reading playlist…" under the link box, then Choose videos opens (the desktop's window: title, channel · n videos, "n can't be downloaded (…)" with Copy its link, Filter by title…, All / Available / Can't download, Select all / none on what's shown, rows with tick, numbered thumbnail, length · channel, Private / Unavailable pills with a copy-link button, "n of m available videos selected", Cancel / Add n videos). A video link with a list in it asks "This video is part of a playlist" (Just this video / Choose from playlist / Cancel). A link that reads as a list (channel, album) opens the picker. The state carries `reading`, `ask` and `picker`, so a shared link works the same as a pasted one, and a list read while the phone was locked opens when it's unlocked.
- **Tested on the phone:** a 30-video YouTube playlist (one unreadable entry: the tabs showed it), filter "Medic" + Select all → Add 4 videos → 4 ready cards; the playlist question both ways; a Spotify album (Daft Punk, 14 tracks with covers) → one track added → MP3 9.3 MB; a TF2 video from the list: HTTP 403 at 3 % once, Retry downloaded it (164.5 MB). Thumbnails pushed out of the picture cache by a long list load again (they didn't before).
- **The desktop's tests on the phone** (2026-12-22): `phone.run_test` runs a script adb put in the app's `files/tests` (a debug build only lets `adb shell run-as app.ytdown` write there), output in `<script>.out`. tests/test_units.py: 10/12 groups pass, **links (52 links)** among them; the other two need the desktop's window (`ui`) and the Windows deno download, which the app doesn't carry. Test helpers the app lacks (`ytdown/testkit.py`, `procs.py`) go in `files/tests/ytdown/`.
- **Real sites** (`tests/live_reads.py` with `tests/live_links.json`, one link per site, links taken from yt-dlp's own test lists): phone and PC read the same **24 of 26**: YouTube (video and playlist), Spotify (track, album, playlist), X, Instagram, TikTok, Facebook, SoundCloud, Twitch, Dailymotion, Niconico, Iwara and the adult sites. SpankBang answered every request with HTTP 403 (its bot check refuses this network, the front page too) and Rule34Video's DDoS guard served a certificate without a name, on both. Both errors now get plain words (before: SpankBang "isn't on SpankBang anymore", Rule34Video raw SSL text); unit cases added.
- **Run them:** `adb push <file> //data/local/tmp/`, then `adb shell "run-as app.ytdown mkdir -p files/tests && run-as app.ytdown cp /data/local/tmp/<file> files/tests/"`, then `adb shell "am start -n app.ytdown/.MainActivity --es test_script live_reads.py --es test_args '[\"/data/data/app.ytdown/files/tests/live_links.json\"]'"` and read `run-as app.ytdown cat files/tests/live_reads.py.out` (ends with `DONE <code>`).
- **Long press on a card** (phone.py `press_menu`, `set_thumb`; `PressSheet` in Sheet.kt): the desktop's right-click menu as a sheet: Download now / Download next (while another downloads it goes before the rest, pill "Next", as the desktop's download_now; a card's Download button does the same now), Copy link / title / channel, Choose custom thumbnail… (Android's photo picker; the picture is copied to `files/data/thumbs` and checked by the core) and Use <site>'s thumbnail, Open in browser, Remove. Tested on the phone: three TF2 videos downloaded in the pressed order (2/4, then 4/4 pressed "next" first, then 3/4); the photo picker opens and Back leaves the card as it was; a broken file is refused with the desktop's words; a test picture shows on the card and is the MP4's cover; "Title copied" in Activity. Not tried: Open in browser (would open another app on the phone), choosing one of the user's own photos. Note for tests: `input swipe x y x y 900` isn't seen as a long press on this phone; `input motionevent DOWN x y`, a second's wait, `UP x y` is.
- **Step 2 is done** except what's listed for later (sign-ins, the cutter, Update yt-dlp: steps 3-4).

### Step 3: the cutter (2026-12-22, same phone)

- **How it's built:** the video sheet has a Cut row (Off, or the cut's length, as the desktop card's Cut button). It opens `Cut.kt`, the desktop's Cut window at phone size (design screen "cut"): preview, transport (to start, frame back, Play/Pause, frame forward, to end, loop), the timeline (overview with the view box, ruler, filmstrip, waveform, removed parts shaded, two handles with their times, playhead), Zoom Whole video / Around start / Around end, Start and End fields with Mark and Play, Result, Exact / Fast, Trim silence, Reset, the precision help text, and Remove cut / Cancel / Save cut. The rules are cutter.py's (MIN_CUT, snapping to frames, typed times, the end kept when the start moves past it, play up to the end marker, "Play" under End = the last 4 s).
- **Python side** (phone.py `cut_open`, `cut_state`, `cut_peaks`, `cut_tile`, `cut_find_sound`, `cut_typed`, `cut_save`, `cut_close`): the desktop's `media.py` now ships in the app (`fetch_source`, the range relay, `AudioTrack` for the waveform and Trim silence, keyframes through ffmpeg). Its Windows sound output isn't used: picture and sound play in Media3 ExoPlayer from the relay's `127.0.0.1` links (YouTube's separate video and audio streams merged). Plain http is allowed for 127.0.0.1 only (`res/xml/network_security_config.xml`).
- **Filmstrip:** YouTube's storyboard sheets are WebP, which the app's Pillow can't open: Python downloads the sheet and says which tile to cut out; Android decodes it (`MainActivity.tileBitmap`). Other sites: keyframes through ffmpeg as JPEGs. Files in `cache/tiles/<card>`, deleted when the cutter closes.
- **Tested on the phone** (Big Buck Bunny 60fps, 10:35): loads in a few seconds with waveform and filmstrip; typed Start 1:00 / End 1:20; Play under Start plays at normal speed and stops at 1:20.000; Around start zooms to 0:55-1:05; dragging the start handle snaps to frames (1:00.867); Mark sets the end at the playhead; Trim silence (0.067 s / 0.227 s); Save → Cut row "0:19", reopening shows the saved times; Remove cut → Off; Back closes the cutter and leaves the sheet. **Downloaded with the cut (Exact): 19.13 s, 1147 frames at 60 fps; its first frame matches the source at 1:00.87 (not 1:00.0), the last at 1:19.97.** Not tried on the phone: Fast, an audio-only cut, a site without storyboards (keyframe tiles: tested on the PC), a video whose preview can't load.
- Note for tests (step 3): adb key events switch the app to keyboard focus; an Enter sent with no text field focused presses the focused button (the cutter's X). Tap the field first and check the keyboard is up.

### Step 4 so far: sign-ins (2026-12-22, same phone)

- **How it's built:** Menu (⋮) > Sign-ins… (design screen "signins"): Instagram, X, TikTok, Facebook, Twitch and Niconico, each with Sign in / Signed in + Sign out; "Or use a cookies.txt file exported from a browser" with Choose… (Remove once chosen); the account-limit note. Sign in opens the site's own sign-in page in the app (`Signins.kt`, a WebView: header "Sign in to <site>", "Sign in on the page, then tap Done.", Done). Closing the page (Done, the arrow or Back) hands the cookies of the site's addresses (Android's CookieManager) to phone.py `signin_save`: kept as `files/data/signins/<site>.txt` (Netscape cookies.txt) only when the site's sign-in cookie is there (yt-dlp's own checks: Instagram `sessionid`, X `auth_token`, TikTok `sid_tt`/`sessionid`, Facebook `c_user`, Twitch `auth-token`, Niconico `user_session`), else "Not signed in to <site>: nothing was kept." Sign out deletes the file and the page's own cookies and stored data.
- **Core:** `engine.site_logins` (site key → cookies.txt) is used for that site only, before the shared `logins` file; YouTube never. `engine.SIGNINS_MENU` is "Menu > Sign-ins" on the phone, so the core's messages point there; a refused or expired phone sign-in says to sign out and in again. The desktop is unchanged (it never sets either). Unit group "site sign-ins".
- **Iwara is left out:** yt-dlp signs in to Iwara with a user name and password (its token API), never with cookies, so neither a page here nor the desktop's browser sign-ins help it.
- **X's page was empty at first:** the web view defaulted to "as tall as its content", which makes the page's `100vh` 0; X's sign-in is laid out on it and slid out of sight. The view now fills its space (`MATCH_PARENT`). Found by reading the page over Chrome's debugging protocol (debug builds turn web debugging on; `adb forward tcp:9333 localabstract:webview_devtools_remote_<pid>`).
- **Tested:** on the PC, made-up cookies: only the site's own addresses kept, yt-dlp reads the file and sees `auth_token`, kept across a restart, Sign out, a cookies.txt file chosen / refused / removed. On the phone: the screen, the "nothing was kept" note, and all six sign-in pages load their forms (each first asks about cookies on its own). Not tested yet: a real sign-in (the user's to do) and a download that needs it.
- **Google / Apple buttons:** tried by the user on X's page: Google refuses to sign in inside an app's page (its rule), so X never signed in (only X's visitor cookies were there: no `auth_token` / `twid`). The Sign-ins screen now says to use the site's own password or a cookies.txt file.
- **Menu > Twitter bird and name for X posts** (the desktop's View option, asked by the user 2026-12-22): Twitter's white bird on its blue on X cards (the desktop's Font Awesome path), "Twitter" in the texts (`engine.twitter_name`), saved as `x_bird` in settings.json; the menu item has a tick and stays open. Tested on the phone with an X post.
- **Site badges** are drawn as the desktop draws them (`widgets.site_badge`: YouTube's play button, the X, Instagram's camera on its gradient, the other listed sites' colour and mark from sites.py; none for sites not listed).
- **Menu > Update yt-dlp…** (the desktop's Help item, same words and steps): checks GitHub, "Update yt-dlp?" (Not now / Update), downloads the release checked against its SHA-256 list (`ytdlp_loader.download`, now shipped in the app) as `files/yt-dlp-updated.zip.new`, then "Restart to finish" (Later / Restart now). Restart now stops a running download as Cancel does, saves the queue and starts the app in a new process. At start `ytd_android.pick_ytdlp` takes the finished download and uses it or the app's own `yt-dlp.zip`, whichever is newer; an update the app has caught up with is deleted, so an app update never goes back to an older yt-dlp. The item is greyed while videos download or a check runs. Tested: PC checks (made-up versions, a broken download, a real release download), and on the phone with the app's own yt-dlp swapped for 2026.12.06: question, download, restart (new process, queue kept), "up to date" with 2026.12.12; with the app's own put back, the updated copy was removed at the next start.
- **The menu** now follows the design's order: Sign-ins… | Retry failed, Clear finished | Dark mode, Twitter bird and name for X posts | How to use, Update yt-dlp…, About (lines between the groups). Not built from the design's menu: Add stream link, Private mode, Apply defaults to all, Export / Import queue.
- **How to use** (`phone.GUIDE`, a screen with Back): the desktop's guide rewritten for what the phone has (Share, tap a card, long press, Menu, Sign-ins, the cutter's buttons, Download/ and Music/ folders, the notification, Activity); the desktop-only parts (keyboard, stream links, private windows, export, deno, graphics-card encoding, name warnings, the pause between downloads) are left out.
- **About**: the desktop's text (app version from Android, yt-dlp version and whether it came with the app or was updated, ffmpeg, QuickJS), "Menu > Update yt-dlp".
- **Light mode** (Menu > Dark mode, the desktop's View > Dark mode, on at first): `C`'s colours are read while drawing and switch between the design's dark and light sets; Material's colour scheme and the status / navigation bar icons follow. Saved as `dark` in settings.json, with a copy in Android's preferences so the first frame has the right colours. Checked in light: queue, card, menu, video sheet, cutter, Defaults, Sign-ins, How to use, Activity, About.
- **Tablet layout:** skipped (user's choice 2026-12-22).
- Also: a 403 from a site the app doesn't list now gets the plain words the listed sites get ("The site refused the request (HTTP 403)…"), seen in the cutter's preview.

### Step 5: release (2026-12-22)

- **The repo is public** (user's choice 2026-12-22), so the app can read its releases. Before that the history was rewritten so every commit uses the GitHub noreply address instead of the user's email (all commit IDs changed; the old history is in the untracked `_backup/history-before-email/all.bundle`).
- **Signing key:** `F:\development\YouTubeDownloader-signing\` (next to the repo, never in it; its README.txt says what's there). PKCS12, alias `ytdown`, RSA 4096, until 2054; certificate SHA-256 `ae697293ec97458f84d5fb5d143de3eced1d68bec09496a48aad29f735fa0f72`. The build reads its `keystore.properties`; without the folder, release builds stay unsigned. **Every release must be signed with it**: if it's lost, the app can't be updated (users would uninstall, losing their data). Keep a copy elsewhere.
- **Version:** the Android app's own, in `app/build.gradle.kts` (versionName 1.0.0, versionCode 1; versionCode +1 each release). The desktop's stays in ytdown/version.py.
- **Menu > Check for app updates…**, and quietly once a day at start: reads the repo's releases, takes the newest `android-v<version>` release with an `.apk` file (drafts and prereleases skipped), offers it ("Update the app?"), downloads it to `files/updates` checked against GitHub's size and SHA-256, asks "Install the update?" and hands it to Android's installer (FileProvider; `REQUEST_INSTALL_PACKAGES`). The first time Android asks to allow installing from this app: the user's switch; the update goes on when they come back. A running download stops as Cancel stops it before installing. The file is deleted at the next start. Debug builds can point the check elsewhere with `files/tests/releases_url`.
- **Tested** (no GitHub release): 7 PC checks of which release is picked; on the phone a debug 1.0.0 found a debug 1.0.1 served from the PC (adb reverse), downloaded and checked it, the user allowed installing and confirmed, it updated with queue, settings and sign-ins kept, the file was cleaned up, and the check then said "up to date".

**Releasing a version** (only when the user says "Release"):
1. Raise `versionName` and `versionCode` in `android/app/build.gradle.kts`; commit.
2. `gradlew assembleRelease` (JAVA_HOME = jdk-17, ANDROID_HOME set), then `apksigner verify --print-certs` must show the SHA-256 above.
3. Copy `app/build/outputs/apk/release/app-release.apk` to `YouTubeDownloader-android-<version>.apk`.
4. `gh release create android-v<version> YouTubeDownloader-android-<version>.apk --latest=false --title "YouTube Downloader for Android <version>" --notes "..."` (`--latest=false` keeps the desktop's release as GitHub's Latest).
5. Phones with the app find it within a day, or at once with Menu > Check for app updates.
6. Later releases update in the app. (1.0.0, 2026-12-22: the user's phone had a test build under the release's id, so it was uninstalled first, which deleted its data; since then test builds are their own app, below.)

**Released:** 1.0.0 on 2026-12-22 (`android-v1.0.0`, APK SHA-256 `fc72d0069029d7a980e3f178401087a5a52cb8e6b0207016b5355be6b352f55b`), installed on the user's phone; About, the update check against GitHub and a download checked there.
1.0.1 on 2026-12-22 (`android-v1.0.1`, APK SHA-256 `c356c866d6b0cdf324e9b6636467ede0e015019fed0e53958f1432ddf110f162`): TNAFlix / EMPFlix links with a language folder (`/es/…`) read by their own reader (the title had a " (1)", no qualities); tried in the test app with the user's link.
1.0.2 on 2026-12-22 (`android-v1.0.2`, APK SHA-256 `8e9e47484a08524ae58c0b2543c14320cc6af69704d0c5970dc42b11800604b5`): an app update or Update yt-dlp downloading shows its progress in a box of its own under the Queue header (what, %, bar, sizes); before, only the Activity log said it. Tried in the test app with a slow fake release (adb reverse + `files/tests/releases_url`). The box shows from the update after this one (the installed version does the downloading).

1.0.10 on 2026-12-24 (`android-v1.0.10`, APK SHA-256 `d0f8cf16d8a5e12cc03a0021bb9f52e231d95a70ad3bc4629651c89798b9a67b`) adds Todo Anime series links and loads episode posters in the picker as rows come into view.

1.0.9 on 2026-12-24 (`android-v1.0.9`, APK SHA-256 `f71ac22ed9f83509390449b07813db83c929995e3447707f417042d15ed5f2af`) adds Todo Anime episode links via MP4Upload and episode posters when available.

1.0.8 on 2026-12-24 (`android-v1.0.8`, APK SHA-256 `0bedb415492af7325d38d09052b3dee15e6a2bc048dac574177c011673835ab7`): an X GIF's shared link (it ends in `/video/1`, and yt-dlp refuses it with "Media #1 is not a video") is read as the post's plain link.

1.0.7 on 2026-12-23 (`android-v1.0.7`, APK SHA-256 `eb2e3bb672861e421a70a82bbb2cf141407c6bc7e2596ff68f68bc272ac0ad83`): the cut screen's preview works again (1.0.3 to 1.0.6 shipped without the two libraries Chaquopy's Pillow needs: pip's `--no-deps` holds for the whole list, so they're named in `build.gradle.kts` now), and a WebM download of a video whose only sound is AAC (Threads, Instagram) converts the sound instead of failing with "Conversion failed!". After changing the pip list, compare the APK's `requirements-common.imy` with the previous release's.

1.0.6 on 2026-12-23 (`android-v1.0.6`, APK SHA-256 `7dd5fdbd7fe7ab03b70d6710d82fe96ad62fc8e859ebdc68acfc8bab2d8c02c1`): Threads share links (`/share/…`, what the Threads app's Share gives) and a video quoted as an attachment under the text (it said "This post has no video").

1.0.5 on 2026-12-23 (`android-v1.0.5`, APK SHA-256 `d9912915bc44c7360803a119da995095affb7f2b1297f5ba2dc995dfb355f601`): Threads posts (the app's own reader, up to 1080p; a post with several videos opens Choose videos) and a Threads row in Sign-ins (its own page; the user's sign-in tried in the test build: posts read with it; a private account's post not tried).

1.0.4 on 2026-12-23 (`android-v1.0.4`, APK SHA-256 `a87f31d805584182f33bcc1f861cf53acd7e9e775316a371049ff813e9104f00`): Check for app updates and Update yt-dlp show a "Checking…" box while GitHub is asked (at least 0.7 s, not on the quiet daily check), and a message when the check fails.

1.0.3 on 2026-12-23 (`android-v1.0.3`, APK SHA-256 `61831ef784f7d88b337fb56f4f814fffd0c8d6f98c53a0fa52e19d7afb46c10e`), tried in the test build on the same phone:

- **Browser impersonation on the phone** (`curl_cffi`, as on Windows): 0.17.1 is the first release with an Android package (Python 3.13, arm64). It asks for cffi 2.1.1, which has none, so the build installs with `--no-deps` and names Chaquopy's `cffi==1.17.1`, `chaquopy-libffi` and `pycparser` itself; that pair loads and works. The APK grows by about 11 MB. SpankBang's bot check (HTTP 403 for most fingerprints, Python's own among them) let the phone through 2-3 times of 8 without it and 8 of 8 with it; `extractors.py` asks again as another browser on a 403.
- **Sites yt-dlp doesn't know** (`extractors.py`, ADDED): hentai-moon.com, hentaila.com, hentaimama.io, watchhentai.net and aki-h.com read on the phone as on the PC; a series link opens Choose videos at once (`engine.classify_link` asks `extractors.kind_of`).
- **Cut screen:** the running times keep their place (every digit as wide as the widest); a video streamed in pieces whose page states no length gets it from the list of pieces.

**Test builds** (`assembleDebug`) are a separate app: id `app.ytdown.debug`, named "YouTube Downloader (test)", version `<version>-test`, debuggable (run-as, `files/tests` hooks). They install beside the release without touching it or its data. Start them with `am start -n app.ytdown.debug/app.ytdown.MainActivity`. They don't run the daily update check (a release installed from there would replace the user's real app).

Testing: the Python core's tests keep running on the PC; the app is tested on the user's phone over USB with adb (no emulator, user's choice 2026-12-21).

## 5. Decisions for the user

1. Which phone (model, Android version)? Sets the lowest Android version (Chaquopy needs Android 7+; Android 8+ suggested).
2. Same repo (an `android/` folder beside the Windows app) or a new repo? Same repo is suggested so both share `ytdown/`.
3. Keep the adult sites in the Android version?
4. Is the cutter needed in the first version, or later?
5. Public releases (for the update check) or keep the repo private?
6. Name and icon: same as on Windows?

Needed on this PC: Android Studio (or just the SDK + an emulator, ~10 GB), and the Android NDK to build ffmpeg and QuickJS.
