"""
packmac.hfsplus — Pure-Python HFS+ (TN1150) Volume Builder & B-Tree Reader
==========================================================================
Generates valid HFS+ (Mac OS Extended) disk images in pure Python without
``hdiutil``, ``mkfs.hfsplus``, or macOS, and parses/verifies volumes back.
"""

from __future__ import annotations

import struct
import time
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

HFS_EPOCH_OFFSET = 2082844800  # seconds from 1904-01-01 to 1970-01-01
BLOCK_SIZE = 4096
BT_NODE_SIZE = 8192

K_HFS_ROOT_PARENT_ID = 1
K_HFS_ROOT_FOLDER_ID = 2
K_HFS_EXTENTS_FILE_ID = 3
K_HFS_CATALOG_FILE_ID = 4
K_HFS_FIRST_USER_CNID = 16

REC_FOLDER = 1
REC_FILE = 2
REC_FOLDER_THREAD = 3
REC_FILE_THREAD = 4


def _hfs_time(unix_ts: int) -> int:
    return max(0, int(unix_ts) + HFS_EPOCH_OFFSET) & 0xFFFFFFFF


def _fork_data(logical_size: int, clump: int, total_blocks: int, extents: List[Tuple[int, int]]) -> bytes:
    padded = (list(extents) + [(0, 0)] * 8)[:8]
    out = bytearray(struct.pack(">QII", logical_size, clump, total_blocks))
    for sb, bc in padded:
        out.extend(struct.pack(">II", sb, bc))
    return bytes(out)


def _catalog_key(parent_id: int, name: str) -> bytes:
    u = name.encode("utf-16be")
    nchars = len(u) // 2
    key_len = 4 + 2 + len(u)
    return struct.pack(">HIH", key_len, parent_id, nchars) + u


def _thread_record(rec_type: int, parent_id: int, name: str) -> bytes:
    u = name.encode("utf-16be")
    nchars = len(u) // 2
    return struct.pack(">HHIH", rec_type, 0, parent_id, nchars) + u


def _bsd_info(mode: int, uid: int = 0, gid: int = 0) -> bytes:
    return struct.pack(">IIBBHI", uid, gid, 0, 0, mode & 0xFFFF, 0)


def _pack_bt_node(kind: int, height: int, f_link: int, b_link: int, records: List[bytes], node_size: int = BT_NODE_SIZE) -> bytes:
    buf = bytearray(node_size)
    struct.pack_into(">IIBBHH", buf, 0, f_link, b_link, kind & 0xFF, height & 0xFF, len(records), 0)
    pos = 14
    offsets: List[int] = []
    for rec in records:
        if pos + len(rec) + (len(offsets) + 2) * 2 > node_size:
            raise ValueError("B-tree node capacity exceeded")
        offsets.append(pos)
        buf[pos: pos + len(rec)] = rec
        pos += len(rec)
    offsets.append(pos)  # free-space sentinel
    for idx, off in enumerate(offsets):
        struct.pack_into(">H", buf, node_size - (idx + 1) * 2, off)
    return bytes(buf)


def _empty_btree(node_size: int = BT_NODE_SIZE) -> bytes:
    hdr_rec = struct.pack(
        ">HIIIIHHIIHIBBI16I",
        0, 0, 0, 0, 0, node_size, 516, 1, 0, 0, node_size, 0, 0xBC, 0x06, *([0] * 16),
    )
    user_data = b"\x00" * 128
    map_bytes = bytearray(node_size - 256)
    map_bytes[0] = 0x80
    return _pack_bt_node(1, 0, 0, 0, [hdr_rec, user_data, bytes(map_bytes)], node_size=node_size)


@dataclass
class HfsEntry:
    path: str
    is_dir: bool = False
    is_symlink: bool = False
    data: bytes = b""
    link_target: str = ""
    mode: int = 0o644
    uid: int = 0
    gid: int = 0


def build_hfsplus(
    entries: List[HfsEntry],
    volume_name: str = "PackMac",
    epoch: Optional[int] = None,
) -> bytes:
    """Create a complete HFS+ disk image in memory from *entries*."""
    ts = _hfs_time(int(epoch if epoch is not None else time.time()))
    vol_name = (volume_name or "PackMac")[:27]

    nodes: Dict[str, HfsEntry] = {"/": HfsEntry("/", is_dir=True, mode=0o755)}
    children: Dict[str, List[str]] = {"/": []}

    def ensure_dir(p: str) -> None:
        if p in nodes:
            return
        parent = p.rsplit("/", 1)[0] or "/"
        ensure_dir(parent)
        nodes[p] = HfsEntry(p, is_dir=True, mode=0o755)
        children[p] = []
        children[parent].append(p)

    for e in sorted(entries, key=lambda x: x.path):
        norm = "/" + "/".join(s for s in e.path.replace("\\", "/").split("/") if s and s != ".")
        if norm == "/":
            continue
        parent = norm.rsplit("/", 1)[0] or "/"
        ensure_dir(parent)
        if e.is_dir:
            ensure_dir(norm)
            nodes[norm].mode = e.mode or 0o755
            nodes[norm].uid, nodes[norm].gid = e.uid, e.gid
        else:
            nodes[norm] = HfsEntry(
                path=norm,
                is_dir=False,
                is_symlink=e.is_symlink,
                data=e.link_target.encode("utf-8") if e.is_symlink else bytes(e.data),
                link_target=e.link_target,
                mode=(0o120777 if e.is_symlink else (0o100000 | (e.mode & 0o7777))),
                uid=e.uid,
                gid=e.gid,
            )
            if norm not in children[parent]:
                children[parent].append(norm)

    cnids: Dict[str, int] = {"/": K_HFS_ROOT_FOLDER_ID}
    next_id = K_HFS_FIRST_USER_CNID
    for p in sorted(nodes):
        if p != "/":
            cnids[p] = next_id
            next_id += 1

    file_paths = [p for p, n in sorted(nodes.items()) if not n.is_dir and n.data]
    total_file_blocks = sum((len(nodes[p].data) + BLOCK_SIZE - 1) // BLOCK_SIZE for p in file_paths)

    def build_catalog_records(extents_map: Dict[str, List[Tuple[int, int]]]) -> List[Tuple[bytes, bytes]]:
        recs: List[Tuple[bytes, bytes]] = []
        recs.append((_catalog_key(K_HFS_ROOT_FOLDER_ID, ""), _thread_record(REC_FOLDER_THREAD, K_HFS_ROOT_PARENT_ID, vol_name)))
        recs.append((
            _catalog_key(K_HFS_ROOT_PARENT_ID, vol_name),
            struct.pack(
                ">HHIIIIII",
                REC_FOLDER, 0x0002, len(children["/"]), K_HFS_ROOT_FOLDER_ID, ts, ts, ts, ts,
            ) + struct.pack(">I", ts) + _bsd_info(0o040755) + b"\x00" * 32 + struct.pack(">II", 0, 0),
        ))
        for p in sorted(nodes):
            if p == "/":
                continue
            n = nodes[p]
            parent = p.rsplit("/", 1)[0] or "/"
            pid = cnids[parent]
            cid = cnids[p]
            bname = p.rsplit("/", 1)[-1]
            if n.is_dir:
                recs.append((
                    _catalog_key(pid, bname),
                    struct.pack(">HHIIIIII", REC_FOLDER, 0x0002, len(children[p]), cid, ts, ts, ts, ts)
                    + struct.pack(">I", ts)
                    + _bsd_info(0o040000 | (n.mode & 0o7777), n.uid, n.gid)
                    + b"\x00" * 32
                    + struct.pack(">II", 0, 0),
                ))
                recs.append((_catalog_key(cid, ""), _thread_record(REC_FOLDER_THREAD, pid, bname)))
            else:
                exts = extents_map.get(p, [])
                blk_cnt = sum(c for _, c in exts)
                dfork = _fork_data(len(n.data), BLOCK_SIZE, blk_cnt, exts)
                rfork = _fork_data(0, BLOCK_SIZE, 0, [])
                uinfo = (b"slnk" + b"rhap" + b"\x00" * 8) if n.is_symlink else (b"\x00" * 16)
                recs.append((
                    _catalog_key(pid, bname),
                    struct.pack(">HHIIIIII", REC_FILE, 0x0002, 0, cid, ts, ts, ts, ts)
                    + struct.pack(">I", ts)
                    + _bsd_info(n.mode, n.uid, n.gid)
                    + uinfo
                    + b"\x00" * 16
                    + struct.pack(">II", 0, 0)
                    + dfork
                    + rfork,
                ))
                recs.append((_catalog_key(cid, ""), _thread_record(REC_FILE_THREAD, pid, bname)))

        def sort_key(kv: Tuple[bytes, bytes]) -> Tuple[int, str]:
            _klen, pid = struct.unpack_from(">HI", kv[0], 0)
            nchars = struct.unpack_from(">H", kv[0], 6)[0]
            uname = kv[0][8: 8 + nchars * 2].decode("utf-16be")
            return pid, uname.upper()

        recs.sort(key=sort_key)
        return recs

    def pack_catalog_btree(recs: List[Tuple[bytes, bytes]]) -> bytes:
        leaf_groups: List[List[bytes]] = []
        cur: List[bytes] = []
        cur_bytes = 14 + 2
        for k, v in recs:
            full_rec = k + v
            need = len(full_rec) + 2
            if cur and cur_bytes + need > BT_NODE_SIZE:
                leaf_groups.append(cur)
                cur = []
                cur_bytes = 14 + 2
            cur.append(full_rec)
            cur_bytes += need
        if cur or not leaf_groups:
            leaf_groups.append(cur)

        num_leaves = len(leaf_groups)
        level_entries: List[Tuple[bytes, int]] = []
        packed_leaves: List[bytes] = []
        for idx, grp in enumerate(leaf_groups):
            node_num = idx + 1
            f_link = (node_num + 1) if idx + 1 < num_leaves else 0
            b_link = (node_num - 1) if idx > 0 else 0
            packed_leaves.append(_pack_bt_node(0xFF, 1, f_link, b_link, grp, BT_NODE_SIZE))
            if grp:
                klen = struct.unpack_from(">H", grp[0], 0)[0]
                level_entries.append((grp[0][: 2 + klen], node_num))

        extra_nodes: List[bytes] = []
        next_node_num = num_leaves + 1
        height = 1
        while len(level_entries) > 1:
            height += 1
            idx_groups: List[List[Tuple[bytes, int]]] = []
            icur: List[Tuple[bytes, int]] = []
            ibytes = 14 + 2
            for fk, child_num in level_entries:
                rec = fk + struct.pack(">I", child_num)
                if icur and ibytes + len(rec) + 2 > BT_NODE_SIZE:
                    idx_groups.append(icur)
                    icur = []
                    ibytes = 14 + 2
                icur.append((fk, child_num))
                ibytes += len(rec) + 2
            if icur:
                idx_groups.append(icur)

            next_level: List[Tuple[bytes, int]] = []
            for idx, igrp in enumerate(idx_groups):
                node_num = next_node_num
                next_node_num += 1
                fl = next_node_num if idx + 1 < len(idx_groups) else 0
                bl = (node_num - 1) if idx > 0 else 0
                irecs = [fk + struct.pack(">I", cnum) for fk, cnum in igrp]
                extra_nodes.append(_pack_bt_node(0, height, fl, bl, irecs, BT_NODE_SIZE))
                next_level.append((igrp[0][0], node_num))
            level_entries = next_level

        root_node = 1 if num_leaves == 1 else (next_node_num - 1)
        total_nodes = 1 + num_leaves + len(extra_nodes)
        hdr_rec = struct.pack(
            ">HIIIIHHIIHIBBI16I",
            height, root_node, len(recs), 1, num_leaves, BT_NODE_SIZE, 516,
            total_nodes, 0, 0, BT_NODE_SIZE, 0, 0xBC, 0x06, *([0] * 16),
        )
        user_data = b"\x00" * 128
        map_bytes = bytearray(BT_NODE_SIZE - 256)
        for n in range(total_nodes):
            map_bytes[n // 8] |= 1 << (7 - (n % 8))
        hdr_node = _pack_bt_node(1, 0, 0, 0, [hdr_rec, user_data, bytes(map_bytes)], BT_NODE_SIZE)
        return hdr_node + b"".join(packed_leaves) + b"".join(extra_nodes)

    extents_bytes = _empty_btree(BT_NODE_SIZE)
    dummy_cat = pack_catalog_btree(build_catalog_records({}))
    cat_blocks = (len(dummy_cat) + BLOCK_SIZE - 1) // BLOCK_SIZE
    ext_blocks = (len(extents_bytes) + BLOCK_SIZE - 1) // BLOCK_SIZE

    approx_blocks = 1 + 2 + ext_blocks + cat_blocks + total_file_blocks + 32
    alloc_bytes = max(BLOCK_SIZE, ((approx_blocks + 7) // 8 + BLOCK_SIZE - 1) // BLOCK_SIZE * BLOCK_SIZE)
    alloc_blocks = alloc_bytes // BLOCK_SIZE
    total_blocks = max(approx_blocks, 1 + alloc_blocks + ext_blocks + cat_blocks + total_file_blocks + 8)

    alloc_start = 1
    ext_start = alloc_start + alloc_blocks
    cat_start = ext_start + ext_blocks
    data_start = cat_start + cat_blocks

    extents_map: Dict[str, List[Tuple[int, int]]] = {}
    cur_blk = data_start
    for p in file_paths:
        nblks = (len(nodes[p].data) + BLOCK_SIZE - 1) // BLOCK_SIZE
        extents_map[p] = [(cur_blk, nblks)]
        cur_blk += nblks

    cat_bytes = pack_catalog_btree(build_catalog_records(extents_map))
    if (len(cat_bytes) + BLOCK_SIZE - 1) // BLOCK_SIZE != cat_blocks:
        raise ValueError("HFS+ catalog B-tree block estimate mismatch")

    used_blocks = cur_blk
    img = bytearray(total_blocks * BLOCK_SIZE)
    img[ext_start * BLOCK_SIZE: ext_start * BLOCK_SIZE + len(extents_bytes)] = extents_bytes
    img[cat_start * BLOCK_SIZE: cat_start * BLOCK_SIZE + len(cat_bytes)] = cat_bytes
    for p in file_paths:
        sb, _bc = extents_map[p][0]
        raw = nodes[p].data
        img[sb * BLOCK_SIZE: sb * BLOCK_SIZE + len(raw)] = raw

    bitmap = bytearray(alloc_bytes)
    free_count = total_blocks
    for b in range(used_blocks):
        bitmap[b // 8] |= 1 << (7 - (b % 8))
        free_count -= 1
    last_b = total_blocks - 1
    if not (bitmap[last_b // 8] & (1 << (7 - (last_b % 8)))):
        bitmap[last_b // 8] |= 1 << (7 - (last_b % 8))
        free_count -= 1
    img[alloc_start * BLOCK_SIZE: alloc_start * BLOCK_SIZE + len(bitmap)] = bitmap

    file_count = sum(1 for n in nodes.values() if not n.is_dir)
    folder_count = sum(1 for p, n in nodes.items() if p != "/" and n.is_dir)
    vh = (
        struct.pack(
            ">2sHI4sIIIIIIIIIIIIIIIQ8I",
            b"H+", 4, 0x00000100, b"10.0", 0, ts, ts, 0, ts,
            file_count, folder_count, BLOCK_SIZE, total_blocks, free_count, cur_blk,
            BLOCK_SIZE, BLOCK_SIZE, next_id, 1, 1, *([0] * 8),
        )
        + _fork_data(alloc_bytes, BLOCK_SIZE, alloc_blocks, [(alloc_start, alloc_blocks)])
        + _fork_data(len(extents_bytes), BT_NODE_SIZE, ext_blocks, [(ext_start, ext_blocks)])
        + _fork_data(len(cat_bytes), BT_NODE_SIZE, cat_blocks, [(cat_start, cat_blocks)])
        + _fork_data(0, BLOCK_SIZE, 0, [])
        + _fork_data(0, BLOCK_SIZE, 0, [])
    )
    assert len(vh) == 512
    img[1024:1536] = vh
    img[len(img) - 1024: len(img) - 512] = vh
    return bytes(img)


def parse_hfsplus(img: bytes) -> Dict[str, object]:
    """Parse and verify an HFS+ disk image, extracting file paths, modes & payloads."""
    if len(img) < 2048:
        raise ValueError("HFS+ image too small")
    vh = img[1024:1536]
    sig, ver, _attr, _lmv, _j, _cd, _md, _bd, _chkd, fcnt, dcnt, bsz, tot_blk, free_blk = struct.unpack_from(
        ">2sHI4sIIIIIIIIII", vh, 0
    )
    if sig != b"H+" or ver != 4:
        raise ValueError(f"Invalid HFS+ volume header: sig={sig!r} ver={ver}")
    if img[len(img) - 1024: len(img) - 512] != vh:
        raise ValueError("HFS+ alternate volume header does not match primary header")

    cat_log_sz = struct.unpack_from(">Q", vh, 272)[0]
    cat_buf = bytearray()
    for i in range(8):
        sb, bc = struct.unpack_from(">II", vh, 272 + 16 + i * 8)
        if bc:
            cat_buf.extend(img[sb * bsz: (sb + bc) * bsz])
    cat_data = bytes(cat_buf[:cat_log_sz])

    node0 = cat_data[:BT_NODE_SIZE]
    _fl, _bl, kind0, _h0, nrec0, _r0 = struct.unpack_from(">IIBBHH", node0, 0)
    if kind0 != 1 or nrec0 < 3:
        raise ValueError("HFS+ catalog node 0 is not a B-tree header node")
    _td, _rn, _lrec, first_leaf, last_leaf, nsz = struct.unpack_from(">HIIIIH", node0, 14)

    folders_by_id: Dict[int, Tuple[int, str]] = {}
    items: List[Tuple[int, str, int, bytes]] = []
    cur_node = first_leaf
    seen_nodes = set()
    while cur_node and cur_node not in seen_nodes:
        seen_nodes.add(cur_node)
        node = cat_data[cur_node * nsz: (cur_node + 1) * nsz]
        fl, _bl, kind, _h, nrec, _r = struct.unpack_from(">IIBBHH", node, 0)
        if kind != 0xFF:
            raise ValueError(f"Expected leaf node at {cur_node}, got {kind}")
        for idx in range(nrec):
            off = struct.unpack_from(">H", node, nsz - (idx + 1) * 2)[0]
            klen, pid = struct.unpack_from(">HI", node, off)
            nchars = struct.unpack_from(">H", node, off + 6)[0]
            name = node[off + 8: off + 8 + nchars * 2].decode("utf-16be")
            rec_off = off + 2 + klen
            rtype = struct.unpack_from(">H", node, rec_off)[0]
            if rtype == REC_FOLDER:
                fid = struct.unpack_from(">I", node, rec_off + 8)[0]
                folders_by_id[fid] = (pid, name)
            elif rtype == REC_FILE:
                mode = struct.unpack_from(">H", node, rec_off + 42)[0]
                df_sz = struct.unpack_from(">Q", node, rec_off + 88)[0]
                fbuf = bytearray()
                for e in range(8):
                    esb, ebc = struct.unpack_from(">II", node, rec_off + 88 + 16 + e * 8)
                    if ebc:
                        fbuf.extend(img[esb * bsz: (esb + ebc) * bsz])
                items.append((pid, name, mode, bytes(fbuf[:df_sz])))
        if cur_node == last_leaf:
            break
        cur_node = fl

    def full_path(pid: int, name: str) -> str:
        parts = [name]
        cur = pid
        while cur in folders_by_id and cur != K_HFS_ROOT_FOLDER_ID:
            p_pid, pname = folders_by_id[cur]
            parts.append(pname)
            cur = p_pid
        return "/" + "/".join(reversed(parts))

    files: Dict[str, Tuple[int, bytes]] = {}
    symlinks: Dict[str, str] = {}
    for pid, name, mode, payload in items:
        fp = full_path(pid, name)
        files[fp] = (mode, payload)
        if (mode & 0o170000) == 0o120000:
            symlinks[fp] = payload.decode("utf-8", "replace")

    return {
        "volume_name": folders_by_id.get(K_HFS_ROOT_FOLDER_ID, (1, ""))[1],
        "block_size": bsz,
        "total_blocks": tot_blk,
        "free_blocks": free_blk,
        "file_count": fcnt,
        "folder_count": dcnt,
        "files": files,
        "symlinks": symlinks,
    }
