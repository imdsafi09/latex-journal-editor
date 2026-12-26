"""Snapshots, crash recovery and comparison.

File contents are stored once per distinct content (compressed, by SHA-256), so a
snapshot of a large project costs only what changed.
"""

from __future__ import annotations

import difflib
import hashlib
import json
import re
import sqlite3
import time
import zlib
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from ..core.fsutil import decode, write_atomic
from .archive import is_artifact
from .model import META, Project

MAX_FILE = 50 << 20


@dataclass
class Snapshot:
    id: int
    time: float
    name: str
    kind: str  # auto | manual | before
    files: int


class History:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.dir = self.root / META
        self.dir.mkdir(exist_ok=True)
        self.db = self.dir / "history.db"
        with self._con() as c:
            c.executescript("""create table if not exists snap(id integer primary key, time real, name text, kind text);
              create table if not exists file(snap integer, path text, sha text, primary key(snap, path)) without rowid;
              create table if not exists blob(sha text primary key, data blob) without rowid;""")

    @contextmanager
    def _con(self):
        c = sqlite3.connect(self.db, timeout=10)
        try:
            with c:
                yield c
        finally:
            c.close()

    def take(self, name: str = "", kind: str = "auto") -> int | None:
        """Save the project. Returns None when nothing changed since the last snapshot."""
        files = {}
        blobs = {}
        for p in Project(self.root).files():
            if is_artifact(p) or p.stat().st_size > MAX_FILE:
                continue
            data = p.read_bytes()
            sha = hashlib.sha256(data).hexdigest()
            files[p.relative_to(self.root).as_posix()] = sha
            blobs[sha] = data
        with self._con() as c:
            last = c.execute("select max(id) from snap").fetchone()[0]
            if last and dict(c.execute("select path, sha from file where snap=?", (last,))) == files and kind != "manual":
                return None
            have = {r[0] for r in c.execute("select sha from blob")}
            c.executemany("insert into blob values(?,?)", [(s, zlib.compress(d, 6)) for s, d in blobs.items() if s not in have])
            i = c.execute("insert into snap(time,name,kind) values(?,?,?)", (time.time(), name, kind)).lastrowid
            c.executemany("insert into file values(?,?,?)", [(i, p, s) for p, s in files.items()])
            return i

    def list(self) -> list[Snapshot]:
        with self._con() as c:
            return [Snapshot(*r) for r in c.execute("select s.id, s.time, s.name, s.kind, count(f.path) from snap s left join file f on f.snap=s.id group by s.id order by s.id desc")]

    def files(self, snap: int) -> dict[str, str]:
        with self._con() as c:
            return dict(c.execute("select path, sha from file where snap=? order by path", (snap,)))

    def read(self, snap: int, path: str) -> bytes | None:
        with self._con() as c:
            r = c.execute("select b.data from file f join blob b on b.sha=f.sha where f.snap=? and f.path=?", (snap, path)).fetchone()
        return zlib.decompress(r[0]) if r else None

    def restore_file(self, snap: int, path: str) -> None:
        data = self.read(snap, path)
        if data is None:
            raise KeyError(path)
        self.take("Before restoring " + path, "before")
        write_atomic(self.root / path, data)

    def restore(self, snap: int) -> list[str]:
        """Bring all files back. The present state is saved first; new files are kept."""
        self.take("Before restoring", "before")
        done = []
        for path, sha in self.files(snap).items():
            p = self.root / path
            if not p.is_file() or hashlib.sha256(p.read_bytes()).hexdigest() != sha:
                write_atomic(p, self.read(snap, path))
                done.append(path)
        return done

    def changes(self, a: int, b: int | None = None) -> list[tuple[str, str]]:
        """(path, added|removed|changed) from snapshot ``a`` to ``b`` or the present state."""
        old = self.files(a)
        if b is not None:
            new = self.files(b)
        else:
            new = {p.relative_to(self.root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in Project(self.root).files() if not is_artifact(p) and p.stat().st_size <= MAX_FILE}
        return sorted([(p, "added") for p in new.keys() - old.keys()] + [(p, "removed") for p in old.keys() - new.keys()] + [(p, "changed") for p in old.keys() & new.keys() if old[p] != new[p]])

    def prune(self, keep_auto: int = 200) -> None:
        with self._con() as c:
            c.execute("delete from snap where kind='auto' and id not in (select id from snap where kind='auto' order by id desc limit ?)", (keep_auto,))
            c.execute("delete from file where snap not in (select id from snap)")
            c.execute("delete from blob where sha not in (select sha from file)")


# -- crash recovery -------------------------------------------------------------
class Recovery:
    """Unsaved editor text, written often and removed after a clean save."""

    def __init__(self, folder: Path):
        self.dir = Path(folder)
        self.dir.mkdir(parents=True, exist_ok=True)

    def _f(self, path: Path) -> Path:
        return self.dir / (hashlib.sha1(str(path).lower().encode()).hexdigest() + ".json")

    def store(self, path: Path, text: str) -> None:
        write_atomic(self._f(path), json.dumps({"path": str(path), "time": time.time(), "text": text}).encode())

    def clear(self, path: Path) -> None:
        self._f(path).unlink(missing_ok=True)

    def pending(self) -> list[tuple[Path, float, str]]:
        """Texts that differ from what is on disk."""
        out = []
        for f in self.dir.glob("*.json"):
            try:
                d = json.loads(f.read_text("utf-8"))
                p = Path(d["path"])
                if p.is_file() and decode(p.read_bytes())[0] == d["text"]:
                    f.unlink()
                    continue
                out.append((p, d["time"], d["text"]))
            except (OSError, ValueError, KeyError):
                continue
        return sorted(out, key=lambda x: -x[1])


# -- comparison -----------------------------------------------------------------
@dataclass
class Hunk:
    """A changed region: ``old`` was at a0:a1 of the first text, ``new`` is at b0:b1 of the second."""

    a0: int
    a1: int
    b0: int
    b1: int
    old: str
    new: str


_TOK = re.compile(r"\\[A-Za-z@]+\*?|\\.|[^\W_]+|\s+|.", re.S)


def word_diff(a: str, b: str) -> list[Hunk]:
    """Word-level changes, found line by line first so that long files stay fast."""
    la, lb = a.splitlines(True), b.splitlines(True)
    oa, ob = [0], [0]
    for x in la:
        oa.append(oa[-1] + len(x))
    for x in lb:
        ob.append(ob[-1] + len(x))
    out: list[Hunk] = []
    for tag, i0, i1, j0, j1 in difflib.SequenceMatcher(None, la, lb, autojunk=False).get_opcodes():
        if tag == "equal":
            continue
        ta, tb = _TOK.findall("".join(la[i0:i1])), _TOK.findall("".join(lb[j0:j1]))
        if len(ta) * len(tb) > 4_000_000 or not ta or not tb:
            out.append(Hunk(oa[i0], oa[i1], ob[j0], ob[j1], "".join(ta), "".join(tb)))
            continue
        pa, pb = [oa[i0]], [ob[j0]]
        for x in ta:
            pa.append(pa[-1] + len(x))
        for x in tb:
            pb.append(pb[-1] + len(x))
        for t2, p0, p1, q0, q1 in difflib.SequenceMatcher(None, ta, tb, autojunk=False).get_opcodes():
            if t2 != "equal":
                h = Hunk(pa[p0], pa[p1], pb[q0], pb[q1], "".join(ta[p0:p1]), "".join(tb[q0:q1]))
                # Join changes separated only by a space: "a b" to "c d" is one change
                if out and a[out[-1].a1 : h.a0].isspace() and a[out[-1].a1 : h.a0] == b[out[-1].b1 : h.b0] and "\n" not in a[out[-1].a1 : h.a0]:
                    q = out[-1]
                    out[-1] = Hunk(q.a0, h.a1, q.b0, h.b1, a[q.a0 : h.a1], b[q.b0 : h.b1])
                else:
                    out.append(h)
    return out
