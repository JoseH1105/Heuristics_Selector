"""Línea de comandos del generador.

Dos modos.

**Familias de experimentos** (F2C §3.2), el modo normal desde la reunión del 16-12-2026::

    python -m salbp_selector.gen --experiment configs/experiments/E1_os06_n20-50_bm.yaml --out data/raw/E1/
    python -m salbp_selector.gen --experiment configs/experiments/ --out data/raw/

Escribe ``{out}/instances.jsonl.gz`` (una carpeta por familia si se dan varias) y un
``manifest.json`` con la definición de la familia, el número de instancias, la tasa de rechazo,
los valores sorteados de cada factor y el *hash* SHA-256 del archivo.

**Núcleo y capa ampliada** (F2B §4.5), que se conserva para reproducir lo anterior::

    python -m salbp_selector.gen --config configs/generator.yaml --core-per-cell 50 --extended 3150 --out data/raw/instances/

Escribe ``{out}/all/n{n}/core.jsonl.gz`` y ``{out}/all/n{n}/extended.jsonl.gz`` y
``{out}/generation_log.json``. Con ``--format json`` escribe además un archivo por instancia.
"""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import datetime as _dt
import json
from pathlib import Path
import platform
import sys
import time

from .. import __version__
from ..core.io import file_sha256, save_instance, write_jsonl_gz
from .families import FamilySpec, generate_family, load_families
from .generator import generate_batch, load_config


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m salbp_selector.gen",
                                description="Generador de instancias de SALBP-1 (SALBPGen en Python)")
    p.add_argument("--config", default="configs/generator.yaml", help="archivo YAML de configuración")
    p.add_argument("--experiment", nargs="+", default=None,
                   help="familia(s) de experimentos: archivos .yaml o una carpeta con varios")
    p.add_argument("--instances", type=int, default=None,
                   help="número de instancias por familia (por defecto, el del archivo)")
    p.add_argument("--core-per-cell", type=int, default=50, help="instancias por celda del núcleo (63 celdas)")
    p.add_argument("--extended", type=int, default=3150, help="instancias de la capa ampliada")
    p.add_argument("--master-seed", type=int, default=None, help="semilla maestra (por defecto, la del YAML)")
    p.add_argument("--sizes", type=int, nargs="*", default=None, help="limitar a estos tamaños (p. ej. 20 50)")
    p.add_argument("--out", default="data/raw/instances/", help="carpeta de salida")
    p.add_argument("--format", choices=["jsonl", "json", "both"], default="jsonl",
                   help="jsonl.gz por grupo, un .json por instancia, o ambos")
    p.add_argument("--quiet", action="store_true")
    return p


# ============================================================================== familias
def run_families(families: list[FamilySpec], args, cfg: dict, master_seed: int) -> int:
    root = Path(args.out)
    root.mkdir(parents=True, exist_ok=True)
    total = 0
    for fam in families:
        out = root if len(families) == 1 else root / fam.family
        out.mkdir(parents=True, exist_ok=True)
        warnings = fam.out_of_article_range()
        if warnings and not args.quiet:
            print(f"[extensión] {fam.family}: " + "; ".join(warnings), file=sys.stderr)
        n_target = int(args.instances if args.instances is not None else fam.instances)
        insts, attempts = [], 0
        rejections: Counter = Counter()
        t0 = time.perf_counter()
        for k, inst in enumerate(generate_family(fam, master_seed, cfg, instances=n_target), 1):
            insts.append(inst)
            attempts += inst.meta["attempts"]
            rejections.update(inst.meta["rejections"])
            if args.format in ("json", "both"):
                save_instance(inst, out / "json" / f"{inst.instance_id}.json")
            if not args.quiet and (k % 200 == 0 or k == n_target):
                print(f"  {fam.family}: {k}/{n_target} ({time.perf_counter() - t0:.1f} s)", flush=True)
        elapsed = time.perf_counter() - t0
        files = {}
        if args.format in ("jsonl", "both"):
            path = out / "instances.jsonl.gz"
            write_jsonl_gz(insts, path)
            files["instances.jsonl.gz"] = {"count": len(insts), "sha256": file_sha256(path),
                                           "bytes": path.stat().st_size}
        manifest = {
            "created": _dt.datetime.now().isoformat(timespec="seconds"),
            "package_version": __version__,
            "python": platform.python_version(),
            "command": " ".join(sys.argv),
            "master_seed": master_seed,
            "family": fam.to_dict(),
            "extension_warnings": warnings,
            "instances": len(insts),
            "attempts": attempts,
            "rejection_rate": round(1 - len(insts) / attempts, 4) if attempts else 0.0,
            "rejections": dict(rejections),
            "cycle_times": sorted({c for i in insts for c in i.meta.get("cycle_times", [i.cycle_time])}),
            "pairs_instance_cycle": sum(len(i.meta.get("cycle_times", [i.cycle_time])) for i in insts),
            "factor_values": _factor_summary(insts),
            "seconds": round(elapsed, 2),
            "config": cfg,
            "files": files,
        }
        (out / "manifest.json").write_text(json.dumps(manifest, indent=1, default=str),
                                           encoding="utf-8")
        print(f"{fam.family}: {len(insts)} instancias "
              f"({manifest['pairs_instance_cycle']} pares con c) en {elapsed:.1f} s -> {out.resolve()}")
        total += len(insts)
    return total


def _factor_summary(insts: list) -> dict:
    """Resumen de los valores sorteados de cada factor (para auditar la cobertura del rango)."""
    out: dict = {}
    if not insts:
        return out
    numeric = defaultdict(list)
    categorical = defaultdict(Counter)
    for inst in insts:
        for key, value in (inst.meta.get("factor_values") or {}).items():
            if isinstance(value, bool) or value is None:
                continue
            if isinstance(value, (int, float)):
                numeric[key].append(float(value))
            elif isinstance(value, str):
                categorical[key][value] += 1
    for key, values in numeric.items():
        out[key] = {"min": min(values), "max": max(values),
                    "mean": round(sum(values) / len(values), 6), "count": len(values)}
    for key, counts in categorical.items():
        out[key] = dict(counts)
    out["os_measured"] = {"min": min(i.meta["os"] for i in insts),
                          "max": max(i.meta["os"] for i in insts),
                          "mean": round(sum(i.meta["os"] for i in insts) / len(insts), 6)}
    return out


# ====================================================================== núcleo y ampliada
def run_core_extended(args, cfg: dict, master_seed: int) -> int:
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    groups: dict[tuple[int, str], list] = defaultdict(list)
    per_cell: dict[str, dict] = defaultdict(lambda: {"count": 0, "attempts": 0, "rejections": defaultdict(int)})
    total_expected = args.core_per_cell * 21 * len(args.sizes or cfg["sizes"]) + args.extended
    t0 = time.perf_counter()
    for k, inst in enumerate(generate_batch(args.core_per_cell, args.extended, master_seed, cfg, args.sizes), 1):
        groups[(inst.n, inst.meta["layer"])].append(inst)
        pc = per_cell[inst.meta["cell_id"]]
        pc["count"] += 1
        pc["attempts"] += inst.meta["attempts"]
        for r, c in inst.meta["rejections"].items():
            pc["rejections"][r] += c
        if args.format in ("json", "both"):
            save_instance(inst, out / "json" / f"n{inst.n}" / f"{inst.instance_id}.json")
        if not args.quiet and (k % 200 == 0 or k == total_expected):
            print(f"  {k}/{total_expected} instancias ({time.perf_counter() - t0:.1f} s)", flush=True)
    elapsed = time.perf_counter() - t0

    files = {}
    if args.format in ("jsonl", "both"):
        for (n, layer), insts in sorted(groups.items()):
            path = out / "all" / f"n{n}" / f"{layer}.jsonl.gz"
            write_jsonl_gz(insts, path)
            files[str(path.relative_to(out)).replace("\\", "/")] = {
                "count": len(insts), "sha256": file_sha256(path), "bytes": path.stat().st_size}

    log = {
        "created": _dt.datetime.now().isoformat(timespec="seconds"),
        "package_version": __version__,
        "python": platform.python_version(),
        "command": " ".join(sys.argv),
        "master_seed": master_seed,
        "core_per_cell": args.core_per_cell,
        "extended": args.extended,
        "sizes": args.sizes or cfg["sizes"],
        "seconds": round(elapsed, 2),
        "config": cfg,
        "files": files,
        "cells": {
            cid: {"count": v["count"], "attempts": v["attempts"],
                  "rejection_rate": round(1 - v["count"] / v["attempts"], 4) if v["attempts"] else 0.0,
                  "rejections": dict(v["rejections"])}
            for cid, v in sorted(per_cell.items())
        },
    }
    (out / "generation_log.json").write_text(json.dumps(log, indent=1, default=str), encoding="utf-8")
    n_total = sum(len(v) for v in groups.values())
    print(f"Generadas {n_total} instancias en {elapsed:.1f} s -> {out.resolve()}")
    return n_total


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    cfg_path = Path(args.config)
    cfg = load_config(cfg_path if cfg_path.exists() else None)
    if not cfg_path.exists():
        print(f"[aviso] no existe {cfg_path}; se usan los valores por defecto", file=sys.stderr)
    master_seed = args.master_seed if args.master_seed is not None else int(cfg["master_seed"])
    if args.experiment:
        run_families(load_families(args.experiment), args, cfg, master_seed)
    else:
        run_core_extended(args, cfg, master_seed)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
