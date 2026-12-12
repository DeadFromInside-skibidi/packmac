"""
packmac.pkg — macOS Flat Installer Package (.pkg) Writer & Verifier
===================================================================
Builds component ``.pkg`` archives (XAR envelope containing ``PackageInfo``,
``Bom``, gzip-compressed ``070707`` CPIO ``Payload``, and optional ``Scripts``)
and optional Product Archive wrappers with ``Distribution`` XML.
"""

from __future__ import annotations

import os
import time
import xml.etree.ElementTree as ET
from typing import Dict, List, Optional

from .bom import BomEntry, build_bom, parse_bom
from .cpio_odc import OdcEntry, build_odc_cpio, parse_odc_cpio
from .stage import collect_stage, sanitize_script_bytes
from .xar import build_xar, parse_xar


def build_pkg(
    source_dir: str,
    output_pkg: str,
    identifier: str,
    version: str = "1.0.0",
    install_location: str = "/Applications",
    scripts_dir: Optional[str] = None,
    product_archive: bool = False,
    title: Optional[str] = None,
    host_architectures: str = "x86_64,arm64",
    epoch: Optional[int] = None,
) -> int:
    """Create a macOS ``.pkg`` installer from *source_dir* (or directly a ``.app``)."""
    if not identifier.strip():
        raise ValueError("Package identifier cannot be empty")
    ts = int(epoch if epoch is not None else time.time())
    odc_entries: List[OdcEntry] = [OdcEntry(name=".", mode=0o040755, mtime=ts)]
    bom_entries: List[BomEntry] = []
    total_bytes = 0

    for item in collect_stage(source_dir):
        if item.is_dir:
            odc_entries.append(OdcEntry(name=item.rel_path, mode=0o040755, nlink=2, mtime=ts))
            bom_entries.append(BomEntry(path=item.rel_path, mode=0o040755, mtime=ts, is_dir=True))
        elif item.is_symlink:
            tbytes = item.link_target.encode("utf-8")
            odc_entries.append(OdcEntry(name=item.rel_path, mode=0o120777, mtime=ts, data=tbytes))
            bom_entries.append(
                BomEntry(
                    path=item.rel_path,
                    mode=0o120777,
                    size=len(tbytes),
                    mtime=ts,
                    is_symlink=True,
                    link_target=item.link_target,
                )
            )
        else:
            mode = 0o100000 | (item.mode & 0o7777)
            odc_entries.append(OdcEntry(name=item.rel_path, mode=mode, mtime=ts, data=item.data))
            bom_entries.append(BomEntry(path=item.rel_path, mode=mode, size=len(item.data), mtime=ts))
            total_bytes += len(item.data)

    payload = build_odc_cpio(odc_entries, compress_gzip=True)
    bom = build_bom(bom_entries)
    install_kb = max(1, (total_bytes + 1023) // 1024)

    pkg_info_el = ET.Element(
        "pkg-info",
        attrib={
            "format-version": "2",
            "identifier": identifier,
            "version": version,
            "install-location": install_location,
            "auth": "root",
        },
    )
    ET.SubElement(pkg_info_el, "payload", numberOfFiles=str(len(odc_entries)), installKBytes=str(install_kb))
    xar_files: Dict[str, bytes] = {
        "Bom": bom,
        "Payload": payload,
    }

    if scripts_dir and os.path.isdir(scripts_dir):
        scr_entries: List[OdcEntry] = [OdcEntry(name=".", mode=0o040755, mtime=ts)]
        scr_el = ET.SubElement(pkg_info_el, "scripts")
        for fn in sorted(os.listdir(scripts_dir)):
            hp = os.path.join(scripts_dir, fn)
            if not os.path.isfile(hp):
                continue
            with open(hp, "rb") as fh:
                raw = sanitize_script_bytes(fh.read())
            scr_entries.append(OdcEntry(name=fn, mode=0o100755, mtime=ts, data=raw))
            if fn in ("preinstall", "postinstall"):
                ET.SubElement(scr_el, fn, file=f"./{fn}")
        xar_files["Scripts"] = build_odc_cpio(scr_entries, compress_gzip=True)

    pkg_info_xml = b'<?xml version="1.0" encoding="utf-8"?>\n' + ET.tostring(pkg_info_el, encoding="utf-8") + b"\n"
    xar_files["PackageInfo"] = pkg_info_xml

    if product_archive:
        comp_name = f"{identifier}.pkg"
        dist_root = ET.Element("installer-gui-script", minSpecVersion="2")
        ET.SubElement(dist_root, "title").text = title or identifier
        ET.SubElement(
            dist_root,
            "options",
            customize="never",
            require_scripts="false",
            hostArchitectures=host_architectures,
        )
        co = ET.SubElement(dist_root, "choices-outline")
        ET.SubElement(co, "line", choice="default")
        ch = ET.SubElement(dist_root, "choice", id="default", title=title or identifier)
        ET.SubElement(ch, "pkg-ref", id=identifier)
        ET.SubElement(dist_root, "pkg-ref", id=identifier, version=version, auth="root").text = f"#{comp_name}"
        dist_xml = b'<?xml version="1.0" encoding="utf-8"?>\n' + ET.tostring(dist_root, encoding="utf-8") + b"\n"
        out_bytes = build_xar({
            "Distribution": dist_xml,
            f"{comp_name}/Bom": bom,
            f"{comp_name}/PackageInfo": pkg_info_xml,
            f"{comp_name}/Payload": payload,
            **({f"{comp_name}/Scripts": xar_files["Scripts"]} if "Scripts" in xar_files else {}),
        })
    else:
        out_bytes = build_xar(xar_files)

    os.makedirs(os.path.dirname(os.path.abspath(output_pkg)) or ".", exist_ok=True)
    with open(output_pkg, "wb") as fh:
        fh.write(out_bytes)
    return len(out_bytes)


def verify_pkg(pkg_path: str) -> List[str]:
    try:
        with open(pkg_path, "rb") as fh:
            raw = fh.read()
        files, probs = parse_xar(raw)
        if probs:
            return probs
        prefix = ""
        if "Distribution" in files:
            ET.fromstring(files["Distribution"])
            for k in files:
                if k.endswith("/PackageInfo"):
                    prefix = k[:-len("PackageInfo")]
                    break
        for req in ("PackageInfo", "Bom", "Payload"):
            if prefix + req not in files:
                probs.append(f"PKG missing {prefix + req}")
        if probs:
            return probs
        pi_root = ET.fromstring(files[prefix + "PackageInfo"])
        if not pi_root.attrib.get("identifier") or not pi_root.attrib.get("version"):
            probs.append("PackageInfo missing identifier or version attribute")
        bom_info = parse_bom(files[prefix + "Bom"])
        entries = parse_odc_cpio(files[prefix + "Payload"])
        if not entries:
            probs.append("PKG Payload CPIO archive is empty")
        elif bom_info["paths"] != len(entries):
            probs.append(f"PKG Bom path count ({bom_info['paths']}) does not match Payload ({len(entries)})")
        if prefix + "Scripts" in files:
            scr = parse_odc_cpio(files[prefix + "Scripts"])
            if not scr:
                probs.append("PKG Scripts CPIO archive is empty")
        return probs
    except Exception as exc:
        return [str(exc)]
