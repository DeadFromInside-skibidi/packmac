"""
packmac.__main__ — Command-Line Interface
=========================================
    packmac dmg DIR -o app.dmg --volume MyApp
    packmac pkg DIR -o app.pkg --id com.example.app --version 1.0.0
    packmac inspect artifact.dmg|.pkg|.app
    packmac verify artifact.dmg|.pkg|.app
"""

from __future__ import annotations

import argparse
import os
import sys
from typing import List

from . import __version__
from .bom import parse_bom
from .dmg import build_dmg, extract_dmg_payload, verify_dmg
from .macho import inspect_macho_bytes, validate_app_bundle
from .pkg import build_pkg, verify_pkg
from .xar import parse_xar


def _utf8_console() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
        except (AttributeError, ValueError):
            pass


def main(argv: List[str] | None = None) -> None:
    _utf8_console()
    parser = argparse.ArgumentParser(prog="packmac", description="Pure-Python macOS .dmg & .pkg builder and verifier")
    parser.add_argument("--version", action="version", version=f"packmac {__version__}")
    sub = parser.add_subparsers(dest="cmd", required=True)

    pd = sub.add_parser("dmg", help="build a compressed UDIF .dmg from a directory / .app")
    pd.add_argument("source")
    pd.add_argument("-o", "--output", required=True)
    pd.add_argument("--volume", default="PackMac")
    pd.add_argument("--no-applications-link", action="store_true")

    pp = sub.add_parser("pkg", help="build a flat macOS .pkg installer from a directory")
    pp.add_argument("source")
    pp.add_argument("-o", "--output", required=True)
    pp.add_argument("--id", required=True, help="bundle identifier (e.g. com.example.app)")
    pp.add_argument("--version", dest="pkg_version", default="1.0.0")
    pp.add_argument("--install-location", default="/Applications")
    pp.add_argument("--scripts", help="optional directory containing preinstall/postinstall scripts")
    pp.add_argument("--product", action="store_true", help="wrap as a Distribution product archive")
    pp.add_argument("--title", help="installer title (for --product)")

    pi = sub.add_parser("inspect", help="inspect a .dmg, .pkg, .app, or Mach-O binary")
    pi.add_argument("target")

    pv = sub.add_parser("verify", help="verify .dmg, .pkg, or .app structural integrity")
    pv.add_argument("target")

    args = parser.parse_args(argv)
    try:
        if args.cmd == "dmg":
            sz = build_dmg(
                args.source,
                args.output,
                volume_name=args.volume,
                include_applications_link=not args.no_applications_link,
            )
            print(f"✓ Built UDIF DMG: {args.output} ({sz:,} B)")
            sys.exit(0)
        elif args.cmd == "pkg":
            sz = build_pkg(
                args.source,
                args.output,
                identifier=args.id,
                version=args.pkg_version,
                install_location=args.install_location,
                scripts_dir=args.scripts,
                product_archive=args.product,
                title=args.title,
            )
            print(f"✓ Built macOS PKG: {args.output} ({sz:,} B)")
            sys.exit(0)
        elif args.cmd == "inspect":
            t = args.target
            if os.path.isdir(t):
                probs = validate_app_bundle(t)
                print(f"App bundle: {t}")
                print("✓ valid .app bundle" if not probs else "\n".join(f"✗ {p}" for p in probs))
                sys.exit(1 if probs else 0)
            ext = os.path.splitext(t)[1].lower()
            with open(t, "rb") as fh:
                raw = fh.read()
            if ext == ".dmg":
                _disk, hfs = extract_dmg_payload(raw)
                print(f"UDIF DMG: volume={hfs['volume_name']!r}, files={hfs['file_count']}, folders={hfs['folder_count']}")
                for p, (m, d) in sorted(hfs["files"].items()):  # type: ignore[union-attr]
                    print(f"  {oct(m)}  {len(d):>10,} B  {p}")
            elif ext == ".pkg":
                files, probs = parse_xar(raw)
                print(f"XAR PKG: {len(files)} entries")
                for k, v in sorted(files.items()):
                    print(f"  {k:<36} {len(v):>10,} B")
                for p in probs:
                    print(f"✗ {p}", file=sys.stderr)
                sys.exit(1 if probs else 0)
            else:
                info = inspect_macho_bytes(raw)
                print(f"{info['format']}: arches={', '.join(info['arches'])}")  # type: ignore[arg-type]
            sys.exit(0)
        elif args.cmd == "verify":
            t = args.target
            if os.path.isdir(t):
                probs = validate_app_bundle(t)
            elif t.lower().endswith(".dmg"):
                probs = verify_dmg(t)
            elif t.lower().endswith(".pkg"):
                probs = verify_pkg(t)
            else:
                raise ValueError(f"Unsupported target type: {t}")
            for p in probs:
                print(f"✗ {p}", file=sys.stderr)
            if not probs:
                print("✓ verification passed")
            sys.exit(1 if probs else 0)
    except (OSError, ValueError) as exc:
        print(f"✗ {exc}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
