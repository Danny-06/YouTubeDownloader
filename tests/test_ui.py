r"""The real window, kept hidden, driven through the UI's own code (see ytdown/uitest.py for the scenarios).

  .venv\Scripts\python.exe tests\test_ui.py WORKDIR
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common as C  # noqa: E402,F401  (memory guard, UTF-8 output)

from ytdown import uitest  # noqa: E402

if __name__ == "__main__":
    workdir = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.environ.get("TEMP", "."), "ytd_ui")
    ok = uitest.run(workdir)
    sys.stdout.flush()
    os._exit(0 if ok else 1)
