"""Offline binary format & round-trip tests for packmac."""

from __future__ import annotations

import contextlib
import io
import json
import os
import plistlib
import shutil
import struct
import tempfile
import unittest

from packmac.__main__ import main as cli_main
from packmac.bom import BomEntry, build_bom, parse_bom
from packmac.cpio_odc import OdcEntry, build_odc_cpio, parse_odc_cpio
from packmac.dmg import build_dmg, extract_dmg_payload, verify_dmg
from packmac.hfsplus import HfsEntry, build_hfsplus, parse_hfsplus
from packmac.inspector import inspect_target
from packmac.macho import inspect_app_bundle, inspect_macho_bytes, validate_app_bundle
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
            OdcEntry(name=".hiddenrc", mode=0o100644, data=b"k=v"),
        ]
        packed = build_odc_cpio(entries, compress_gzip=True)
        parsed = parse_odc_cpio(packed)
        self.assertEqual([e.name for e in parsed], [".", "./.hiddenrc", "./MyApp.app/Contents/MacOS/MyApp"])
        self.assertEqual(parsed[2].mode & 0o777, 0o755)
        self.assertEqual(parsed[2].data, b"bin")

        # Missing intermediate dir in BomEntry list is synthesized automatically
        bom = build_bom([
            BomEntry(path="MyApp.app/Contents/MacOS/MyApp", mode=0o100755, size=3),
            BomEntry(path=".hiddenrc", mode=0o100644, size=3),
        ])
        binfo = parse_bom(bom)
        self.assertEqual(binfo["paths"], 6)  # ., .hiddenrc, MyApp.app, Contents, MacOS, MyApp

    def test_macho_fat_vs_java_class_and_app_validation(self):
        # Java .class starts with 0xCAFEBABE + minor=0, major=61 (nfat=61 > 20)
        java_class = struct.pack(">IHH", 0xCAFEBABE, 0, 61) + bytes(40)
        with self.assertRaises(ValueError):
            inspect_macho_bytes(java_class)

        # Valid 2-slice Universal Fat Mach-O
        slice1 = _fake_macho64()
        fat = (
            struct.pack(">II", 0xCAFEBABE, 2)
            + struct.pack(">IIIII", 0x01000007, 3, 48, len(slice1), 14)
            + struct.pack(">IIIII", 0x0100000C, 0, 48, len(slice1), 14)
            + slice1
        )
        finfo = inspect_macho_bytes(fat)
        self.assertEqual(finfo["arches"], ["x86_64", "arm64"])

        # App bundle with non-Mach-O executable fails validation
        bad_app = os.path.join(self.tmp, "Bad.app")
        os.makedirs(os.path.join(bad_app, "Contents", "MacOS"))
        with open(os.path.join(bad_app, "Contents", "Info.plist"), "wb") as fh:
            plistlib.dump({"CFBundleIdentifier": "com.example.bad", "CFBundleExecutable": "Bad"}, fh)
        with open(os.path.join(bad_app, "Contents", "MacOS", "Bad"), "wb") as fh:
            fh.write(b"MZ_NOT_MACHO")
        probs = validate_app_bundle(bad_app)
        self.assertTrue(any("not Mach-O" in p for p in probs))

    def test_hfsplus_multinode_and_udif_dmg_roundtrip(self):
        entries = [HfsEntry(path=f"/res/item-{i:04d}.txt", data=f"data-{i}".encode(), mode=0o644) for i in range(180)]
        entries.append(HfsEntry(path="/MyApp.app/Contents/MacOS/MyApp", data=_fake_macho64(), mode=0o755))
        entries.append(HfsEntry(path="/Applications", is_symlink=True, link_target="/Applications"))
        hfs = build_hfsplus(entries, volume_name="TestVol", epoch=1700000000)
        parsed = parse_hfsplus(hfs)
        self.assertEqual(parsed["volume_name"], "TestVol")
        self.assertEqual(parsed["file_count"], 182)
        self.assertEqual(parsed["files"]["/res/item-0179.txt"][1], b"data-179")
        self.assertEqual(parsed["files"]["/MyApp.app/Contents/MacOS/MyApp"][0] & 0o777, 0o755)
        self.assertEqual(parsed["symlinks"]["/Applications"], "/Applications")

        # Build DMG directly from MyApp.app path (must preserve MyApp.app/ root folder!)
        app_dir = os.path.join(self.tmp, "MyApp.app")
        macos_dir = os.path.join(app_dir, "Contents", "MacOS")
        os.makedirs(macos_dir)
        with open(os.path.join(app_dir, "Contents", "Info.plist"), "wb") as fh:
            plistlib.dump(
                {"CFBundleIdentifier": "com.example.myapp", "CFBundleExecutable": "MyApp", "CFBundleShortVersionString": "1.0.0"},
                fh,
            )
        with open(os.path.join(macos_dir, "MyApp"), "wb") as fh:
            fh.write(_fake_macho64())

        ares = inspect_app_bundle(app_dir)
        self.assertEqual(ares["problems"], [])
        self.assertEqual(ares["arches"], ["arm64"])

        dmg_path = os.path.join(self.tmp, "MyApp.dmg")
        build_dmg(app_dir, dmg_path, volume_name="MyApp", epoch=1700000000)
        self.assertEqual(verify_dmg(dmg_path), [])
        with open(dmg_path, "rb") as fh:
            _raw, hinfo = extract_dmg_payload(fh.read())
        self.assertIn("/MyApp.app/Contents/MacOS/MyApp", hinfo["files"])
        self.assertEqual(hinfo["files"]["/MyApp.app/Contents/MacOS/MyApp"][0] & 0o777, 0o755)

    def test_pkg_component_product_and_cli(self):
        app_dir = os.path.join(self.tmp, "MyApp.app")
        macos_dir = os.path.join(app_dir, "Contents", "MacOS")
        os.makedirs(macos_dir)
        with open(os.path.join(app_dir, "Contents", "Info.plist"), "wb") as fh:
            plistlib.dump(
                {"CFBundleIdentifier": "com.example.myapp", "CFBundleExecutable": "MyApp", "CFBundleVersion": "1.2.3"},
                fh,
            )
        with open(os.path.join(macos_dir, "MyApp"), "wb") as fh:
            fh.write(_fake_macho64())
        scr = os.path.join(self.tmp, "scripts")
        os.makedirs(scr)
        with open(os.path.join(scr, "postinstall"), "wb") as fh:
            fh.write(b"\xef\xbb\xbf#!/bin/sh\r\nexit 0\r\n")

        comp_pkg = os.path.join(self.tmp, "comp.pkg")
        build_pkg(app_dir, comp_pkg, identifier="com.example.myapp", version="1.2.3", scripts_dir=scr, epoch=1700000000)
        self.assertEqual(verify_pkg(comp_pkg), [])
        with open(comp_pkg, "rb") as fh:
            files, probs = parse_xar(fh.read())
        self.assertEqual(probs, [])
        self.assertIn("Scripts", files)
        scr_entries = parse_odc_cpio(files["Scripts"])
        self.assertEqual(scr_entries[1].data, b"#!/bin/sh\nexit 0\n")

        # Direct .app input preserves MyApp.app/ inside Payload
        payload_entries = parse_odc_cpio(files["Payload"])
        self.assertTrue(any(e.name == "./MyApp.app/Contents/MacOS/MyApp" for e in payload_entries))

        prod_pkg = os.path.join(self.tmp, "prod.pkg")
        build_pkg(app_dir, prod_pkg, identifier="com.example.myapp", version="1.2.3", product_archive=True, title="My App", epoch=1700000000)
        self.assertEqual(verify_pkg(prod_pkg), [])
        with open(prod_pkg, "rb") as fh:
            pfiles, pprobs = parse_xar(fh.read())
        self.assertEqual(pprobs, [])
        self.assertIn("Distribution", pfiles)

        # CLI inspect --json & verify --json
        jbuf = io.StringIO()
        with self.assertRaises(SystemExit) as cm:
            with contextlib.redirect_stdout(jbuf):
                cli_main(["inspect", prod_pkg, "--json"])
        self.assertEqual(cm.exception.code, 0)
        ins = json.loads(jbuf.getvalue())
        self.assertEqual(ins["kind"], "pkg")
        self.assertTrue(ins["is_product_archive"])
        self.assertEqual(inspect_target(prod_pkg)["bom"]["paths"], len(payload_entries))

        import packmac.gui  # noqa: F401


if __name__ == "__main__":
    unittest.main()
