"""
packmac.stage — Shared macOS Bundle / Staging Tree Collector
==============================================================
Collects directories or ``.app`` bundles into normalized entries with:
- Preservation of ``MyApp.app/`` top-level directory when passing a ``.app`` path directly
- Proper symlink handling (including symlinked ``.framework`` directories)
- Automatic ``0755`` restoration for ``Contents/MacOS/*``, ``#!`` scripts, and Mach-O binaries
- UTF-8 BOM + CRLF cleanup on shell scripts
"""

from __future__ import annotations

import os
import stat
from dataclasses import dataclass
from typing import List

_MACHO_4B = (b"\xfe\xed\xfa\xce", b"\xfe\xed\xfa\xcf", b"\xce\xfa\xed\xfe", b"\xcf\xfa\xed\xfe")
_SKIP_NAMES = {"Thumbs.db", "__pycache__"}
_UTF8_BOM = b"\xef\xbb\xbf"


@dataclass
class StagedEntry:
    rel_path: str
    is_dir: bool = False
    is_symlink: bool = False
    data: bytes = b""
    link_target: str = ""
    mode: int = 0o644


def sanitize_script_bytes(data: bytes) -> bytes:
    if data.startswith(_UTF8_BOM):
        data = data[3:]
    return data.replace(b"\r\n", b"\n")


def _is_macho_or_exec(full_path: str, rel_path: str, data: bytes) -> bool:
    if "/Contents/MacOS/" in ("/" + rel_path):
        return True
    probe = data[3:] if data.startswith(_UTF8_BOM) else data
    if probe[:2] == b"#!":
        return True
    if data[:4] in _MACHO_4B:
        return True
    if data[:4] == b"\xca\xfe\xba\xbe" and len(data) >= 28:
        nfat = int.from_bytes(data[4:8], "big")
        if 1 <= nfat <= 20 and 8 + nfat * 20 <= len(data):
            return True
    if os.name == "posix":
        try:
            if os.lstat(full_path).st_mode & (stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH):
                return True
        except OSError:
            pass
    return False


def collect_stage(source_dir: str) -> List[StagedEntry]:
    """Walk *source_dir* (or a ``*.app`` bundle directly) into deterministic :class:`StagedEntry` items."""
    if not os.path.isdir(source_dir):
        raise FileNotFoundError(f"Source directory not found: {source_dir}")
    base = os.path.normpath(source_dir)
    base_name = os.path.basename(base)
    root_prefix = base_name if base_name.lower().endswith(".app") else ""

    out: List[StagedEntry] = []
    if root_prefix:
        out.append(StagedEntry(rel_path=root_prefix, is_dir=True, mode=0o755))

    for dirpath, dirnames, filenames in os.walk(base, followlinks=False):
        rel_dir = os.path.relpath(dirpath, base).replace("\\", "/")
        kept_dirs: List[str] = []
        for dn in sorted(dirnames):
            if dn in _SKIP_NAMES:
                continue
            full_sub = os.path.join(dirpath, dn)
            sub_rel = dn if rel_dir == "." else f"{rel_dir}/{dn}"
            full_rel = f"{root_prefix}/{sub_rel}".strip("/")
            if os.path.islink(full_sub):
                out.append(StagedEntry(rel_path=full_rel, is_symlink=True, link_target=os.readlink(full_sub), mode=0o777))
            else:
                kept_dirs.append(dn)
        dirnames[:] = kept_dirs

        if rel_dir != ".":
            dir_rel = f"{root_prefix}/{rel_dir}".strip("/")
            out.append(StagedEntry(rel_path=dir_rel, is_dir=True, mode=0o755))

        for fn in sorted(filenames):
            if fn in _SKIP_NAMES:
                continue
            full = os.path.join(dirpath, fn)
            rel_f = fn if rel_dir == "." else f"{rel_dir}/{fn}"
            full_rel = f"{root_prefix}/{rel_f}".strip("/")
            if os.path.islink(full):
                out.append(StagedEntry(rel_path=full_rel, is_symlink=True, link_target=os.readlink(full), mode=0o777))
                continue
            with open(full, "rb") as fh:
                data = fh.read()
            probe = data[3:] if data.startswith(_UTF8_BOM) else data
            if probe[:2] == b"#!":
                data = sanitize_script_bytes(data)
            mode = 0o755 if _is_macho_or_exec(full, full_rel, data) else 0o644
            out.append(StagedEntry(rel_path=full_rel, data=data, mode=mode))
    return out
