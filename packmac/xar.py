"""
packmac.xar — Pure-Python Apple XAR Archive Writer & Verifier
=============================================================
Implements the eXtensible ARchive (``xar!``) format used as the outer
envelope for macOS flat ``.pkg`` installers and product archives.
"""

from __future__ import annotations

import hashlib
import struct
import xml.etree.ElementTree as ET
import zlib
from dataclasses import dataclass
from typing import Dict, List, Tuple

XAR_MAGIC = b"xar!"
XAR_HEADER_SIZE = 28
XAR_CKSUM_SHA1 = 1
XAR_CKSUM_SHA256 = 2


@dataclass
class XarFile:
    name: str
    data: bytes


def build_xar(files: Dict[str, bytes], cksum_alg: int = XAR_CKSUM_SHA1) -> bytes:
    """Create a XAR archive containing ``{name: bytes}``."""
    digest_name = "sha1" if cksum_alg == XAR_CKSUM_SHA1 else "sha256"
    ck_size = 20 if cksum_alg == XAR_CKSUM_SHA1 else 32

    heap = bytearray(b"\x00" * ck_size)  # reserve offset 0 for TOC checksum
    toc_el = ET.Element("xar")
    sub_el = ET.SubElement(toc_el, "toc")
    ck_el = ET.SubElement(sub_el, "checksum", style=digest_name)
    ET.SubElement(ck_el, "offset").text = "0"
    ET.SubElement(ck_el, "size").text = str(ck_size)

    for idx, (name, payload) in enumerate(sorted(files.items()), 1):
        h = hashlib.new(digest_name, payload).hexdigest()
        off = len(heap)
        heap.extend(payload)

        f_el = ET.SubElement(sub_el, "file", id=str(idx))
        ET.SubElement(f_el, "name").text = name.lstrip("/")
        ET.SubElement(f_el, "type").text = "file"
        data_el = ET.SubElement(f_el, "data")
        ET.SubElement(data_el, "length").text = str(len(payload))
        ET.SubElement(data_el, "offset").text = str(off)
        ET.SubElement(data_el, "size").text = str(len(payload))
        ET.SubElement(data_el, "encoding", style="application/octet-stream")
        ex_ck = ET.SubElement(data_el, "extracted-checksum", style=digest_name)
        ex_ck.text = h
        ar_ck = ET.SubElement(data_el, "archived-checksum", style=digest_name)
        ar_ck.text = h

    toc_xml = b'<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(toc_el, encoding="utf-8") + b"\n"
    toc_comp = zlib.compress(toc_xml, level=6)
    toc_digest = hashlib.new(digest_name, toc_comp).digest()
    heap[0:ck_size] = toc_digest

    hdr = struct.pack(">4sHHQQI", XAR_MAGIC, XAR_HEADER_SIZE, 1, len(toc_comp), len(toc_xml), cksum_alg)
    return hdr + toc_comp + bytes(heap)


def parse_xar(data: bytes) -> Tuple[Dict[str, bytes], List[str]]:
    """Parse and verify a XAR archive, returning ``({name: bytes}, problems)``."""
    problems: List[str] = []
    if len(data) < XAR_HEADER_SIZE:
        return {}, ["XAR file shorter than 28-byte header"]
    magic, hdr_sz, ver, toc_c_len, toc_u_len, alg = struct.unpack_from(">4sHHQQI", data, 0)
    if magic != XAR_MAGIC:
        return {}, [f"invalid XAR magic: {magic!r}"]
    if ver != 1 or hdr_sz < XAR_HEADER_SIZE:
        problems.append(f"unexpected XAR header version={ver}, size={hdr_sz}")
    if hdr_sz + toc_c_len > len(data):
        return {}, problems + ["XAR compressed TOC truncated"]
    toc_comp = data[hdr_sz: hdr_sz + toc_c_len]
    heap = data[hdr_sz + toc_c_len:]
    toc_xml = zlib.decompress(toc_comp)
    if len(toc_xml) != toc_u_len:
        problems.append(f"XAR uncompressed TOC length mismatch ({len(toc_xml)} != {toc_u_len})")
    root = ET.fromstring(toc_xml)
    toc = root.find("toc")
    if toc is None:
        return {}, problems + ["XAR TOC missing <toc> element"]

    digest_name = "sha1" if alg == XAR_CKSUM_SHA1 else "sha256"
    ck_el = toc.find("checksum")
    if ck_el is not None:
        ck_off = int(ck_el.findtext("offset", "0"))
        ck_sz = int(ck_el.findtext("size", "0"))
        expected = heap[ck_off: ck_off + ck_sz]
        actual = hashlib.new(digest_name, toc_comp).digest()
        if expected != actual:
            problems.append("XAR TOC checksum mismatch")

    files: Dict[str, bytes] = {}
    for fel in toc.findall("file"):
        name = fel.findtext("name", "")
        if fel.findtext("type", "file") != "file":
            continue
        del_el = fel.find("data")
        if del_el is None:
            continue
        off = int(del_el.findtext("offset", "0"))
        length = int(del_el.findtext("length", "0"))
        if off + length > len(heap):
            problems.append(f"XAR heap out of bounds for {name}")
            continue
        raw_slice = heap[off: off + length]
        ar_ck = del_el.find("archived-checksum")
        if ar_ck is not None and ar_ck.text:
            style = ar_ck.attrib.get("style", digest_name)
            if hashlib.new(style, raw_slice).hexdigest() != ar_ck.text.strip():
                problems.append(f"XAR archived checksum mismatch for {name}")
        payload = raw_slice
        enc = del_el.find("encoding")
        if enc is not None and enc.attrib.get("style") == "application/x-gzip":
            payload = zlib.decompress(payload)
        ex_ck = del_el.find("extracted-checksum")
        if ex_ck is not None and ex_ck.text:
            style = ex_ck.attrib.get("style", digest_name)
            if hashlib.new(style, payload).hexdigest() != ex_ck.text.strip():
                problems.append(f"XAR extracted checksum mismatch for {name}")
        files[name] = payload
    return files, problems
