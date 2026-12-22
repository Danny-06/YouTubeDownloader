"""Reads real links with the app's core, one site after another (no downloads; uses the internet).

    .venv\\Scripts\\python.exe tests\\live_reads.py [LINKS.json]      (default: tests\\live_links.json)

LINKS.json is {site: [link, link…]}: for each site the first link that reads counts. On the phone the same file runs
inside the app (docs/ANDROID_PLAN.md, "Test runs from the PC"). Links go away over the years: new ones come from
yt-dlp's own test lists (each extractor's _TESTS)."""
import json
import os
import sys
import time

here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(here))  # (on the phone the app's own copy of ytdown is found anyway)
from ytdown import engine as E  # noqa: E402

links = json.load(open(sys.argv[1] if len(sys.argv) > 1 else os.path.join(here, "live_links.json"), encoding="utf-8"))
ok = 0
for site, urls in links.items():
    rows = []
    for url in urls:
        t = time.time()
        try:
            if E.classify_link(url) == "playlist":
                pl = E.fetch_playlist(url)
                rows.append(f"OK   {site:12} {time.time() - t:5.1f}s list {pl.title[:40]!r}: {len(pl.entries)} entries")
            else:
                info = E.fetch_video(url)
                rows.append(f"OK   {site:12} {time.time() - t:5.1f}s {info.title[:40]!r} {info.duration or 0:.0f}s, "
                            f"best {max(info.heights or [0])}p")
            break
        except Exception as ex:
            rows.append(f"fail {site:12} {time.time() - t:5.1f}s {url}: {E.clean_error(ex)[:110]}")
    ok += rows[-1].startswith("OK")
    print("\n".join(rows), flush=True)
print(f"{ok}/{len(links)} sites read")
