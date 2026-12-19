"""
packmac.gui — Lightweight Desktop Tkinter Multitool
=====================================================
Provides a clean, Windows-10-style tabbed dialog UI (``ttk``) for:
1. Building macOS ``.dmg`` (UDIF + HFS+) and ``.pkg`` (XAR + BOM + CPIO) artifacts
2. Inspecting & verifying ``.dmg``, ``.pkg``, ``.app`` bundles, and Mach-O binaries
"""

from __future__ import annotations

import os
import re
import sys
import traceback
from typing import List

from . import __version__
from .dmg import build_dmg, verify_dmg
from .inspector import inspect_target
from .pkg import build_pkg, verify_pkg


def launch_gui() -> None:
    """Launch the Tkinter desktop GUI for PackMac."""
    try:
        import tkinter as tk
        from tkinter import filedialog, messagebox, ttk
    except ImportError as exc:  # pragma: no cover
        raise RuntimeError(
            "Tkinter is not available in this Python installation; use the CLI commands instead."
        ) from exc

    root = tk.Tk()
    root.title(f"PackMac {__version__} — Pure-Python macOS .dmg & .pkg Builder")
    root.geometry("820x590")
    root.minsize(720, 500)

    style = ttk.Style(root)
    for theme in ("vista", "xpnative", "clam"):
        if theme in style.theme_names():
            style.theme_use(theme)
            break

    status_var = tk.StringVar(value="Ready")
    nb = ttk.Notebook(root)
    nb.pack(fill="both", expand=True, padx=10, pady=(10, 4))

    # ------------------------------------------------------------------ #
    # Tab 1: Build .dmg & .pkg
    # ------------------------------------------------------------------ #
    tab_build = ttk.Frame(nb, padding=10)
    nb.add(tab_build, text="Build .dmg / .pkg")

    src_var = tk.StringVar()
    out_dir_var = tk.StringVar(value="dist")
    vol_var = tk.StringVar(value="MyApp")
    id_var = tk.StringVar(value="com.example.myapp")
    ver_var = tk.StringVar(value="1.0.0")
    loc_var = tk.StringVar(value="/Applications")
    title_var = tk.StringVar(value="MyApp Installer")
    scripts_var = tk.StringVar()
    arch_var = tk.StringVar(value="x86_64,arm64")

    make_dmg = tk.BooleanVar(value=True)
    make_pkg = tk.BooleanVar(value=True)
    apps_link = tk.BooleanVar(value=True)
    product_arch = tk.BooleanVar(value=True)

    def _log(msg: str) -> None:
        log_box.configure(state="normal")
        log_box.insert("end", msg + "\n")
        log_box.see("end")
        log_box.configure(state="disabled")

    cfg = ttk.LabelFrame(tab_build, text="Source Bundle / Stage & Packaging Options", padding=10)
    cfg.pack(fill="x", pady=(0, 8))
    cfg.columnconfigure(1, weight=1)
    cfg.columnconfigure(3, weight=1)

    def _pick_source() -> None:
        p = filedialog.askdirectory(parent=root, title="Select .app Bundle or Staging Folder")
        if p:
            src_var.set(p)
            bn = os.path.basename(os.path.normpath(p))
            stem = bn[:-4] if bn.lower().endswith(".app") else bn
            if stem:
                vol_var.set(stem)
                title_var.set(f"{stem} Installer")

    ttk.Label(cfg, text="Source (.app or dir):").grid(row=0, column=0, sticky="w", pady=3)
    srow = ttk.Frame(cfg)
    srow.grid(row=0, column=1, columnspan=3, sticky="ew", pady=3)
    ttk.Entry(srow, textvariable=src_var).pack(side="left", fill="x", expand=True, padx=(0, 4))
    ttk.Button(srow, text="Browse...", command=_pick_source).pack(side="left")

    rows = [
        ("Output Dir:", out_dir_var, "Volume Name (.dmg):", vol_var),
        ("Bundle ID (.pkg):", id_var, "Version (.pkg):", ver_var),
        ("Install Location:", loc_var, "Installer Title:", title_var),
        ("Host Arches:", arch_var, "Scripts Dir (opt):", scripts_var),
    ]
    for r, (l1, v1, l2, v2) in enumerate(rows, start=1):
        ttk.Label(cfg, text=l1).grid(row=r, column=0, sticky="w", padx=(0, 6), pady=3)
        ttk.Entry(cfg, textvariable=v1).grid(row=r, column=1, sticky="ew", padx=(0, 12), pady=3)
        ttk.Label(cfg, text=l2).grid(row=r, column=2, sticky="w", padx=(0, 6), pady=3)
        if l2.startswith("Scripts"):
            sc_row = ttk.Frame(cfg)
            sc_row.grid(row=r, column=3, sticky="ew", pady=3)
            ttk.Entry(sc_row, textvariable=v2).pack(side="left", fill="x", expand=True, padx=(0, 4))
            ttk.Button(
                sc_row,
                text="...",
                width=3,
                command=lambda: scripts_var.set(filedialog.askdirectory(parent=root, title="Select Scripts Dir") or scripts_var.get()),
            ).pack(side="left")
        else:
            ttk.Entry(cfg, textvariable=v2).grid(row=r, column=3, sticky="ew", pady=3)

    opts = ttk.Frame(cfg)
    opts.grid(row=5, column=0, columnspan=4, sticky="ew", pady=(8, 2))
    ttk.Checkbutton(opts, text="Build .dmg", variable=make_dmg).pack(side="left", padx=(0, 10))
    ttk.Checkbutton(opts, text="Include /Applications symlink", variable=apps_link).pack(side="left", padx=(0, 14))
    ttk.Checkbutton(opts, text="Build .pkg", variable=make_pkg).pack(side="left", padx=(0, 10))
    ttk.Checkbutton(opts, text="Product Archive (--product)", variable=product_arch).pack(side="left")

    def _run_build() -> None:
        src = src_var.get().strip()
        if not src:
            messagebox.showwarning("Missing Source", "Select a .app bundle or staging folder first.", parent=root)
            return
        if not (make_dmg.get() or make_pkg.get()):
            messagebox.showwarning("No Target", "Select at least one output format (.dmg or .pkg).", parent=root)
            return
        try:
            out_dir = out_dir_var.get().strip() or "dist"
            vol = vol_var.get().strip() or "PackMac"
            slug = re.sub(r'[<>:"/\\|?*\s]+', "-", vol).strip("-.") or "PackMac"
            if make_dmg.get():
                dmg_p = os.path.join(out_dir, f"{slug}.dmg")
                sz = build_dmg(src, dmg_p, volume_name=vol, include_applications_link=apps_link.get())
                probs = verify_dmg(dmg_p)
                if probs:
                    raise ValueError("; ".join(probs))
                _log(f"[OK] Built & verified DMG: {dmg_p} ({sz:,} B)")
            if make_pkg.get():
                pkg_p = os.path.join(out_dir, f"{slug}.pkg")
                sz = build_pkg(
                    src,
                    pkg_p,
                    identifier=id_var.get().strip(),
                    version=ver_var.get().strip(),
                    install_location=loc_var.get().strip() or "/Applications",
                    scripts_dir=scripts_var.get().strip() or None,
                    product_archive=product_arch.get(),
                    title=title_var.get().strip() or None,
                    host_architectures=arch_var.get().strip() or "x86_64,arm64",
                )
                probs = verify_pkg(pkg_p)
                if probs:
                    raise ValueError("; ".join(probs))
                _log(f"[OK] Built & verified PKG: {pkg_p} ({sz:,} B)")
            status_var.set("Build & verification succeeded")
        except Exception as exc:
            _log(f"[ERROR] {exc}\n{traceback.format_exc(limit=2)}")
            status_var.set("Build failed")
            messagebox.showerror("Build Failed", str(exc), parent=root)

    ttk.Button(opts, text="Build & Verify", command=_run_build).pack(side="right")

    log_frame = ttk.Frame(tab_build)
    log_frame.pack(fill="both", expand=True)
    log_box = tk.Text(log_frame, height=11, wrap="word", state="disabled", font=("Consolas", 9))
    log_vsb = ttk.Scrollbar(log_frame, orient="vertical", command=log_box.yview)
    log_box.configure(yscrollcommand=log_vsb.set)
    log_box.pack(side="left", fill="both", expand=True)
    log_vsb.pack(side="right", fill="y")

    # ------------------------------------------------------------------ #
    # Tab 2: Inspect & Verify
    # ------------------------------------------------------------------ #
    tab_ins = ttk.Frame(nb, padding=10)
    nb.add(tab_ins, text="Inspect & Verify")

    ins_var = tk.StringVar()
    itop = ttk.Frame(tab_ins)
    itop.pack(fill="x", pady=(0, 8))
    ttk.Entry(itop, textvariable=ins_var).pack(side="left", fill="x", expand=True, padx=(0, 6))

    isum_frame = ttk.Frame(tab_ins)
    isum_frame.pack(fill="x", pady=(0, 8))
    isummary = tk.Text(isum_frame, height=7, wrap="word", state="disabled", font=("Consolas", 9))
    isum_vsb = ttk.Scrollbar(isum_frame, orient="vertical", command=isummary.yview)
    isummary.configure(yscrollcommand=isum_vsb.set)
    isummary.pack(side="left", fill="both", expand=True)
    isum_vsb.pack(side="right", fill="y")

    tframe = ttk.Frame(tab_ins)
    tframe.pack(fill="both", expand=True)
    tree = ttk.Treeview(tframe, columns=("mode", "size", "note"), show="tree headings")
    tree.heading("#0", text="Path / Stream")
    tree.heading("mode", text="Mode")
    tree.heading("size", text="Size")
    tree.heading("note", text="Details")
    tree.column("#0", width=380)
    tree.column("mode", width=90, anchor="center")
    tree.column("size", width=100, anchor="e")
    tree.column("note", width=180)
    vsb = ttk.Scrollbar(tframe, orient="vertical", command=tree.yview)
    tree.configure(yscrollcommand=vsb.set)
    tree.pack(side="left", fill="both", expand=True)
    vsb.pack(side="right", fill="y")

    def _inspect(path: str | None = None) -> None:
        if path == "":
            return
        target = (ins_var.get() if path is None else path).strip()
        if not target:
            return
        ins_var.set(target)
        for item in tree.get_children():
            tree.delete(item)
        try:
            res = inspect_target(target)
            lines: List[str] = [f"Target: {target}", f"Kind: {res['kind'].upper()}"]
            if res["kind"] == "app":
                bi = res.get("info", {})
                lines.append(f"Bundle ID: {bi.get('CFBundleIdentifier')} | Version: {bi.get('CFBundleShortVersionString') or bi.get('CFBundleVersion') or '-'}")
                lines.append(f"Executable: {bi.get('CFBundleExecutable')} | Arches: {', '.join(res.get('arches', [])) or '-'}")
                for w in res.get("warnings", []):
                    lines.append(f"WARNING: {w}")
                for p in res.get("problems", []):
                    lines.append(f"PROBLEM: {p}")
            elif res["kind"] == "dmg":
                lines.append(f"Volume: {res['volume_name']!r} | Files: {res['file_count']} | Folders: {res['folder_count']}")
                syms = res.get("symlinks", {})
                for p, (m, sz) in sorted(res["files"].items()):
                    note = f"-> {syms[p]}" if p in syms else "File"
                    tree.insert("", "end", text=p, values=(oct(m), f"{sz:,} B", note))
            elif res["kind"] == "pkg":
                lines.append(f"Format: {'Product Archive' if res['is_product_archive'] else 'Component PKG'} | BOM paths: {res['bom'].get('paths', '-')}")
                for k, sz in sorted(res["xar_entries"].items()):
                    tree.insert("", "end", text=f"[XAR] {k}", values=("stream", f"{sz:,} B", "XAR entry"))
                for p, (m, sz) in sorted(res["payload_files"].items()):
                    tree.insert("", "end", text=p, values=(oct(m), f"{sz:,} B", "Payload"))
            else:
                lines.append(f"Format: {res['format']} | Arches: {', '.join(res['arches'])}")

            if res["kind"] != "app":
                for p in res.get("problems", []):
                    lines.append(f"PROBLEM: {p}")

            isummary.configure(state="normal")
            isummary.delete("1.0", "end")
            isummary.insert("1.0", "\n".join(lines))
            isummary.configure(state="disabled")
            n_probs = len(res.get("problems", []))
            status_var.set(
                f"Inspected {os.path.basename(target)} ({n_probs} problem(s))"
                if n_probs else f"Inspected {os.path.basename(target)} [OK]"
            )
        except Exception as exc:
            messagebox.showerror("Inspection Failed", str(exc), parent=root)
            status_var.set("Inspection failed")

    ttk.Button(
        itop,
        text="Open File...",
        command=lambda: _inspect(
            filedialog.askopenfilename(
                parent=root,
                title="Select .dmg, .pkg, or Mach-O",
                filetypes=[("macOS packages & binaries", "*.dmg *.pkg *"), ("All files", "*.*")],
            )
        ),
    ).pack(side="left", padx=(0, 4))
    ttk.Button(
        itop,
        text="Open .app...",
        command=lambda: _inspect(filedialog.askdirectory(parent=root, title="Select .app Bundle")),
    ).pack(side="left", padx=(0, 4))
    ttk.Button(itop, text="Verify", command=_inspect).pack(side="left")

    status_bar = ttk.Label(root, textvariable=status_var, relief="sunken", anchor="w", padding=(8, 3))
    status_bar.pack(fill="x", side="bottom")

    root.mainloop()


if __name__ == "__main__":  # pragma: no cover
    try:
        launch_gui()
    except RuntimeError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)
