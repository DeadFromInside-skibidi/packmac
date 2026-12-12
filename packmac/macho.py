"""
packmac.macho — Mach-O & .app Bundle Validator
================================================
Inspects Mach-O / Universal Fat binaries (avoiding Java ``.class`` false
positives on ``0xCAFEBABE``) and validates ``.app`` bundle structure
(``Contents/Info.plist``, ``CFBundleExecutable`` Mach-O/script check, etc.).
"""

from __future__ import annotations

import os
import plistlib
import struct
from typing import Any, Dict, List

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


def inspect_macho_bytes(data: bytes) -> Dict[str, Any]:
    """Inspect a Mach-O or Universal Fat binary header and return format + arches."""
    if len(data) < 8:
        raise ValueError("File too small to be Mach-O")
    m_be = struct.unpack_from(">I", data, 0)[0]
    if m_be == 0xCAFEBABE:
        nfat = struct.unpack_from(">I", data, 4)[0]
        # Disambiguate Universal Mach-O from Java .class files (both start with 0xCAFEBABE)
        if nfat == 0 or nfat > 20 or 8 + nfat * 20 > len(data):
            raise ValueError("0xCAFEBABE header is not a valid Universal Fat Mach-O (invalid fat_arch count)")
        arches: List[str] = []
        for i in range(nfat):
            cputype, _cpusub, offset, size, _align = struct.unpack_from(">IIIII", data, 8 + i * 20)
            if offset + size > len(data):
                raise ValueError("Truncated Universal Fat Mach-O slice")
            arches.append(CPU_TYPES.get(cputype, f"0x{cputype:X}"))
        return {"format": "Universal Fat", "arches": arches}
    if m_be in (0xFEEDFACE, 0xFEEDFACF):
        cputype = struct.unpack_from(">I", data, 4)[0]
        return {"format": MACHO_MAGICS[m_be][0], "arches": [CPU_TYPES.get(cputype, f"0x{cputype:X}")]}
    if m_be in (0xCEFAEDFE, 0xCFFAEDFE):
        cputype = struct.unpack_from("<I", data, 4)[0]
        return {"format": MACHO_MAGICS[m_be][0], "arches": [CPU_TYPES.get(cputype, f"0x{cputype:X}")]}
    raise ValueError(f"Unrecognised Mach-O magic: 0x{m_be:08X}")


def inspect_app_bundle(app_dir: str) -> Dict[str, Any]:
    """Return structured validation details for a macOS ``.app`` bundle."""
    problems: List[str] = []
    warnings: List[str] = []
    plist_path = os.path.join(app_dir, "Contents", "Info.plist")
    if not os.path.isfile(plist_path):
        return {"problems": [f"Missing {plist_path}"], "warnings": [], "info": {}, "arches": []}

    try:
        with open(plist_path, "rb") as fh:
            info = plistlib.load(fh)
    except Exception as exc:
        return {"problems": [f"Invalid Info.plist: {exc}"], "warnings": [], "info": {}, "arches": []}

    exe_name = info.get("CFBundleExecutable")
    arches: List[str] = []
    if not exe_name:
        problems.append("Info.plist missing CFBundleExecutable")
    else:
        exe_path = os.path.join(app_dir, "Contents", "MacOS", str(exe_name))
        if not os.path.isfile(exe_path):
            problems.append(f"CFBundleExecutable missing at Contents/MacOS/{exe_name}")
        else:
            with open(exe_path, "rb") as fh:
                exe_bytes = fh.read()
            if exe_bytes.startswith(b"#!"):
                arches = ["script"]
            else:
                try:
                    minfo = inspect_macho_bytes(exe_bytes)
                    arches = list(minfo["arches"])
                except ValueError as exc:
                    problems.append(f"CFBundleExecutable Contents/MacOS/{exe_name} is not Mach-O or #! script: {exc}")

    if not info.get("CFBundleIdentifier"):
        problems.append("Info.plist missing CFBundleIdentifier")
    if not (info.get("CFBundleShortVersionString") or info.get("CFBundleVersion")):
        warnings.append("Info.plist missing CFBundleShortVersionString / CFBundleVersion")

    return {
        "problems": problems,
        "warnings": warnings,
        "info": {
            "CFBundleIdentifier": info.get("CFBundleIdentifier", ""),
            "CFBundleName": info.get("CFBundleName", ""),
            "CFBundleExecutable": exe_name or "",
            "CFBundleShortVersionString": info.get("CFBundleShortVersionString", ""),
            "CFBundleVersion": info.get("CFBundleVersion", ""),
        },
        "arches": arches,
    }


def validate_app_bundle(app_dir: str) -> List[str]:
    """Validate a ``.app`` bundle and return a list of fatal problem descriptions."""
    return list(inspect_app_bundle(app_dir)["problems"])
