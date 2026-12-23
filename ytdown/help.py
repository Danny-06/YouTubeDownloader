"""In-app guide (Help > How to use) so the exe explains itself without the README."""

import tkinter as tk
import tkinter.font as tkfont

import customtkinter as ctk

from . import engine as E
from . import theme as T
from .widgets import button, center_on, prepare_dialog, show_dialog

# {X}: X's name as the app shows it (Twitter with View > Twitter bird and name for X posts)
GUIDE = [
    ("Getting started", [
        "Paste a YouTube link in the box at the top and press Add (or Enter). A video, a playlist, a channel, or "
        "several links at once all work. Paste adds whatever is on the clipboard.",
        "Each video gets a card in the queue. Change what you like on the card, then press Download all.",
        "The small tile at the top left of a card's picture shows where the video is from: YouTube, {X}, "
        "Instagram, TikTok, SoundCloud, Spotify and the other sites below. View > Twitter bird and name for X posts "
        "shows the blue bird, and says Twitter in the app, instead of the X.",
    ]),
    ("Other sites", [
        "Links from TikTok, Facebook, Threads, SoundCloud, Twitch (videos and clips), Dailymotion, Niconico, Iwara, "
        "Pornhub, XVideos, XNXX, xHamster, RedTube, YouPorn, SpankBang, Eporner, TNAFlix, Txxx, Rule34Video and "
        "PeekVids work like YouTube's, and so do most other video sites (whatever yt-dlp knows).",
        "A channel, a user's page, a SoundCloud set or a Twitch videos page opens the playlist window, as a "
        "YouTube playlist does.",
        "SoundCloud has only sound: its cards are always Audio only.",
        "TikTok, Facebook, SoundCloud, Spotify and Other sites have their own defaults (the site at the top of the "
        "Defaults panel). Sites that have neither chapters nor subtitles show neither button.",
        "Some videos are shown only to signed-in people (TikTok, Facebook, Threads, Twitch subscribers, Niconico, Iwara): "
        "File > Sign-ins uses your browser's sign-ins for those sites too.",
    ]),
    ("Spotify", [
        "Paste a Spotify track, album, playlist or artist link (open.spotify.com/…, or a spotify: link). An album, "
        "a playlist or an artist (their popular tracks) opens the playlist window.",
        "Spotify's own sound is copy-protected, so the app finds the same recording on YouTube: an upload with the "
        "track's title and artist, about as long, and not a cover, live, remix, sped-up or instrumental version "
        "unless the track is one. Its card says what Spotify calls it.",
        "The file's tags (title, artist, album, track number, year) and cover come from Spotify; the YouTube upload "
        "it was taken from, and the Spotify link, are in its comment. Right-click > Open in browser shows the track.",
        "Spotify's defaults start as Audio only. Video + audio takes the YouTube video of the song.",
    ]),
    ("{X} and Instagram", [
        "Paste the link of a post (x.com/…/status/…, twitter.com, instagram.com/p/… or /reel/…). A post with "
        "several videos gets a card for each. Photos aren't downloaded, only videos.",
        "Posts have no title, so the name is the account's name and the first words of the text.",
        "Their cards have no Chapters or Subtitles buttons: these sites have neither. Cut, the formats, audio only "
        "and the thumbnail work as for YouTube.",
        "{X} GIFs are short videos without sound: their cards are always Video only.",
        "Instagram shows most posts, and {X} some, only to people who are signed in. In File > Sign-ins, choose "
        "the browser you're signed in with (Firefox works best: Chrome and Edge lock their "
        "sign-ins), or a cookies.txt file. They're never used for YouTube. Cards that couldn't load try again "
        "when you change it.",
    ]),
    ("Stream links (m3u8)", [
        "A video player's HLS playlist (a link ending in .m3u8, which the browser's developer tools show in the "
        "Network tab) can be pasted like any link. File > Add stream link (m3u8)… also takes a name, a key, an IV "
        "and a Referer; right-click a stream's card > Stream key and Referer… changes them later.",
        "Encrypted streams (AES-128) say where their key is. When the site doesn't give it out, enter the key you "
        "have: 32 hex digits, or choose a .key file (16 bytes). The IV is only needed when the playlist has none.",
        "Some sites only send their streams to their own page: put that page's address as Referer.",
        "Streams with DRM (Widevine, FairPlay, PlayReady) can't be downloaded. The key and Referer are kept with the "
        "card in the queue file and in exported queues.",
    ]),
    ("Each video's settings", [
        "Name: type the file name. Problems are shown under it while you type (characters Windows doesn't "
        "allow, reserved names like CON, the same name as another video, or a file already in the save folder). "
        "Before downloading you can let the app fix them or rename them yourself.",
        "Mode: Video + audio, Video only (no sound), Audio only, or Chapters only: nothing is downloaded, only the "
        "video's chapter list is saved, in the format chosen on the card: a YouTube-style list (0:00 Intro), a CUE "
        "sheet, Matroska XML or OGM for MKVToolNix, FFmpeg metadata, WebVTT or JSON.",
        "Chapters (the button next to Cut, coloured when chapters are saved) opens a menu: the video's chapters in "
        "the file, so players can jump between them (VLC: Playback > Chapter), and/or also a chapters file next to "
        "it with the same name, in any of the formats above. "
        "With a cut, only the chapters in it are kept, timed from the cut's start. The card says how many chapters a "
        "video has; WAV can't hold them, but can have a chapters file (a CUE sheet suits it).",
        "Subtitles (the button left of Chapters, showing the languages it takes) opens a window with the video's "
        "languages: tick the ones you want, in the video as tracks the player can switch on (MP4, MKV, WebM), and/or "
        "as files next to it (name.es.srt), in SRT, WebVTT or ASS. Audio gets files only. Only subtitles the creator "
        "uploaded are offered: YouTube's automatic ones are never downloaded. In the defaults, tick your preferred "
        "languages: new videos that have them get them ticked. With a cut, the subtitles are cut too.",
        "Quality: only the resolutions the video really has, named like the sites do: an upright reel or short of "
        "720x1280 is 720p. Instagram reels come in 1080p (newer ones), 720p, 480p or 360p; the defaults for "
        "Instagram and {X} list those. Format: MP4 · H.264 plays everywhere; MKV and "
        "WebM keep the highest quality. For audio: MP3, M4A, Opus, WAV or FLAC.",
        "When a video has its quality only in H.264 (Instagram, {X}, some YouTube videos) and WebM is chosen, it's "
        "converted: to AV1 on the graphics card when it has an AV1 encoder (NVIDIA RTX 40 and newer), which takes "
        "seconds, else to VP9 on the processor. Exact cuts are re-encoded on the graphics card too when it can.",
        "Cover (audio only): the video thumbnail as cover art, so players like VLC show a picture. 16:9 cuts off black "
        "bars, Square also crops to the middle, and Original keeps YouTube's picture as it is.",
        "Thumbnail: click the picture on a card (or right-click the card) to choose your own image instead of YouTube's. "
        "It's put in the file, for video as well as audio; WebM and WAV can't hold one. For audio it's also under "
        "Cover, as Custom image.",
        "Save video info in the file: writes the title, the video's link, the original title, and the channel's "
        "name, @handle, link and ID into the file's tags. They are also in its comment, which most players show.",
        "Audio: for videos with dubbed tracks, the language to keep.",
        "The Defaults panel on the right is used for new videos. YouTube, {X}, Instagram, TikTok, Facebook, "
        "SoundCloud and Spotify each have their own, and Other sites have one set together: choose at its top. "
        "Apply to … videos in queue copies them onto those cards.",
    ]),
    ("Playlists", [
        "A playlist opens a window where you tick the videos you want. Filter by title, or show only available "
        "or only unavailable videos.",
        "Private, deleted and members-only videos can't be downloaded. Copy link (or right-click a row) copies "
        "a video's link; Copy unavailable links copies all of them.",
    ]),
    ("Cutting the start and end", [
        "Press ✂ Cut on a card. Drag the two handles on the timeline, or type exact times (1:02:15.250).",
        "Play shows the video with sound from the playhead and stops at the end marker (from the marker on, it "
        "plays past it); Play the start plays from the cut's start to its end; Play the end plays the last few "
        "seconds before its end. The loop button (L) repeats: after the end marker, it plays again from the start "
        "marker, over and over.",
        "Zoom with the mouse wheel (down to single frames), Shift+wheel scrolls, Shift+drag moves a handle "
        "finely. Trim silence finds where the sound begins and ends.",
        "Exact starts on the exact frame but re-encodes the video (slow for long videos). Fast doesn't "
        "re-encode, so it's quick, but the video starts at the keyframe before your start.",
    ]),
    ("Downloading", [
        "Download all runs the queue one video at a time. Cancel stops; Retry continues where it stopped (it "
        "starts over when the card's quality, mode or format was changed meanwhile, or when it was stopped while "
        "being processed).",
        "Download on a card (or Download now when you right-click it) downloads just that video, without the "
        "rest of the queue. While other videos are downloading it goes next (right-click: Download next).",
        "The icons on a card's picture show what's saved: film and note (video with sound), film (no sound), a "
        "note (audio only), or a list (chapters only).",
        "There's a pause of 5 to 10 seconds between downloads, and playlist videos are only read when they're "
        "downloaded or cut: asking YouTube too much makes it want a sign-in. Until then their card offers the common "
        "qualities, and takes the closest one the video has.",
        "Files are never overwritten. Finished cards have Open and Show in folder.",
        "The chain button on a card copies the link of the video, also after it was downloaded. Right-click a "
        "card for Copy link, Copy title, Copy channel and Open in browser.",
        "Change… under Save to picks the folder.",
        "Closing the app keeps the videos still to download, with their names, settings and cuts. The next time, "
        "they're shown without asking YouTube again; only videos whose info wasn't read yet are loaded, a few at once.",
        "File > New private window (Ctrl+Shift+N) opens a second window whose videos and settings are not kept: it "
        "starts empty and saves nothing, and closing it deletes its partly downloaded files. Finished downloads stay "
        "in the save folder.",
        "Queue > Export queue… saves the videos still to download, with their names, settings, cuts and the save "
        "folder, in a file (named with today's date). Queue > Import queue… adds them back, in any window, also a "
        "private one, so a private window's queue can be downloaded later.",
    ]),
    ("Keyboard", [
        "Ctrl+Enter: download all  ·  Ctrl+Shift+N: private window  ·  Ctrl+D: dark mode  ·  Alt+F / Q / V / H: open a menu  ·  F1: this guide",
        "In a name box: Ctrl+Z undo  ·  Ctrl+Y redo",
        "In the cut window: Space play/pause  ·  L loop  ·  ←/→ one frame (Shift 1 s, Ctrl 10 s)  ·  I / O mark start / end at the playhead  "
        "·  Home / End  ·  + / − zoom",
    ]),
    ("When downloads stop working", [
        "YouTube changes often, and yt-dlp (the part that talks to YouTube) is updated to keep up. Use "
        "Help > Update yt-dlp. It's a separate file named yt-dlp next to the app, so you can also replace it "
        "with the newest 'yt-dlp' (platform-independent) file from github.com/yt-dlp/yt-dlp/releases.",
        "\"Sign in to confirm you're not a bot\" means YouTube is limiting this computer for a while, "
        "usually after many requests. That site's videos wait by themselves then (the other sites' go on); wait a "
        "while before going on. Other sites can be limiting too, and the card says which. Videos that couldn't be "
        "read because of it, or while the internet was down, say Not loaded: use Retry on the card, or Retry failed "
        "in the Queue menu.",
        "When YouTube holds back a video's formats, the app reads it again and solves YouTube's JavaScript checks with "
        "the QuickJS built into it. Help > Download deno gets deno, which does the same about three times as quick "
        "(or put deno.exe from deno.com next to the app); the same window updates or removes it.",
    ]),
    ("Where things are kept", [
        "Settings: %APPDATA%\\YouTubeDownloader\\settings.json (Help > Open settings folder).",
        "yt-dlp: the file yt-dlp next to the app (Help > Open app folder).",
    ]),
]


class GuideText(ctk.CTkFrame):
    """The guide as one text block: scrolling moves drawn text, not dozens of label widgets."""
    STEP = 70  # px per wheel notch, as in the queue

    def __init__(self, parent):
        super().__init__(parent, fg_color="transparent")
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        self.scale = self._get_widget_scaling()
        self.fonts = []  # kept: Tk drops a font once nothing holds it
        self.text = tk.Text(self, wrap="word", bd=0, highlightthickness=0, cursor="arrow", padx=0, pady=0,
                            insertwidth=0, width=1, height=1, font=self._font(12))
        self.text.grid(row=0, column=0, sticky="nsew")
        self.bar = ctk.CTkScrollbar(self, command=self.text.yview, button_color=T.FIELD_HOVER,
                                    button_hover_color=T.BORDER_STRONG, fg_color="transparent")
        self.bar.grid(row=0, column=1, sticky="ns", padx=(8, 0))
        self.text.configure(yscrollcommand=self.bar.set)
        px = self.px
        self.text.tag_config("title", font=self._font(18, "bold"), spacing3=px(8))
        self.text.tag_config("head", font=self._font(14, "bold"), spacing1=px(18), spacing3=px(6))
        self.text.tag_config("p", spacing2=px(2), spacing3=px(10))
        self.text.insert("end", "How to use YouTube Downloader\n", "title")
        x = E.site_name("x")
        for title, paragraphs in GUIDE:
            self.text.insert("end", title.replace("{X}", x) + "\n", "head")
            for p in paragraphs:
                self.text.insert("end", p.replace("{X}", x) + "\n", "p")
        self.text.delete("end-1c")
        self.text.configure(state="disabled")
        self.paint()
        self.text.bind("<MouseWheel>", self.wheel)
        self.text.bind("<Configure>", lambda e: self._follow_scaling(), add="+")

    def px(self, n):
        return round(n * self.scale)

    def _font(self, size, weight="normal"):
        f = tkfont.Font(family=T.FAMILY, size=-self.px(size), weight=weight)
        f._size = size  # (the size in points before scaling, for _follow_scaling)
        self.fonts.append(f)
        return f

    def _follow_scaling(self):
        """Moved to a screen with other display scaling: the text is drawn at the new size, as the window is."""
        scale = self._get_widget_scaling()
        if abs(scale - self.scale) < 1e-6:
            return
        self.scale = scale
        for f in self.fonts:
            f.configure(size=-self.px(f._size))
        px = self.px
        self.text.tag_config("title", spacing3=px(8))
        self.text.tag_config("head", spacing1=px(18), spacing3=px(6))
        self.text.tag_config("p", spacing2=px(2), spacing3=px(10))

    def paint(self):
        self.text.configure(bg=T.pick(T.BG), fg=T.pick(T.TEXT), selectbackground=T.pick(T.ACCENT),
                            selectforeground="#ffffff", inactiveselectbackground=T.pick(T.ACCENT))
        self.text.tag_config("head", foreground=T.pick(T.ACCENT_TEXT))

    def _set_appearance_mode(self, mode_string):
        super()._set_appearance_mode(mode_string)
        if hasattr(self, "text"):
            self.paint()

    def move(self, amount):
        self.text.yview_scroll(round(amount), "pixels")

    def wheel(self, event):
        self.move(-event.delta / 120 * self.px(self.STEP))
        return "break"

    def page(self, direction):
        self.move(direction * self.text.winfo_height() * 0.9)


class GuideWindow(ctk.CTkToplevel):
    def __init__(self, parent):
        super().__init__(parent, fg_color=T.BG)
        prepare_dialog(self, parent, "How to use")
        self.minsize(560, 420)
        center_on(self, parent, 720, 680)
        box = self.guide = GuideText(self)
        box.pack(fill="both", expand=True, padx=(18, 6), pady=(14, 0))
        row = ctk.CTkFrame(self, fg_color="transparent")
        row.pack(fill="x", padx=18, pady=14)
        button(row, "Close", self.close, kind="primary", width=90).pack(side="right")
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.bind("<Escape>", lambda e: self.close())
        for key, action in {"<Up>": lambda: box.move(-box.px(box.STEP)), "<Down>": lambda: box.move(box.px(box.STEP)),
                            "<Prior>": lambda: box.page(-1), "<Next>": lambda: box.page(1),
                            "<Home>": lambda: box.text.yview_moveto(0),
                            "<End>": lambda: box.text.yview_moveto(1)}.items():
            # on the text too, where these keys would move its (hidden) cursor instead
            self.bind(key, lambda e, act=action: act() if e.widget is not box.text else None)
            box.text.bind(key, lambda e, act=action: [act(), "break"][1])
        show_dialog(self)

    def close(self):
        self.grab_release()
        self.destroy()


__all__ = ["GuideWindow", "GUIDE"]
