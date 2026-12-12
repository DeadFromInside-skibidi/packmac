"""
packmac.__main__ — Command-Line Interface
=========================================
    packmac dmg DIR -o app.dmg --volume MyApp
    packmac pkg DIR -o app.pkg --id com.example.app --version 1.0.0
    packmac inspect artifact.dmg|.pkg|.app|macho [--json]
    packmac verify artifact.dmg|.pkg|.app [--json]
    packmac gui
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from typing import List

from . import __version__
from .dmg import build_dmg, verify_dmg
from .inspector import inspect_target
from .macho import inspect_app_bundle
from .pkg import build_pkg, verify_pkg


def _utf8_console() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
        except (AttributeError, ValueError):
            pass


def main(argv: List[str] | None = None) -> None:
    _utf8_console()
    parser = argparse.ArgumentParser(prog="packmac", description="Pure-Python macOS .dmg, .pkg & .app builder and verifier")
    parser.add_argument("--version", action="version", version=f"packmac {__version__}")
    sub = parser.add_subparsers(dest="cmd", required=True)

    pd = sub.add_parser("dmg", help="build a compressed UDIF .dmg from a directory / .app")
    pd.add_argument("source")
    pd.add_argument("-o", "--output", required=True)
    pd.add_argument("--volume", default="PackMac")
    pd.add_argument("--no-applications-link", action="store_true")

    pp = sub.add_parser("pkg", help="build a flat macOS .pkg installer from a directory / .app")
    pp.add_argument("source")
    pp.add_argument("-o", "--output", required=True)
    pp.add_argument("--id", required=True, help="bundle identifier (e.g. com.example.app)")
    pp.add_argument("--version", dest="pkg_version", default="1.0.0")
    pp.add_argument("--install-location", default="/Applications")
    pp.add_argument("--scripts", help="optional directory containing preinstall/postinstall scripts")
    pp.add_argument("--product", action="store_true", help="wrap as a Distribution product archive")
    pp.add_argument("--title", help="installer title (for --product)")
    pp.add_argument("--arch", default="x86_64,arm64", help="hostArchitectures for --product Distribution XML")

    pi = sub.add_parser("inspect", help="inspect a .dmg, .pkg, .app, or Mach-O binary")
    pi.add_argument("target")
    pi.add_argument("--json", action="store_true", help="output machine-readable JSON")

    pv = sub.add_parser("verify", help="verify .dmg, .pkg, or .app structural integrity")
    pv.add_argument("target")
    pv.add_argument("--json", action="store_true", help="output machine-readable JSON")

    sub.add_parser("gui", help="launch the desktop Tkinter GUI multitool")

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
                host_architectures=args.arch,
            )
            print(f"✓ Built macOS PKG: {args.output} ({sz:,} B)")
            sys.exit(0)
        elif args.cmd == "inspect":
            res = inspect_target(args.target)
            if args.json:
                print(json.dumps(res, indent=2))
                sys.exit(1 if res.get("problems") else 0)
            kind = res["kind"]
            if kind == "app":
                probs = res["problems"]
                print(f"App bundle: {args.target}")
                if res.get("info"):
                    bi = res["info"]
                    print(f"  Identifier: {bi.get('CFBundleIdentifier')} | Version: {bi.get('CFBundleShortVersionString') or bi.get('CFBundleVersion') or '-'}")
                    print(f"  Executable: {bi.get('CFBundleExecutable')} | Arches: {', '.join(res.get('arches', [])) or '-'}")
                for w in res.get("warnings", []):
                    print(f"  WARNING: {w}", file=sys.stderr)
                print("✓ valid .app bundle" if not probs else "\n".join(f"✗ {p}" for p in probs))
                sys.exit(1 if probs else 0)
            elif kind == "dmg":
                print(f"UDIF DMG: volume={res['volume_name']!r}, files={res['file_count']}, folders={res['folder_count']}")
                for p, (m, sz) in sorted(res["files"].items()):
                    extra = f" -> {res['symlinks'][p]}" if p in res.get("symlinks", {}) else ""
                    print(f"  {oct(m)}  {sz:>10,} B  {p}{extra}")
            elif kind == "pkg":
                kind_label = "Product Archive" if res["is_product_archive"] else "Component PKG"
                print(f"XAR PKG ({kind_label}): {len(res['xar_entries'])} streams")
                for k, sz in sorted(res["xar_entries"].items()):
                    print(f"  {k:<36} {sz:>10,} B")
                for p in res.get("problems", []):
                    print(f"✗ {p}", file=sys.stderr)
                sys.exit(1 if res.get("problems") else 0)
            else:
                print(f"{res['format']}: arches={', '.join(res['arches'])}")
            sys.exit(0)
        elif args.cmd == "verify":
            t = args.target
            warnings: List[str] = []
            if os.path.isdir(t):
                ares = inspect_app_bundle(t)
                probs = list(ares["problems"])
                warnings = list(ares["warnings"])
            elif t.lower().endswith(".dmg"):
                probs = verify_dmg(t)
            elif t.lower().endswith(".pkg"):
                probs = verify_pkg(t)
            else:
                raise ValueError(f"Unsupported target type: {t}")
            if args.json:
                print(json.dumps({"target": t, "ok": not probs, "problems": probs, "warnings": warnings}, indent=2))
            else:
                for w in warnings:
                    print(f"! {w}", file=sys.stderr)
                for p in probs:
                    print(f"✗ {p}", file=sys.stderr)
                if not probs:
                    print("✓ verification passed")
            sys.exit(1 if probs else 0)
        elif args.cmd == "gui":
            from .gui import launch_gui
            launch_gui()
    except (OSError, ValueError) as exc:
        print(f"✗ {exc}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
