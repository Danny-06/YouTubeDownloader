@echo off
rem Builds dist\YouTubeDownloader.exe (one file, ffmpeg and QuickJS included) and puts the latest official yt-dlp
rem release next to it as dist\yt-dlp. yt-dlp is not inside the exe: replace that file (or use
rem Help > Update yt-dlp in the app) to update it without rebuilding.
setlocal
cd /d "%~dp0"

if not exist .venv\Scripts\python.exe (
    python -m venv .venv || goto :fail
)
rem curl-cffi: browser impersonation, which Dailymotion and some other sites need (yt-dlp pins the versions it takes)
.venv\Scripts\python.exe -m pip install --upgrade "yt-dlp[default,curl-cffi]" imageio-ffmpeg pyinstaller customtkinter pillow || goto :fail

if not exist build mkdir build
rem the exe must contain every module yt-dlp uses, but not yt-dlp itself
.venv\Scripts\python.exe make_ytdlp_deps.py || goto :fail
for /f "delims=" %%F in ('.venv\Scripts\python.exe -c "import imageio_ffmpeg;print(imageio_ffmpeg.get_ffmpeg_exe())"') do copy /y "%%F" build\ffmpeg.exe >nul || goto :fail
rem QuickJS-ng (pinned version and SHA-256): solves YouTube's JavaScript checks when there's no deno
.venv\Scripts\python.exe get_quickjs.py || goto :fail

rem unpacked into %LOCALAPPDATA%\YouTubeDownloader\runtime, not %TEMP%: temp cleaners (Storage Sense, cleanup
rem tools) empty %TEMP% while the app runs, which takes ffmpeg and the HTTPS certificates away from it
rem ytdown\opening_window.py runs PyInstaller with the small "Opening..." window shown while the exe unpacks itself
.venv\Scripts\python.exe ytdown\opening_window.py --title "YouTube Downloader" --icon icon.png --theme ytdown.theme ^
    --settings "%%APPDATA%%/YouTubeDownloader/settings.json:dark" -- ^
    --noconfirm --clean --onefile --windowed ^
    --name YouTubeDownloader ^
    --runtime-tmpdir "%%LOCALAPPDATA%%\YouTubeDownloader\runtime" ^
    --add-binary "build\ffmpeg.exe;." ^
    --add-binary "build\qjs.exe;." ^
    --icon icon.ico ^
    --add-data "icon.ico;." ^
    --add-data "icon.png;." ^
    --collect-data yt_dlp_ejs ^
    --collect-data customtkinter ^
    --exclude-module imageio_ffmpeg ^
    --exclude-module yt_dlp ^
    ytdl_app.py || goto :fail

rem the official platform-independent yt-dlp release (checked against its SHA-256 list)
.venv\Scripts\python.exe -c "from ytdown import ytdlp_loader as L; L.download(r'dist\yt-dlp'); print('yt-dlp', L.latest_version())" || goto :fail

echo.
echo Built: %~dp0dist\YouTubeDownloader.exe  (keep dist\yt-dlp next to it)
exit /b 0

:fail
echo Build failed.
exit /b 1
