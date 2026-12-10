"""
packmac.dmg — Pure-Python Apple UDIF (.dmg) Writer & Verifier
=============================================================
Wraps an HFS+ disk image in Apple's Universal Disk Image Format (UDIF):
zlib-compressed 512-byte-sector chunks, base64-encoded ``mish`` ``blkx``
resource fork XML plist, CRC-32 checksums, and 512-byte ``koly`` trailer.
"""

from __future__ import annotations

import base64
import os
import plistlib
import struct
import zlib
from typing import Dict, List, Optional, Tuple

from .hfsplus import HfsEntry, build_hfsplus, parse_hfsplus

KOLY_MAGIC = b"koly"
MISH_MAGIC = b"mish"
CHUNK_RAW = 0x00000001
CHUNK_ZERO = 0x00000002
CHUNK_ZLIB = 0x80000005
CHUNK_END = 0xFFFFFFFF
SECTOR_SIZE = 512
DEFAULT_CHUNK_SECTORS = 2048  # 1 MiB per UDIF block


def _udif_checksum_blob(crc32_val: int) -> bytes:
    """136-byte UDIFChecksum struct: type=2 (CRC32), size=32, data[0]=crc32."""
    buf = bytearray(136)
    struct.pack_into(">III", buf, 0, 2, 32, crc32_val & 0xFFFFFFFF)
    return bytes(buf)


def build_udif_dmg(raw_disk: bytes, partition_name: str = "disk image (Apple_HFS : 0)") -> bytes:
    """Compress *raw_disk* (multiple of 512 bytes) into a UDIF ``.dmg``."""
    if len(raw_disk) % SECTOR_SIZE != 0:
        raw_disk = raw_disk + b"\x00" * ((-len(raw_disk)) % SECTOR_SIZE)
    total_sectors = len(raw_disk) // SECTOR_SIZE

    data_fork = bytearray()
    runs: List[Tuple[int, int, int, int, int, int]] = []  # (type, comment, sec_off, sec_cnt, comp_off, comp_len)

    sec = 0
    while sec < total_sectors:
        cnt = min(DEFAULT_CHUNK_SECTORS, total_sectors - sec)
        raw_chunk = raw_disk[sec * SECTOR_SIZE: (sec + cnt) * SECTOR_SIZE]
        comp_off = len(data_fork)
        if raw_chunk == b"\x00" * len(raw_chunk):
            runs.append((CHUNK_ZERO, 0, sec, cnt, comp_off, 0))
        else:
            z = zlib.compress(raw_chunk, level=6)
            if len(z) < len(raw_chunk):
                data_fork.extend(z)
                runs.append((CHUNK_ZLIB, 0, sec, cnt, comp_off, len(z)))
            else:
                data_fork.extend(raw_chunk)
                runs.append((CHUNK_RAW, 0, sec, cnt, comp_off, len(raw_chunk)))
        sec += cnt
    runs.append((CHUNK_END, 0, total_sectors, 0, len(data_fork), 0))

    # Build mish table (204-byte header + 40 bytes per run)
    data_crc = zlib.crc32(raw_disk) & 0xFFFFFFFF
    mish = bytearray(204 + len(runs) * 40)
    struct.pack_into(">4sIIQQQII", mish, 0, MISH_MAGIC, 1, 0, 0, total_sectors, 0, 0xFFFFFFFF, len(runs) - 1)
    mish[64:200] = _udif_checksum_blob(data_crc)
    struct.pack_into(">I", mish, 200, len(runs))
    for i, r in enumerate(runs):
        struct.pack_into(">IIQQQQ", mish, 204 + i * 40, *r)

    plist_obj = {
        "resource-fork": {
            "blkx": [
                {
                    "Attributes": "0x0050",
                    "CFName": partition_name,
                    "Data": bytes(mish),
                    "ID": "0",
                    "Name": partition_name,
                }
            ]
        }
    }
    xml_bytes = plistlib.dumps(plist_obj, fmt=plistlib.FMT_XML)
    xml_offset = len(data_fork)

    # Master checksum covers data fork CRC for single-partition UDIF
    master_crc = zlib.crc32(data_fork) & 0xFFFFFFFF
    koly = bytearray(512)
    struct.pack_into(">4sIII", koly, 0, KOLY_MAGIC, 4, 512, 1)
    struct.pack_into(">QQQQ", koly, 24, 0, len(data_fork), 0, 0)
    struct.pack_into(">II16s", koly, 56, 1, 1, b"\x00" * 16)
    koly[80:216] = _udif_checksum_blob(data_crc)
    struct.pack_into(">QQI", koly, 216, xml_offset, len(xml_bytes), 0)
    koly[356:492] = _udif_checksum_blob(master_crc)
    struct.pack_into(">IIQ", koly, 492, 1, 0, total_sectors)

    return bytes(data_fork) + xml_bytes + bytes(koly)


def build_dmg(
    source_dir: str,
    output_dmg: str,
    volume_name: str = "PackMac",
    include_applications_link: bool = True,
    epoch: Optional[int] = None,
) -> int:
    """Create a UDIF ``.dmg`` from *source_dir* (preserving ``.app`` executable bits)."""
    entries: List[HfsEntry] = []
    base = os.path.normpath(source_dir)
    for dirpath, dirnames, filenames in os.walk(base):
        dirnames.sort()
        rel_dir = os.path.relpath(dirpath, base).replace("\\", "/")
        if rel_dir != ".":
            entries.append(HfsEntry(path="/" + rel_dir, is_dir=True, mode=0o755))
        for fn in sorted(filenames):
            full = os.path.join(dirpath, fn)
            rel_f = fn if rel_dir == "." else f"{rel_dir}/{fn}"
            with open(full, "rb") as fh:
                data = fh.read()
            is_exec = (
                "/Contents/MacOS/" in ("/" + rel_f)
                or data[:2] == b"#!"
                or data[:4] in (b"\xfe\xed\xfa\xce", b"\xfe\xed\xfa\xcf", b"\xce\xfa\xed\xfe", b"\xcf\xfa\xed\xfe", b"\xca\xfe\xba\xbe")
            )
            entries.append(HfsEntry(path="/" + rel_f, data=data, mode=0o755 if is_exec else 0o644))

    if include_applications_link:
        entries.append(HfsEntry(path="/Applications", is_symlink=True, link_target="/Applications"))

    hfs = build_hfsplus(entries, volume_name=volume_name, epoch=epoch)
    dmg_bytes = build_udif_dmg(hfs, partition_name=f"{volume_name} (Apple_HFS : 0)")
    os.makedirs(os.path.dirname(os.path.abspath(output_dmg)) or ".", exist_ok=True)
    with open(output_dmg, "wb") as fh:
        fh.write(dmg_bytes)
    return len(dmg_bytes)


def extract_dmg_payload(dmg_bytes: bytes) -> Tuple[bytes, Dict[str, object]]:
    """Verify UDIF ``koly`` + ``blkx`` + checksums and decompress the inner disk image."""
    if len(dmg_bytes) < 512:
        raise ValueError("DMG shorter than 512-byte koly trailer")
    koly = dmg_bytes[-512:]
    magic, ver, hsz, _flags = struct.unpack_from(">4sIII", koly, 0)
    if magic != KOLY_MAGIC or ver != 4 or hsz != 512:
        raise ValueError(f"Invalid UDIF koly trailer: magic={magic!r} ver={ver}")
    df_off, df_len = struct.unpack_from(">QQ", koly, 24)
    xml_off, xml_len = struct.unpack_from(">QQ", koly, 216)
    expected_data_crc = struct.unpack_from(">I", koly, 88)[0]
    expected_master_crc = struct.unpack_from(">I", koly, 364)[0]

    data_fork = dmg_bytes[df_off: df_off + df_len]
    if (zlib.crc32(data_fork) & 0xFFFFFFFF) != expected_master_crc:
        raise ValueError("DMG master CRC32 mismatch")

    plist_obj = plistlib.loads(dmg_bytes[xml_off: xml_off + xml_len])
    blkx = plist_obj["resource-fork"]["blkx"]
    raw_out = bytearray()
    for part in blkx:
        mish = part["Data"]
        if mish[:4] != MISH_MAGIC:
            raise ValueError("DMG blkx entry missing mish magic")
        n_runs = struct.unpack_from(">I", mish, 200)[0]
        for i in range(n_runs):
            ctype, _cmt, _sec_off, sec_cnt, comp_off, comp_len = struct.unpack_from(">IIQQQQ", mish, 204 + i * 40)
            if ctype == CHUNK_END:
                break
            elif ctype == CHUNK_ZERO:
                raw_out.extend(b"\x00" * (sec_cnt * SECTOR_SIZE))
            elif ctype == CHUNK_RAW:
                raw_out.extend(data_fork[comp_off: comp_off + comp_len])
            elif ctype == CHUNK_ZLIB:
                raw_out.extend(zlib.decompress(data_fork[comp_off: comp_off + comp_len]))
            else:
                raise ValueError(f"Unsupported UDIF chunk type 0x{ctype:08X}")

    raw_bytes = bytes(raw_out)
    if (zlib.crc32(raw_bytes) & 0xFFFFFFFF) != expected_data_crc:
        raise ValueError("DMG inner disk image CRC32 mismatch")
    hfs_info = parse_hfsplus(raw_bytes)
    return raw_bytes, hfs_info


def verify_dmg(path: str) -> List[str]:
    try:
        with open(path, "rb") as fh:
            raw = fh.read()
        _disk, _info = extract_dmg_payload(raw)
        return []
    except Exception as exc:
        return [str(exc)]
