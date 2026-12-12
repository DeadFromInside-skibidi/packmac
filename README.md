<div align="center">

# 🍏 PackMac

### Pure-Python macOS `.dmg`, `.pkg` & `.app` Bundle Builder and Verifier

*Build compressed UDIF `.dmg` disk images (HFS+ inside) and flat XAR `.pkg` installers on Windows or Linux — without `hdiutil`, `pkgbuild`, or a Mac*

[![CI](https://github.com/DeadFromInside-skibidi/packmac/actions/workflows/ci.yml/badge.svg)](https://github.com/DeadFromInside-skibidi/packmac/actions/workflows/ci.yml)
[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)](https://python.org)
[![macOS Packaging](https://img.shields.io/badge/Domain-macOS%20DMG%20%2F%20PKG-333333?logo=apple&logoColor=white)](#)
[![Zero Dependencies](https://img.shields.io/badge/Dependencies-Pure%20Stdlib-2ea44f)](#)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

[Plain-English Guide](#-plain-english-guide) · [Why PackMac?](#-why-packmac) · [Architecture](#-architecture-explained) · [Core Logic](#-core-logic-explained) · [How to Use](#-how-to-use) · [CLI Reference](#-cli-reference) · [CI Recipe](#-github-actions-ci-recipe) · [FAQ](#-troubleshooting--faq)

</div>

---

## 🌍 Plain-English Guide

Say you cross-compiled a macOS app (`.app` folder) from Windows or Linux using Go, Rust, Zig, Godot, or Qt. You'd think distributing it as a clean `.dmg` (where users drag your app to `/Applications`) or `.pkg` installer is simple — except Apple's tools (`hdiutil`, `pkgbuild`, `productbuild`, `mkbom`) **only exist on macOS**. Worse, copying `.app` bundles on Windows NTFS wipes the Linux/macOS `+x` "runnable" flag inside `Contents/MacOS/`, so macOS users see *"damaged or cannot be opened"*.

**PackMac** builds Apple's `.dmg` disk images and `.pkg` installers cleanly from raw binary specs in Python — automatically restoring `+x` permissions on executables and verifying every checksum and file tree offline.

---

## 💡 Why PackMac?

| macOS-Only Workflow | PackMac |
|---|---|
| Rent a macOS CI runner just for `hdiutil create` or `pkgbuild` | Builds compressed UDIF `.dmg` and flat XAR `.pkg` directly on Windows, Linux, or macOS |
| Staging `.app` on NTFS drops `+x` permissions on `Contents/MacOS/*` | Detects Mach-O (`0xFEEDFACE` / `0xFEEDFACF` / `0xCAFEBABE`) & `#!` scripts and sets `0755` automatically |
| Corrupt archive headers aren't caught until tested on a Mac | Built-in `packmac verify` parses & checks UDIF `koly`/`mish`, HFS+ B-trees, XAR SHA-1 TOC, `BOMStore`, & CPIO |

---

## 🏗️ Architecture Explained

```mermaid
flowchart LR
    APP["MyApp.app Stage"] --> MAC["packmac.macho<br/>Info.plist + Mach-O Check<br/>Auto +x on Executables"]
    MAC -->|packmac dmg| HFS["packmac.hfsplus<br/>TN1150 Header + Bitmap +<br/>Multi-Leaf Catalog B-Tree"]
    HFS --> DMG["packmac.dmg<br/>zlib blkx mish Plist +<br/>CRC32 + koly Trailer (.dmg)"]
    MAC -->|packmac pkg| PKP["packmac.cpio_odc + bom<br/>gzipped 070707 Payload +<br/>Apple BOMStore + PackageInfo"]
    PKP --> PKG["packmac.xar + pkg<br/>xar! Container + Optional<br/>Distribution XML (.pkg)"]
```

| Module | Responsibility |
|---|---|
| `packmac/stage.py` | Shared `.app`/staging collector preserving `*.app/` root folders, `.framework` symlinks, host `+x` bits, and BOM/CRLF script cleanup |
| `packmac/hfsplus.py` | TN1150 HFS+ (`H+` v4) volume builder & reader (primary/backup headers, allocation bitmap, empty extents, multi-level catalog B-tree) |
| `packmac/dmg.py` | Apple UDIF `.dmg` compressor (`CHUNK_ZERO` / `CHUNK_ZLIB` / `CHUNK_RAW` `mish` chunks, `blkx` XML plist, `koly` 512B trailer, CRC-32) |
| `packmac/cpio_odc.py` | POSIX ASCII `070707` (`odc`) CPIO + gzip archiver & parser for `.pkg` `Payload` and `Scripts` |
| `packmac/bom.py` | Apple big-endian `BOMStore` (`BomInfo`, `Paths` B-tree, `HLIndex`, `VIndex`, `Size64`) writer & parser |
| `packmac/xar.py` | Apple `xar!` (eXtensible ARchive) envelope writer & verifier with TOC, archived, and extracted checksums |
| `packmac/pkg.py` | Component `.pkg` and `--product` `Distribution` product archive builder & verifier |
| `packmac/macho.py` | Thin 32/64-bit Mach-O + `0xCAFEBABE` Universal Fat inspector & `.app` bundle validator (`CFBundleExecutable` binary check) |
| `packmac/inspector.py` | Unified `.dmg`, `.pkg`, `.app`, and Mach-O inspection helper |
| `packmac/gui.py` | Desktop Tkinter (`ttk`) GUI multitool (`packmac gui` / `packmac-gui`) |

---

## ⚙️ Core Logic Explained

1. **HFS+ (TN1150) Volume & B-Tree Layout (`packmac.hfsplus`)**: Maps files, directories, and symlinks (like `/Applications`) to Catalog Node IDs (`CNID >= 16`), packs big-endian UTF-16BE sorted catalog leaf records (spanning multiple 8 KiB leaf nodes + level-2 index node automatically when item counts grow), updates the MSB-first allocation bitmap, and mirrors the 512-byte Volume Header to block `total_blocks - 1`.
2. **UDIF Chunked Compression (`packmac.dmg`)**: Splits the HFS+ disk into 1 MiB sector runs (`DEFAULT_CHUNK_SECTORS = 2048`), encoding zero blocks as `CHUNK_ZERO` and data runs as `CHUNK_ZLIB` (zlib level 6), serializing the `mish` chunk descriptor table into a base64 `blkx` resource-fork plist, and computing both data and master CRC-32 checksums inside the trailing 512-byte `koly` header.
3. **Flat `.pkg` XAR + BOMStore (`packmac.pkg`)**: Writes file payloads as a gzipped POSIX `070707` `odc` CPIO (`Payload`), constructs an Apple `BOMStore` path B-tree (`Bom`), formats `PackageInfo` (and optional `Distribution` XML under `--product`), and wraps all streams in an SHA-1 verified `xar!` archive.

> [!NOTE]
> Output structures are verified with PackMac's own spec-based HFS+, UDIF, XAR, `BOMStore`, and `070707` CPIO parsers on Windows; test mounting/installing on macOS when shipping production signed releases.

---

## 🚀 How to Use

```powershell
pip install git+https://github.com/DeadFromInside-skibidi/packmac

# 1. Inspect .app structure & Mach-O architectures
packmac inspect dist\stage\MyApp.app

# 2. Build a compressed UDIF .dmg with /Applications symlink
packmac dmg dist\stage -o dist\MyApp.dmg --volume "MyApp"

# 3. Build a flat .pkg component or GUI Product Archive (--product)
packmac pkg dist\stage -o dist\MyApp.pkg --id com.example.myapp --version 1.2.0 --product --title "MyApp Installer"

# 4. Verify checksums, B-trees & payloads (or launch the desktop GUI)
packmac verify dist\MyApp.dmg
packmac verify dist\MyApp.pkg
packmac gui
```

*(If `packmac` is not on Windows `PATH`, run `python -m packmac ...` instead.)*

<details>
<summary>📋 Sample Output (<code>packmac dmg</code>, <code>pkg</code> &amp; <code>inspect</code>)</summary>

```text
App bundle: dist\stage\Smoke.app
✓ valid .app bundle
✓ Built UDIF DMG: dist\Smoke.dmg (2,553 B)
✓ verification passed
UDIF DMG: volume='SmokeApp', files=3, folders=3
  0o120777          13 B  /Applications
  0o100644         310 B  /Smoke.app/Contents/Info.plist
  0o100755          72 B  /Smoke.app/Contents/MacOS/Smoke
✓ Built macOS PKG: dist\Smoke.pkg (2,929 B)
✓ verification passed
XAR PKG: 4 entries
  Distribution                                448 B
  com.example.smoke.pkg/Bom                 1,360 B
  com.example.smoke.pkg/PackageInfo           219 B
  com.example.smoke.pkg/Payload               394 B
```

</details>

---

## 📖 CLI Reference

| Command | Options | Purpose |
|---|---|---|
| `packmac dmg <source>` | `-o <out.dmg>` *(req)*, `--volume <name>`, `--no-applications-link` | Build compressed UDIF `.dmg` wrapping an HFS+ volume (preserves `*.app/` when passed directly) |
| `packmac pkg <source>` | `-o <out.pkg>` *(req)*, `--id <bundle-id>` *(req)*, `--version`, `--install-location`, `--scripts <dir>`, `--product`, `--title`, `--arch` | Build flat `.pkg` installer (`--product` emits `Distribution` product archive) |
| `packmac inspect <target>` | `--json` | Inspect `.dmg` HFS+ entries/modes, `.pkg` XAR streams, `.app` bundle, or Mach-O headers |
| `packmac verify <target>` | `--json` | Verify `.dmg`, `.pkg`, or `.app` structural integrity and checksums (exits `1` on error) |
| `packmac gui` | — | Launch the Windows/macOS/Linux Tkinter GUI multitool |

---

## 🤖 GitHub Actions CI Recipe

```yaml
- name: Package macOS .dmg and .pkg artifacts on Ubuntu
  run: |
    pip install git+https://github.com/DeadFromInside-skibidi/packmac
    packmac verify build/mac-stage/MyApp.app
    packmac dmg build/mac-stage -o dist/MyApp-macOS.dmg --volume "MyApp"
    packmac pkg build/mac-stage -o dist/MyApp-macOS.pkg --id com.example.myapp --version 1.0.0 --product
    packmac verify dist/MyApp-macOS.dmg
    packmac verify dist/MyApp-macOS.pkg
```

---

## 🛠️ Troubleshooting & FAQ

<details>
<summary><strong>Does PackMac handle Apple code signing and notarization?</strong></summary>

No — Apple `codesign` and `notarytool` require Apple cryptographic tooling and Apple Developer notarization services. Unsigned apps trigger Gatekeeper on macOS until signed/notarized or explicitly approved by the user (`xattr -cr` / Right-click → Open).

</details>

---

## 🧪 Development & Testing

```powershell
git clone https://github.com/DeadFromInside-skibidi/packmac
cd packmac
pip install -e .
python -m unittest discover -s tests -v
```

## 📄 License

[MIT](LICENSE)
