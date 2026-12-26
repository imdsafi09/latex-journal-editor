"""Updates of the application. Nothing is contacted unless the user asks or has switched it on."""

from __future__ import annotations

import json
import re
import subprocess
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from .. import __version__
from ..core import paths
from ..core.fsutil import sha256
from ..templates.library import fetch


@dataclass
class Release:
    version: str
    notes: str
    page: str
    installer: str = ""  # download address
    sums: str = ""


def key(v: str) -> tuple[int, ...]:
    return tuple(int(x) for x in re.findall(r"\d+", v.split("+")[0])[:4])


def parse_release(d: dict) -> Release:
    assets = {a["name"]: a["browser_download_url"] for a in d.get("assets", [])}
    exe = next((u for n, u in assets.items() if re.fullmatch(r"LaTeXJournalEditor-[\d.]+-setup\.exe", n)), "")
    return Release(d["tag_name"].lstrip("v"), d.get("body") or "", d.get("html_url", ""), exe, assets.get("SHA256SUMS.txt", ""))


def check(feed: str, current: str = __version__) -> Release | None:
    """The newest release if it is newer than this one."""
    req = urllib.request.Request(feed, headers={"User-Agent": "LaTeXJournalEditor", "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=15) as r:
        rel = parse_release(json.load(r))
    return rel if key(rel.version) > key(current) else None


def download(rel: Release, progress: Callable[[str, float], None] = lambda m, f: None) -> Path:
    """Fetch the installer and compare it with the published checksum."""
    if not rel.installer or not rel.sums:
        raise RuntimeError("This release has no installer with a checksum. Open the release page instead.")
    d = paths.sub("updates")
    sums, exe = d / "SHA256SUMS.txt", d / rel.installer.rsplit("/", 1)[-1]
    fetch(rel.sums, sums)
    want = next((ln.split()[0].lower() for ln in sums.read_text().splitlines() if ln.split()[1:] and ln.split()[1].lstrip("*") == exe.name), "")
    if not want:
        raise RuntimeError("The checksum list does not name the installer. Nothing was installed.")
    fetch(rel.installer, exe, progress=progress)
    if sha256(exe) != want:
        exe.unlink()
        raise RuntimeError("The downloaded installer does not match its checksum and was deleted.")
    return exe


def start(exe: Path) -> None:
    """Run the installer; the application closes itself afterwards."""
    subprocess.Popen([str(exe), "/SILENT", "/CLOSEAPPLICATIONS", "/RESTARTAPPLICATIONS"])
