"""Offline binary format & round-trip tests for packmac."""

from __future__ import annotations

import os
import plistlib
import shutil
import struct
import tempfile
import unittest

from packmac.bom import BomEntry, build_bom, parse_bom
from packmac.cpio_odc import OdcEntry, build_odc_cpio, parse_odc_cpio
from packmac.dmg import build_dmg, extract_dmg_payload, verify_dmg
from packmac.hfsplus import HfsEntry, build_hfsplus, parse_hfsplus
from packmac.macho import inspect_macho_bytes, validate_app_bundle
from packmac.pkg import build_pkg, verify_pkg
from packmac.xar import parse_xar


def _fake_macho64() -> bytes:
    return struct.pack("<II", 0xFEEDFACF, 0x0100000C) + bytes(64)


class TestPackMac(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="packmac_test_")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_odc_cpio_and_bom_roundtrip(self):
        entries = [
            OdcEntry(name=".", mode=0o040755),
            OdcEntry(name="MyApp.app/Contents/MacOS/MyApp", mode=0o100755, data=b"bin"),
        ]
        packed = build_odc_cpio(entries, compress_gzip=True)
        parsed = parse_odc_cpio(packed)
        self.assertEqual([e.name for e in parsed], [".", "./MyApp.app/Contents/MacOS/MyApp"])
        self.assertEqual(parsed[1].mode & 0o777, 0o755)
        self.assertEqual(parsed[1].data, b"bin")

        bom = build_bom([
            BomEntry(path="MyApp.app", mode=0o040755, is_dir=True),
            BomEntry(path="MyApp.app/Contents/MacOS/MyApp", mode=0o100755, size=3),
        ])
        binfo = parse_bom(bom)
        self.assertEqual(binfo["paths"], 3)

    def test_hfsplus_multinode_and_udif_dmg_roundtrip(self):
        # Create enough files to exercise multi-leaf HFS+ Catalog B-tree index node too!
        entries = [HfsEntry(path=f"/res/item-{i:04d}.txt", data=f"data-{i}".encode(), mode=0o644) for i in range(180)]
        entries.append(HfsEntry(path="/MyApp.app/Contents/MacOS/MyApp", data=_fake_macho64(), mode=0o755))
        entries.append(HfsEntry(path="/Applications", is_symlink=True, link_target="/Applications"))
        hfs = build_hfsplus(entries, volume_name="TestVol", epoch=1700000000)
        parsed = parse_hfsplus(hfs)
        self.assertEqual(parsed["volume_name"], "TestVol")
        self.assertEqual(parsed["file_count"], 182)
        self.assertEqual(parsed["files"]["/res/item-0179.txt"][1], b"data-179")
        self.assertEqual(parsed["files"]["/MyApp.app/Contents/MacOS/MyApp"][0] & 0o777, 0o755)

        # Build DMG from staged directory on disk
        stage = os.path.join(self.tmp, "stage")
        macos_dir = os.path.join(stage, "MyApp.app", "Contents", "MacOS")
        os.makedirs(macos_dir)
        with open(os.path.join(stage, "MyApp.app", "Contents", "Info.plist"), "wb") as fh:
            plistlib.dump({"CFBundleIdentifier": "com.example.myapp", "CFBundleExecutable": "MyApp"}, fh)
        with open(os.path.join(macos_dir, "MyApp"), "wb") as fh:
            fh.write(_fake_macho64())

        self.assertEqual(validate_app_bundle(os.path.join(stage, "MyApp.app")), [])
        minfo = inspect_macho_bytes(_fake_macho64())
        self.assertEqual(minfo["arches"], ["arm64"])

        dmg_path = os.path.join(self.tmp, "MyApp.dmg")
        build_dmg(stage, dmg_path, volume_name="MyApp", epoch=1700000000)
        self.assertEqual(verify_dmg(dmg_path), [])
        with open(dmg_path, "rb") as fh:
            _raw, hinfo = extract_dmg_payload(fh.read())
        self.assertIn("/MyApp.app/Contents/MacOS/MyApp", hinfo["files"])
        self.assertEqual(hinfo["files"]["/MyApp.app/Contents/MacOS/MyApp"][0] & 0o777, 0o755)

    def test_pkg_component_and_product_archive(self):
        stage = os.path.join(self.tmp, "stage")
        macos_dir = os.path.join(stage, "MyApp.app", "Contents", "MacOS")
        os.makedirs(macos_dir)
        with open(os.path.join(macos_dir, "MyApp"), "wb") as fh:
            fh.write(_fake_macho64())
        scr = os.path.join(self.tmp, "scripts")
        os.makedirs(scr)
        with open(os.path.join(scr, "postinstall"), "wb") as fh:
            fh.write(b"#!/bin/sh\r\nexit 0\r\n")

        comp_pkg = os.path.join(self.tmp, "comp.pkg")
        build_pkg(stage, comp_pkg, identifier="com.example.myapp", version="1.2.3", scripts_dir=scr, epoch=1700000000)
        self.assertEqual(verify_pkg(comp_pkg), [])
        with open(comp_pkg, "rb") as fh:
            files, probs = parse_xar(fh.read())
        self.assertEqual(probs, [])
        self.assertIn("Scripts", files)
        scr_entries = parse_odc_cpio(files["Scripts"])
        self.assertEqual(scr_entries[1].data, b"#!/bin/sh\nexit 0\n")

        prod_pkg = os.path.join(self.tmp, "prod.pkg")
        build_pkg(stage, prod_pkg, identifier="com.example.myapp", version="1.2.3", product_archive=True, title="My App", epoch=1700000000)
        self.assertEqual(verify_pkg(prod_pkg), [])
        with open(prod_pkg, "rb") as fh:
            pfiles, pprobs = parse_xar(fh.read())
        self.assertEqual(pprobs, [])
        self.assertIn("Distribution", pfiles)


if __name__ == "__main__":
    unittest.main()
