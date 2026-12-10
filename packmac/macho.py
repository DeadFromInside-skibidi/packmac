"""
packmac.macho — Mach-O & .app Bundle Validator
================================================
Inspects Mach-O / Universal Fat binaries and validates ``.app`` bundle
structure (``Contents/Info.plist`` and ``CFBundleExecutable``).
"""

from __future__ import annotations

import os
import plistlib
import struct
from typing import Dict, List

MACHO_MAGICS = {
    0xFEEDFACE: ("Mach-O 32-bit", ">"),
    0xCEFAEDFE: ("Mach-O 32-bit", "<"),
    0xFEEDFACF: ("Mach-O 64-bit", ">"),
    0xCFFAEDFE: ("Mach-O 64-bit", "<"),
    0xCAFEBABE: ("Universal Fat", ">"),
}

CPU_TYPES = {
    7: "x86",
    0x01000007: "x86_64",
    12: "ARM",
    0x0100000C: "arm64",
}


def inspect_macho_bytes(data: bytes) -> Dict[str, object]:
    if len(data) < 8:
        raise ValueError("File too small to be Mach-O")
    m_be = struct.unpack_from(">I", data, 0)[0]
    if m_be == 0xCAFEBABE:
        nfat = struct.unpack_from(">I", data, 4)[0]
        arches: List[str] = []
        for i in range(min(nfat, 16)):
            if 8 + (i + 1) * 20 <= len(data):
                cputype = struct.unpack_from(">I", data, 8 + i * 20)[0]
                arches.append(CPU_TYPES.get(cputype, f"0x{cputype:X}"))
        return {"format": "Universal Fat", "arches": arches}
    if m_be in (0xFEEDFACE, 0xFEEDFACF):
        cputype = struct.unpack_from(">I", data, 4)[0]
        return {"format": MACHO_MAGICS[m_be][0], "arches": [CPU_TYPES.get(cputype, f"0x{cputype:X}")]}
    if m_be in (0xCEFAEDFE, 0xCFFAEDFE):
        cputype = struct.unpack_from("<I", data, 4)[0]
        return {"format": MACHO_MAGICS[m_be][0], "arches": [CPU_TYPES.get(cputype, f"0x{cputype:X}")]}
    raise ValueError(f"Unrecognised Mach-O magic: 0x{m_be:08X}")


def validate_app_bundle(app_dir: str) -> List[str]:
    problems: List[str] = []
    plist_path = os.path.join(app_dir, "Contents", "Info.plist")
    if not os.path.isfile(plist_path):
        return [f"Missing {plist_path}"]
    try:
        with open(plist_path, "rb") as fh:
            info = plistlib.load(fh)
    except Exception as exc:
        return [f"Invalid Info.plist: {exc}"]
    exe_name = info.get("CFBundleExecutable")
    if not exe_name:
        problems.append("Info.plist missing CFBundleExecutable")
    else:
        exe_path = os.path.join(app_dir, "Contents", "MacOS", exe_name)
        if not os.path.isfile(exe_path):
            problems.append(f"CFBundleExecutable missing at Contents/MacOS/{exe_name}")
    if not info.get("CFBundleIdentifier"):
        problems.append("Info.plist missing CFBundleIdentifier")
    return problems
