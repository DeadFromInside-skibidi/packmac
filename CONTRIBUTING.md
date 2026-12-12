# Contributing to PackMac

Thanks for helping improve **PackMac**! Every change should keep `.dmg`, `.pkg`, and `.app` generation and verification deterministic, pure-Python, and runnable directly on Windows, Linux, and macOS.

---

## Local Development Setup

```powershell
git clone https://github.com/DeadFromInside-skibidi/packmac
cd packmac
python -m venv .venv
.venv\Scripts\activate
pip install -e .
python -m unittest discover -s tests -v
```

---

## Codebase Map

| Module | Responsibility |
|---|---|
| `packmac/stage.py` | Shared `.app`/staging collector preserving `*.app/` root, symlinks, and script LF cleanup |
| `packmac/hfsplus.py` | TN1150 HFS+ volume header, bitmap, Catalog B-tree (multi-leaf + multi-level index) & reader |
| `packmac/dmg.py` | Apple UDIF `.dmg` writer (`zlib` `blkx` chunks, `mish` plist, `koly` trailer, CRC-32) & verifier |
| `packmac/cpio_odc.py` | POSIX ASCII `070707` (`odc`) CPIO + gzip encoder & parser for `.pkg` `Payload`/`Scripts` |
| `packmac/bom.py` | Apple big-endian `BOMStore` (`BomInfo`, `Paths`, empty index trees) writer & parser |
| `packmac/xar.py` | Apple `xar!` archive writer & verifier with TOC/archived/extracted checksums |
| `packmac/pkg.py` | Flat `.pkg` component builder + `--product` `Distribution` product archive builder |
| `packmac/macho.py` | Mach-O 32/64 & `0xCAFEBABE` Universal Fat inspector + `.app` bundle validator |
| `packmac/inspector.py` | Shared `.dmg`/`.pkg`/`.app`/Mach-O inspection helper |
| `packmac/gui.py` | Desktop Tkinter GUI multitool (`packmac gui`) |
| `packmac/__main__.py` | `packmac` CLI (`dmg`, `pkg`, `inspect`, `verify`, `gui`) |

---

## Guidelines

- **Zero external runtime dependencies:** Stick to Python 3.10+ stdlib modules (`struct`, `zlib`, `gzip`, `plistlib`, `xml.etree.ElementTree`).
- **Round-trip verification:** Any change to binary headers, HFS+ B-tree records, BOM structs, or XAR XML should extend `tests/test_packmac.py`.
- **Be honest about macOS verification:** Note clearly in PRs whether `.dmg`/`.pkg` output was verified only against PackMac's parser or also mounted/checked on macOS (`hdiutil` / `pkgutil` / `installer`).
- **Line endings:** Keep `.py`, `.toml`, `.yml`, `.md` files with LF (`\n`) per `.gitattributes`.
