"""
packmac.inspector — Unified .dmg, .pkg, .app & Mach-O Inspection Helper
=======================================================================
Shared between ``packmac inspect`` / ``packmac verify`` and ``packmac gui``.
"""

from __future__ import annotations

import os
from typing import Any, Dict

from .bom import parse_bom
from .cpio_odc import parse_odc_cpio
from .dmg import extract_dmg_payload
from .macho import inspect_app_bundle, inspect_macho_bytes
from .xar import parse_xar


def inspect_target(target: str) -> Dict[str, Any]:
    """Inspect and verify a ``.app`` directory, ``.dmg``, ``.pkg``, or Mach-O binary."""
    if os.path.isdir(target):
        res = inspect_app_bundle(target)
        return {"kind": "app", "path": target, **res}

    ext = os.path.splitext(target)[1].lower()
    with open(target, "rb") as fh:
        raw = fh.read()

    if ext == ".dmg" or (len(raw) >= 512 and raw[-512:-508] == b"koly"):
        _disk, hfs = extract_dmg_payload(raw)
        files_summary = {p: (m, len(d)) for p, (m, d) in hfs["files"].items()}  # type: ignore[union-attr]
        return {
            "kind": "dmg",
            "path": target,
            "size": len(raw),
            "volume_name": hfs["volume_name"],
            "file_count": hfs["file_count"],
            "folder_count": hfs["folder_count"],
            "files": files_summary,
            "symlinks": hfs.get("symlinks", {}),
            "problems": [],
        }

    if ext == ".pkg" or raw[:4] == b"xar!":
        files, probs = parse_xar(raw)
        prefix = ""
        if "Distribution" in files:
            for k in files:
                if k.endswith("/PackageInfo"):
                    prefix = k[:-len("PackageInfo")]
                    break
        bom_info = parse_bom(files[prefix + "Bom"]) if (prefix + "Bom") in files else {}
        payload_entries = parse_odc_cpio(files[prefix + "Payload"]) if (prefix + "Payload") in files else []
        payload_files = {e.name: (e.mode, len(e.data)) for e in payload_entries}
        return {
            "kind": "pkg",
            "path": target,
            "size": len(raw),
            "is_product_archive": "Distribution" in files,
            "xar_entries": {k: len(v) for k, v in files.items()},
            "bom": bom_info,
            "payload_files": payload_files,
            "problems": probs,
        }

    info = inspect_macho_bytes(raw)
    return {
        "kind": "macho",
        "path": target,
        "size": len(raw),
        "problems": [],
        **info,
    }
