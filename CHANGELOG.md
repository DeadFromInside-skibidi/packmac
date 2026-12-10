# Changelog

## 0.1.0

Initial public open-source release.

### Added
- Pure-Python HFS+ (TN1150) disk builder & B-tree reader (`packmac.hfsplus`) supporting multi-leaf catalog B-trees, POSIX modes, and symlinks (`/Applications`).
- Apple UDIF `.dmg` compressor, CRC-32 checksummer & payload verifier (`packmac.dmg`).
- POSIX `070707` `odc` CPIO (`packmac.cpio_odc`), Apple `BOMStore` (`packmac.bom`), and `xar!` envelope (`packmac.xar`) writers & verifiers.
- Flat `.pkg` component & `--product` `Distribution` product archive builder (`packmac.pkg`) with automatic executable detection and script LF normalization.
- Mach-O 32/64 & Universal Fat binary inspector and `.app` bundle validator (`packmac.macho`).
- CLI entrypoint `packmac` (`dmg`, `pkg`, `inspect`, `verify`) and offline round-trip test suite (`tests/test_packmac.py`).
