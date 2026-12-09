"""Shared pieces of the test suites: memory guard, results, test media, a local web server that can misbehave on
purpose, a probe of finished files, and made-up video info that points at the local server (so the whole download
path runs without YouTube).

Run every suite with the app's own venv:  .venv\\Scripts\\python.exe tests\\<suite>.py WORKDIR
"""

import ctypes
import http.server
import json
import os
import re
import shutil
import socketserver
import subprocess
import sys
import threading
import time
import traceback
from ctypes import wintypes

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

# memory guard (python-safe-scripts): the whole process tree stays under the cap, no orphans when the run ends
_GUARD = r"E:\Claude\.claude\skills\python-safe-scripts\scripts"
if os.path.isdir(_GUARD) and not os.environ.get("YTD_TEST_NO_GUARD"):
    sys.path.insert(0, _GUARD)
    try:
        import memguard

        memguard.limit(max_mb=int(os.environ.get("YTD_TEST_MB", "4000")),
                       max_seconds=int(os.environ.get("YTD_TEST_SECONDS", "3600")))
    except Exception as ex:  # (a guard that can't be set must not stop the tests)
        print(f"(memory guard not set: {ex})")

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except (AttributeError, ValueError):
    pass

from ytdown.testkit import *  # noqa: E402,F401,F403
from ytdown.testkit import Fail, need  # noqa: E402,F401


class Results:
    """Runs named cases, prints PASS/FAIL as they go, writes WORKDIR/<name>.txt; exit code 1 when any failed."""

    def __init__(self, workdir, name):
        self.workdir, self.name = workdir, name
        os.makedirs(workdir, exist_ok=True)
        self.path = os.path.join(workdir, f"{name}.txt")
        if os.path.exists(self.path):
            os.remove(self.path)  # a crashed run must not leave old results that look current
        self.rows, self.failed = [], 0
        self.started = time.time()

    def case(self, label, fn, *args, **kw):
        t = time.time()
        try:
            out = fn(*args, **kw)
            row = f"PASS {label}" + (f"  ({out})" if isinstance(out, str) and out else "")
        except Exception as ex:
            self.failed += 1
            detail = str(ex) if isinstance(ex, Fail) else "".join(traceback.format_exception(ex)).strip()
            row = f"FAIL {label}: {detail}"
        row += f"  [{time.time() - t:.1f}s]"
        self.rows.append(row)
        print(row, flush=True)
        return row.startswith("PASS")

    def finish(self):
        summary = f"{len(self.rows) - self.failed}/{len(self.rows)} passed in {time.time() - self.started:.0f}s"
        with open(self.path, "w", encoding="utf-8") as f:
            f.write("\n".join(self.rows + [summary]) + "\n")
        print(summary, flush=True)
        sys.stdout.flush()
        os._exit(1 if self.failed else 0)


