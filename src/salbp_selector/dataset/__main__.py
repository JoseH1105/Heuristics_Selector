"""Línea de comandos de la tabla de desempeño (F2C §4.1).

Lee instancias (``.jsonl.gz``, ``.json`` o ``.alb``) y escribe un registro por par (instancia, c)
con el K de las 12 reglas, su asignación por estación, cargas, tiempo ocioso, LB1 y LB2.

Ejemplo::

    python -m salbp_selector.dataset --instances data/raw/E1 --out data/perf/E1 --rollout
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
from pathlib import Path
import platform
import sys
import time

from .. import __version__
from ..core.io import file_sha256, load_instance, read_jsonl_gz
from ..core.rules import DEFAULT_TIEBREAK, TIEBREAKS
from .performance import ENGINE_VERSION, evaluate_instance, rule_ranking, summary_frame, write_records


# Archivos de una carpeta de instancias que no son instancias.
SKIP_NAMES = {"manifest.json", "generation_log.json", "performance_manifest.json",
              "cells.csv", "cycle_times.csv"}


def iter_instances(paths: list[Path], cycle_time: int | None = None):
    for p in paths:
        files = sorted(p.rglob("*")) if p.is_dir() else [p]
        for f in files:
            if f.is_dir() or f.name.lower() in SKIP_NAMES:
                continue
            name = f.name.lower()
            if name.endswith(".jsonl.gz"):
                yield from read_jsonl_gz(f)
            elif f.suffix.lower() in (".json", ".alb", ".in2"):
                yield load_instance(f, cycle_time)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m salbp_selector.dataset",
                                description="Tabla de desempeño por par (instancia, tiempo de ciclo)")
    p.add_argument("--instances", nargs="+", required=True, help="archivos o carpetas con instancias")
    p.add_argument("--out", default="data/perf", help="carpeta de salida")
    p.add_argument("--cycle-times", type=int, nargs="*", default=None,
                   help="tiempos de ciclo a evaluar (por defecto, los de meta['cycle_times'])")
    p.add_argument("--tiebreak", choices=sorted(TIEBREAKS), default=DEFAULT_TIEBREAK)
    p.add_argument("--rollout", action="store_true", help="añadir el rollout y sus estados de decisión")
    p.add_argument("--verify", action="store_true", help="verificar la factibilidad de cada solución")
    p.add_argument("--quiet", action="store_true")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    paths = [Path(p) for p in args.instances]

    records: list[dict] = []
    t0 = time.perf_counter()
    n_inst = 0
    for inst in iter_instances(paths, args.cycle_times[0] if args.cycle_times else None):
        records += evaluate_instance(inst, args.cycle_times, args.tiebreak, args.rollout, args.verify)
        n_inst += 1
        if not args.quiet and n_inst % 50 == 0:
            print(f"  {n_inst} instancias, {len(records)} pares "
                  f"({time.perf_counter() - t0:.1f} s)", flush=True)
    elapsed = time.perf_counter() - t0
    if not records:
        print("No se encontraron instancias.", file=sys.stderr)
        return 1

    perf_path = out / "performance.jsonl.gz"
    write_records(records, perf_path)
    summary = summary_frame(records)
    summary.to_csv(out / "performance_summary.csv", index=False)
    ranking = rule_ranking(summary, by=["family", "cycle_time"] if summary["family"].notna().any()
                           else ["cell_id", "cycle_time"] if "cell_id" in summary else "cycle_time")
    ranking.to_csv(out / "rule_ranking.csv", index=False)

    errors = [e for r in records for e in r.get("verify_errors", [])]
    manifest = {
        "created": _dt.datetime.now().isoformat(timespec="seconds"),
        "package_version": __version__,
        "engine_version": ENGINE_VERSION,
        "python": platform.python_version(),
        "command": " ".join(sys.argv),
        "instances": n_inst,
        "pairs": len(records),
        "cycle_times": sorted({r["cycle_time"] for r in records}),
        "tiebreak": args.tiebreak,
        "rollout": args.rollout,
        "seconds": round(elapsed, 2),
        "verify_errors": errors[:50],
        "n_verify_errors": len(errors),
        "files": {"performance.jsonl.gz": {"sha256": file_sha256(perf_path),
                                           "bytes": perf_path.stat().st_size}},
    }
    (out / "performance_manifest.json").write_text(json.dumps(manifest, indent=1, default=str),
                                                   encoding="utf-8")
    print(f"{len(records)} pares (instancia, c) de {n_inst} instancias en {elapsed:.1f} s "
          f"-> {out.resolve()}")
    if errors:
        print(f"[aviso] {len(errors)} soluciones no pasaron la verificación", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
