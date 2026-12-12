"""
packmac.cpio_odc — POSIX Portable ASCII ('070707' odc) CPIO Writer & Parser
===========================================================================
macOS ``installer`` / ``pkgbuild`` expects ``Payload`` archives inside
``.pkg`` files to be gzip-compressed POSIX portable ASCII (``070707``) CPIO.
"""

from __future__ import annotations

import gzip
from dataclasses import dataclass
from typing import List

MAGIC_ODC = b"070707"
TRAILER = "TRAILER!!!"


@dataclass
class OdcEntry:
    name: str
    mode: int
    uid: int = 0
    gid: int = 0
    nlink: int = 1
    mtime: int = 0
    ino: int = 1
    data: bytes = b""

    @property
    def is_dir(self) -> bool:
        return (self.mode & 0o170000) == 0o040000

    @property
    def is_symlink(self) -> bool:
        return (self.mode & 0o170000) == 0o120000


def build_odc_cpio(entries: List[OdcEntry], compress_gzip: bool = True) -> bytes:
    """Serialize *entries* into a POSIX ``070707`` CPIO stream."""
    buf = bytearray()
    for idx, e in enumerate(sorted(entries, key=lambda x: x.name), 1):
        clean = e.name.removeprefix("./").lstrip("/")
        name = "." if e.name in ("", "/", ".") or not clean else ("./" + clean)
        nbytes = name.encode("utf-8") + b"\x00"
        ino = e.ino or idx
        hdr = (
            f"070707"
            f"{0:06o}"
            f"{ino & 0o777777:06o}"
            f"{e.mode & 0o777777:06o}"
            f"{e.uid & 0o777777:06o}"
            f"{e.gid & 0o777777:06o}"
            f"{max(1, e.nlink) & 0o777777:06o}"
            f"{0:06o}"
            f"{e.mtime & 0o77777777777:011o}"
            f"{len(nbytes) & 0o777777:06o}"
            f"{len(e.data) & 0o77777777777:011o}"
        ).encode("ascii")
        buf.extend(hdr)
        buf.extend(nbytes)
        if e.data:
            buf.extend(e.data)

    tbytes = TRAILER.encode("ascii") + b"\x00"
    thdr = f"070707{0:06o}{0:06o}{0:06o}{0:06o}{0:06o}{1:06o}{0:06o}{0:011o}{len(tbytes):06o}{0:011o}".encode("ascii")
    buf.extend(thdr)
    buf.extend(tbytes)
    raw = bytes(buf)
    return gzip.compress(raw, compresslevel=6, mtime=0) if compress_gzip else raw


def parse_odc_cpio(data: bytes) -> List[OdcEntry]:
    """Parse a raw or gzipped POSIX ``070707`` CPIO archive."""
    if data[:2] == b"\x1f\x8b":
        data = gzip.decompress(data)
    pos = 0
    out: List[OdcEntry] = []
    while pos + 76 <= len(data):
        hdr = data[pos: pos + 76]
        if hdr[:6] != MAGIC_ODC:
            raise ValueError(f"Invalid odc CPIO magic at {pos}: {hdr[:6]!r}")
        ino = int(hdr[12:18], 8)
        mode = int(hdr[18:24], 8)
        uid = int(hdr[24:30], 8)
        gid = int(hdr[30:36], 8)
        nlink = int(hdr[36:42], 8)
        mtime = int(hdr[48:59], 8)
        namesz = int(hdr[59:65], 8)
        filesz = int(hdr[65:76], 8)
        pos += 76
        if pos + namesz > len(data):
            raise ValueError("Truncated odc CPIO entry name")
        name = data[pos: pos + namesz].rstrip(b"\x00").decode("utf-8", "replace")
        pos += namesz
        if name == TRAILER:
            break
        if pos + filesz > len(data):
            raise ValueError(f"Truncated odc CPIO payload for {name!r}")
        payload = data[pos: pos + filesz]
        pos += filesz
        out.append(OdcEntry(name=name, mode=mode, uid=uid, gid=gid, nlink=nlink, mtime=mtime, ino=ino, data=payload))
    return out
