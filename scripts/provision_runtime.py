"""Install the TeX Live that the offline installer ships. Usage: provision_runtime.py DIR [scheme]"""

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))
from latexjournaleditor.texenv import provision

last = [0.0]


def show(msg, frac):
    if time.time() - last[0] > 5 or frac < 0:
        last[0] = time.time()
        print(f"{frac * 100:5.1f}% {msg}" if frac >= 0 else f"       {msg}", flush=True)


d = provision.install(sys.argv[2] if len(sys.argv) > 2 else "publishing", Path(sys.argv[1]).resolve(), progress=show, keep_repository=True)
print("OK", d)
