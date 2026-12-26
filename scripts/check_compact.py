"""Which files do the installed classes and packages load that are not installed? Used to tune COMPACT_EXTRAS."""
import re
import sys
from collections import defaultdict

from latexjournaleditor.texenv.detect import detect
from latexjournaleditor.texenv.index import Index
from latexjournaleditor.texenv.packages import REPOSITORY, PackageManager
from latexjournaleditor.texenv.provision import COMPACT_EXTRAS

d = detect("private")
ix = Index(REPOSITORY)
ix.refresh()
have = PackageManager(d).installed()
need = defaultdict(set)
for p in COMPACT_EXTRAS:
    if p not in have:
        print("not installed:", p, "(not a package)" if p not in ix.db else "")
        continue
    for f in ix.db[p].files:
        if f.endswith((".cls", ".sty")) and (q := d.find(f.rsplit("/", 1)[-1])):
            t = re.sub(r"(?<!\\)%.*", "", q.read_text("latin-1"))
            for m in re.finditer(r"\\(?:RequirePackage|usepackage)(?:WithOptions)?\s*(?:\[[^\]]*\])?\s*\{([^{}#\\]+)\}", t):
                for n in m[1].split(","):
                    n = n.strip()
                    if n and not d.find(n + ".sty"):
                        need[ix.provider(n + ".sty") or f"? {n}"].add(q.name)
for k, v in sorted(need.items(), key=lambda x: -len(x[1])):
    print(f"{k:24}{ix.db[k].size >> 10 if k in ix.db else 0:6} KB  {', '.join(sorted(v)[:6])}")
if "--install" in sys.argv:
    PackageManager(d).install([k for k in need if k in ix.db and ix.db[k].size < 3 << 20], on_line=print)
