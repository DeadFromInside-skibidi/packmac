"""
packmac.bom — Apple Bill of Materials (BOMStore) Writer & Parser
================================================================
Generates valid Apple ``BOMStore`` / ``BOMTree`` files embedded as ``Bom``
inside macOS ``.pkg`` installers so ``lsbom`` and ``installer`` can index
installed paths, modes, and sizes.
"""

from __future__ import annotations

import struct
import zlib
from dataclasses import dataclass
from typing import Dict, List, Tuple

BOM_MAGIC = b"BOMStore"


@dataclass
class BomEntry:
    path: str
    mode: int
    uid: int = 0
    gid: int = 0
    size: int = 0
    mtime: int = 0
    is_dir: bool = False
    is_symlink: bool = False
    link_target: str = ""


def _crc32_posix(data: bytes) -> int:
    return zlib.crc32(data) & 0xFFFFFFFF


def build_bom(entries: List[BomEntry]) -> bytes:
    """Build a valid Apple ``BOMStore`` containing ``BomInfo``, ``Paths``, ``HLIndex``, ``VIndex``, ``Size64``."""
    blocks: List[bytes] = [b""]  # block 0 is sentinel

    def add_block(data: bytes) -> int:
        blocks.append(data)
        return len(blocks) - 1

    # Normalize paths and synthesize missing intermediate parent directories
    by_path: Dict[str, BomEntry] = {}
    for e in entries:
        clean = e.path.removeprefix("./").lstrip("/")
        if not clean or clean == ".":
            continue
        parts = clean.split("/")
        for i in range(1, len(parts)):
            d = "/".join(parts[:i])
            if d not in by_path:
                by_path[d] = BomEntry(path=d, mode=0o040755, is_dir=True, mtime=e.mtime)
        by_path[clean] = BomEntry(
            path=clean,
            mode=e.mode,
            uid=e.uid,
            gid=e.gid,
            size=e.size,
            mtime=e.mtime,
            is_dir=e.is_dir,
            is_symlink=e.is_symlink,
            link_target=e.link_target,
        )

    path_ids: Dict[str, int] = {".": 1}
    sorted_entries = sorted(by_path.values(), key=lambda e: (e.path.count("/"), e.path))
    next_id = 2
    norm_entries: List[Tuple[int, int, str, BomEntry]] = []
    for e in sorted_entries:
        p = "./" + e.path
        pid = path_ids.get(p)
        if pid is None:
            pid = next_id
            next_id += 1
            path_ids[p] = pid
        parent_str = p.rsplit("/", 1)[0] if "/" in p else "."
        parent_id = path_ids.get(parent_str, 1)
        base_name = p.rsplit("/", 1)[-1]
        norm_entries.append((pid, parent_id, base_name, e))

    kv_pairs: List[Tuple[int, int]] = []
    root_info2 = struct.pack(">BBHHHIIIIBII", 2, 1, 3, 0o040755, 0, 0, 0, 0, 0, 1, 0, 0)
    root_i2_blk = add_block(root_info2)
    root_i1_blk = add_block(struct.pack(">II", 1, root_i2_blk))
    root_key_blk = add_block(struct.pack(">I", 0) + b".\x00")
    kv_pairs.append((root_i1_blk, root_key_blk))

    for pid, parent_id, bname, e in norm_entries:
        btype = 2 if e.is_dir else (3 if e.is_symlink else 1)
        link_b = (e.link_target.encode("utf-8") + b"\x00") if e.is_symlink else b""
        info2 = struct.pack(
            ">BBHHHIIIIBII",
            btype, 1, 3, e.mode & 0xFFFF, 0, e.uid, e.gid, e.mtime, e.size, 1,
            _crc32_posix(b"" if e.is_dir else bname.encode("utf-8")),
            len(link_b),
        ) + link_b
        i2_blk = add_block(info2)
        i1_blk = add_block(struct.pack(">II", pid, i2_blk))
        key_blk = add_block(struct.pack(">I", parent_id) + bname.encode("utf-8") + b"\x00")
        kv_pairs.append((i1_blk, key_blk))

    leaf_buf = bytearray(struct.pack(">HHII", 1, len(kv_pairs), 0, 0))
    for v_blk, k_blk in kv_pairs:
        leaf_buf.extend(struct.pack(">II", v_blk, k_blk))
    leaf_blk = add_block(bytes(leaf_buf))

    paths_tree = add_block(struct.pack(">4sIIIIB", b"tree", 1, leaf_blk, 4096, len(kv_pairs), 0))

    def empty_tree() -> int:
        eb = add_block(struct.pack(">HHII", 1, 0, 0, 0))
        return add_block(struct.pack(">4sIIIIB", b"tree", 1, eb, 4096, 0, 0))

    hl_tree = empty_tree()
    v_tree = empty_tree()
    s64_tree = empty_tree()
    bom_info = add_block(struct.pack(">IIIIII", 1, len(kv_pairs), 1, 0, 0x01000007, 0))

    vars_list = [
        ("BomInfo", bom_info),
        ("Paths", paths_tree),
        ("HLIndex", hl_tree),
        ("VIndex", v_tree),
        ("Size64", s64_tree),
    ]

    header_size = 512
    heap = bytearray(header_size)
    table: List[Tuple[int, int]] = [(0, 0)]
    for b in blocks[1:]:
        off = len(heap)
        heap.extend(b)
        while len(heap) % 4:
            heap.append(0)
        table.append((off, len(b)))

    index_offset = len(heap)
    heap.extend(struct.pack(">I", len(table)))
    for addr, ln in table:
        heap.extend(struct.pack(">II", addr, ln))
    index_length = len(heap) - index_offset

    vars_offset = len(heap)
    heap.extend(struct.pack(">I", len(vars_list)))
    for vname, vblk in vars_list:
        nb = vname.encode("ascii")
        heap.extend(struct.pack(">IB", vblk, len(nb)))
        heap.extend(nb)
    vars_length = len(heap) - vars_offset

    struct.pack_into(
        ">8sIIIIII",
        heap,
        0,
        BOM_MAGIC,
        1,
        len(blocks) - 1,
        index_offset,
        index_length,
        vars_offset,
        vars_length,
    )
    return bytes(heap)


def parse_bom(data: bytes) -> Dict[str, object]:
    """Parse and verify a ``BOMStore`` header, block table, vars, and path count."""
    if len(data) < 32 or data[:8] != BOM_MAGIC:
        raise ValueError("Invalid BOMStore magic")
    _mag, ver, nblocks, idx_off, _idx_len, vars_off, _vars_len = struct.unpack_from(">8sIIIIII", data, 0)
    if ver != 1:
        raise ValueError(f"Unsupported BOM version {ver}")
    idx_count = struct.unpack_from(">I", data, idx_off)[0]
    blocks: List[bytes] = []
    for i in range(idx_count):
        addr, ln = struct.unpack_from(">II", data, idx_off + 4 + i * 8)
        blocks.append(data[addr: addr + ln] if addr else b"")
    var_count = struct.unpack_from(">I", data, vars_off)[0]
    pos = vars_off + 4
    vars_map: Dict[str, int] = {}
    for _ in range(var_count):
        blk_id, nlen = struct.unpack_from(">IB", data, pos)
        pos += 5
        name = data[pos: pos + nlen].decode("ascii", "replace")
        pos += nlen
        vars_map[name] = blk_id
    path_count = 0
    if "Paths" in vars_map:
        tb = blocks[vars_map["Paths"]]
        if tb[:4] != b"tree":
            raise ValueError("Paths var is not a BOMTree")
        _m, _tv, _child, _bsz, path_count, _u = struct.unpack_from(">4sIIIIB", tb, 0)
    return {"version": ver, "blocks": nblocks, "vars": list(vars_map), "paths": path_count}
