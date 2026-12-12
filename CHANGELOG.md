# Changelog

## 0.2.0

### Fixed
- **Direct `.app` bundle packaging (`packmac.stage`)**: Passing `MyApp.app` directly to `packmac dmg` or `packmac pkg` now preserves `MyApp.app/` at the package root instead of spilling `Contents/` into the root.
- **Symlinks & `.framework` bundles (`packmac.stage`, `packmac.dmg`, `packmac.pkg`)**: Preserves file and directory symlinks (`followlinks=False`) instead of skipping or duplicating them, strips UTF-8 BOM + CRLF on scripts, and preserves POSIX host `+x` bits.
- **Dotfile path handling (`packmac.cpio_odc`, `packmac.bom`)**: Replaced `lstrip("./")` with `removeprefix("./")` and synthesized missing intermediate parent directories in `build_bom()`.
- **Mach-O & `.app` validation (`packmac.macho`)**: Disambiguated Universal Fat Mach-O from Java `.class` files on `0xCAFEBABE`, and validated that `CFBundleExecutable` is actually a Mach-O binary or `#!` script.
- **HFS+ & XAR/PKG verification (`packmac.hfsplus`, `packmac.xar`, `packmac.pkg`)**: Added multi-level HFS+ Catalog B-tree index nodes for large volumes, `extracted-checksum` & heap bounds verification in `parse_xar()`, and `Bom`/`Payload`/`Scripts` consistency checks in `verify_pkg()`.

### Added
- **Desktop Tkinter GUI (`packmac.gui`)**: Added `packmac gui` / `packmac-gui` tabbed dialog UI for building `.dmg`/`.pkg` and inspecting/verifying `.dmg`, `.pkg`, `.app`, and Mach-O binaries.
- **CLI enhancements (`packmac.__main__`, `packmac.inspector`)**: Added `--json` output on `inspect` and `verify`, plus `--arch` on `packmac pkg`.

## 0.1.0

Initial public open-source release.

### Added
- Pure-Python HFS+ (TN1150) disk builder & B-tree reader (`packmac.hfsplus`) supporting multi-leaf catalog B-trees, POSIX modes, and symlinks (`/Applications`).
- Apple UDIF `.dmg` compressor, CRC-32 checksummer & payload verifier (`packmac.dmg`).
- POSIX `070707` `odc` CPIO (`packmac.cpio_odc`), Apple `BOMStore` (`packmac.bom`), and `xar!` envelope (`packmac.xar`) writers & verifiers.
- Flat `.pkg` component & `--product` `Distribution` product archive builder (`packmac.pkg`) with automatic executable detection and script LF normalization.
- Mach-O 32/64 & Universal Fat binary inspector and `.app` bundle validator (`packmac.macho`).
- CLI entrypoint `packmac` (`dmg`, `pkg`, `inspect`, `verify`) and offline round-trip test suite (`tests/test_packmac.py`).
