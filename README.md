<div align="center">

# 🍏 PackMac

### Pure-Python macOS `.dmg`, `.pkg` & `.app` Bundle Builder and Verifier

*Build compressed UDIF `.dmg` disk images (HFS+ inside) and flat XAR `.pkg` installers on Windows or Linux — without `hdiutil`, `pkgbuild`, or a Mac*

[![CI](https://github.com/DeadFromInside-skibidi/packmac/actions/workflows/ci.yml/badge.svg)](https://github.com/DeadFromInside-skibidi/packmac/actions/workflows/ci.yml)
[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)](https://python.org)
[![Platform: Windows | Linux | macOS](https://img.shields.io/badge/Platform-Windows%20%7C%20Linux%20%7C%20macOS-0078D6)](#)
[![Zero Dependencies](https://img.shields.io/badge/Dependencies-Pure%20Stdlib-2ea44f)](#)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

</div>

---

## 💡 What Problem Does PackMac Solve?

Indie developers cross-compiling macOS software from Windows or Linux (using Go, Rust, Zig, Godot, Qt, or Electron/asset staging) hit a wall at packaging time:

- Apple's `hdiutil`, `pkgbuild`, `productbuild`, and `mkbom` only run on macOS.
- Extracting or staging `.app` bundles on Windows NTFS strips executable `+x` permissions inside `Contents/MacOS/`, turning binaries into non-launchable files on macOS.

**PackMac** implements Apple's packaging formats directly in pure Python (zero third-party runtime dependencies):
- **UDIF `.dmg`**: zlib-compressed `blkx` `mish` chunks + `koly` trailer + CRC-32 checksums wrapping a complete **HFS+ (TN1150)** volume with multi-leaf B-tree catalog support, restored POSIX `+x` permissions, and an `/Applications` symlink.
- **Flat `.pkg`**: XAR (`xar!`) archive containing `PackageInfo` XML, Apple `BOMStore` (`Bom`), gzip-compressed POSIX `070707` `odc` CPIO `Payload`, optional LF-normalized `Scripts` (`preinstall`/`postinstall`), and optional `Distribution` product archive wrapper (`--product`).
- **`.app` & Mach-O Inspector**: validates `Contents/Info.plist`, `CFBundleExecutable`, and Mach-O / Universal Fat CPU architectures (`x86`, `x86_64`, `arm64`).

### 🎯 Who Is PackMac For?
- **Cross-platform indie developers** building `.dmg` or `.pkg` artifacts directly from Windows/Linux machines or `ubuntu-latest` CI runners.
- **Game engine & CLI tool authors** packaging universal or `arm64`/`x86_64` macOS binaries without spinning up paid macOS runners just for archive creation.

---

## ✨ Format Support Matrix

| Artifact | Underlying Standards Implemented |
|---|---|
| 💿 **UDIF `.dmg`** | Primary & Alternate HFS+ (`H+` v4) Volume Headers, allocation bitmap, empty Extents B-tree, multi-leaf/index Catalog B-tree, resource-fork `blkx` XML plist (`mish` chunks), `koly` trailer, CRC-32 verification |
| 📦 **Flat `.pkg`** | Apple `xar!` container (SHA-1 TOC + heap checksums), big-endian `BOMStore` (`BomInfo`, `Paths`, `HLIndex`, `VIndex`, `Size64`), gzipped ASCII `070707` `odc` CPIO payload, `PackageInfo` XML, CRLF-safe `Scripts` |
| 🧩 **Product Archive `.pkg`** | Wraps component payload inside `<installer-gui-script minSpecVersion="2">` (`Distribution` XML) + `<pkg>` subpaths for Installer GUI compatibility |
| 🍎 **`.app` & Mach-O** | Parses `Info.plist`, checks `CFBundleIdentifier` & `CFBundleExecutable`, inspects thin 32/64-bit Mach-O and `0xCAFEBABE` Universal Fat headers |

---

## ⚡ Quick Start

### 1. Install

```powershell
pip install git+https://github.com/DeadFromInside-skibidi/packmac
```

*(Pure Python stdlib — Python 3.10+ on Windows, Linux, or macOS.)*

> 💡 If `packmac` isn't recognized on Windows, your Python `Scripts` folder is not on `PATH`; run `python -m packmac` instead.

### 2. Package & Verify

```powershell
# Validate an .app bundle staged on Windows/Linux
packmac inspect dist\mac-stage\MyApp.app

# Build a compressed UDIF .dmg (with /Applications drag-install symlink)
packmac dmg dist\mac-stage -o dist\MyApp.dmg --volume "MyApp"

# Build a flat component .pkg or GUI product archive (--product)
packmac pkg dist\mac-stage -o dist\MyApp.pkg --id com.example.myapp --version 1.2.0 --product --title "MyApp Installer"

# Inspect contents or verify headers/checksums
packmac inspect dist\MyApp.dmg
packmac verify dist\MyApp.pkg
```

---

## 📖 CLI Reference

| Command | Options | Purpose |
|---|---|---|
| `packmac dmg <source>` | `-o <out.dmg>` *(required)*, `--volume <name>`, `--no-applications-link` | Package `<source>` into a zlib-compressed UDIF `.dmg` wrapping an HFS+ volume |
| `packmac pkg <source>` | `-o <out.pkg>` *(required)*, `--id <bundle-id>` *(required)*, `--version <ver>`, `--install-location <path>`, `--scripts <dir>`, `--product`, `--title <name>` | Build a flat `.pkg` installer (`--product` wraps with `Distribution` XML) |
| `packmac inspect <target>` | — | Inspect `.dmg` files/modes, `.pkg` XAR entries, `.app` validity, or Mach-O architectures |
| `packmac verify <target>` | — | Verify `.dmg`, `.pkg`, or `.app` structural integrity and checksums (exits `1` on errors) |

---

## 🧪 Development & Testing

```powershell
git clone https://github.com/DeadFromInside-skibidi/packmac
cd packmac
pip install -e .
python -m unittest discover -s tests -v
```

Tests exercise POSIX `070707` `odc` CPIO round-trips, `BOMStore` parsing, 180+ entry multi-leaf HFS+ B-tree + UDIF `.dmg` extraction, Mach-O / `.app` validation, component `.pkg`, scripts CRLF → LF normalization, and `--product` `Distribution` `.pkg` verification.

---

## ⚠️ Limitations & Verification Scope

- Does **not** perform Apple code signing or notarization (`codesign` / `notarytool` require Apple cryptographic tooling and Apple Developer notarization services); Gatekeeper on macOS requires user approval or subsequent signing for unsigned binaries.
- All structural tests on Windows/Linux validate output using PackMac's own spec-based UDIF, HFS+, XAR, `BOMStore`, and `070707` CPIO parsers; when distributing signed end-user releases, mount/test on macOS (`hdiutil verify` / `installer`) before release.

---

## 📄 License

[MIT](LICENSE)
