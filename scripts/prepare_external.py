"""Prepara los conjuntos públicos descargados de assembly-line-balancing.de (F2C §2.1).

Entrada: la carpeta donde están las descargas, con esta forma (la del sitio)::

    <src>/Otto/SALBP_benchmark/{small,medium,large,very large} data set_n=*.zip
    <src>/Otto/SALBP_benchmark/Details of the * data set*.xlsx
    <src>/SALBP-data-sets_Scholl/precedence graphs/*.IN2
    <src>/SALBP-data-sets_Scholl/SALBP data sets.xlsx

Salida en ``data/external/``::

    otto2013/n{20,50,100}/**/*.alb      instancias descomprimidas
    otto2013/cells.csv                  file,n,os,structure,time_dist + medidas publicadas
    scholl/*.IN2                        grafos de precedencia
    scholl/cycle_times.csv              graph,cycle_time,m_star (269 instancias de SALBP-1)

Uso::

    python scripts/prepare_external.py --src "C:/PFG/Datasets" --out data/external
"""

from __future__ import annotations

import argparse
from pathlib import Path
import re
import shutil
import zipfile

import pandas as pd

STRUCTURE_MAP = {"BN": "bottleneck", "CH": "chain", "MIXED": "mixed", "MIX": "mixed"}
DIST_MAP = {"peak at the bottom": "pb", "bimodal": "bm", "peak in the middle": "pm"}
# Columnas publicadas en los Details*.xlsx que se comparan con las propias (F2C §2.3 y §2.5).
PUBLISHED_COLUMNS = {
    "<Order strength>": "os_published",
    "<Share of chain tasks>": "chain_share_published",
    "<Avg chain length>": "chain_length_published",
    "<Share of bottleneck tasks>": "bottleneck_share_published",
    "<Avg degree\nof bottlenecks> ": "bottleneck_degree_published",
    "<Avg No of tasks\nper stage>": "tasks_per_stage_published",
    "<Degree of divergence>": "divergence_published",
    "<Degree of convergence>": "convergence_published",
    "<Max task degree>": "max_degree_published",
    "<Share of tasks\nwithout predecessors>": "sources_share_published",
    "<cycle time>": "cycle_time",
    "<Tsum/c>": "tsum_over_c_published",
    " <Tmin/c>": "tmin_over_c_published",
    "<Tmax/c>": "tmax_over_c_published",
    "<(Standard deviation of task times)/c> ": "t_sd_over_c_published",
    "<No of stations in optimum>": "k_optimum_published",
}


def _clean(name: str) -> str:
    return str(name).strip()


def prepare_otto(src: Path, out: Path, sizes: list[int]) -> pd.DataFrame:
    bench = src / "Otto" / "SALBP_benchmark"
    if not bench.exists():
        raise SystemExit(f"No se encontró {bench}")
    rows = []
    for n in sizes:
        zips = [z for z in bench.glob("*.zip") if f"n={n}.zip" in z.name]
        if not zips:
            print(f"[aviso] sin zip para n = {n}")
            continue
        dest = out / "otto2013" / f"n{n}"
        dest.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(zips[0]) as zf:
            zf.extractall(dest)
        n_files = len(list(dest.rglob("*.alb")))
        print(f"n = {n}: {n_files} instancias en {dest}")

        # "n=100" no debe coincidir con "n=1000": se exige que no siga otro dígito
        details = [x for x in bench.glob("Details*.xlsx") if re.search(rf"n={n}(?!\d)", x.name)]
        if not details:
            print(f"[aviso] sin Details*.xlsx para n = {n}")
            continue
        df = pd.read_excel(details[0], header=1)
        df.columns = [str(c) for c in df.columns]
        fname = next(c for c in df.columns if "Filename" in c)
        gstruct = next(c for c in df.columns if "Graph structure" in c)
        dos = next(c for c in df.columns if "Desired OS" in c)
        dist = next(c for c in df.columns if "Times distribution" in c)
        sub = pd.DataFrame({
            "file": df[fname].map(_clean),
            "n": n,
            "structure": df[gstruct].map(lambda v: STRUCTURE_MAP.get(_clean(v).upper(), _clean(v).lower())),
            "os": pd.to_numeric(df[dos], errors="coerce"),
            "time_dist": df[dist].map(lambda v: DIST_MAP.get(_clean(v).lower(), _clean(v).lower())),
        })
        for col, name in PUBLISHED_COLUMNS.items():
            match = [c for c in df.columns if c.strip() == col.strip()]
            if match:
                sub[name] = pd.to_numeric(df[match[0]], errors="coerce")
        # El archivo de n = 50 cubre también el conjunto permutado (10 permutaciones por
        # instancia): se conservan solo las filas cuyo .alb está realmente extraído.
        stems = {f.stem for f in dest.rglob("*.alb")}
        sub = sub.dropna(subset=["file"])
        sub = sub[sub["file"].isin(stems)]
        print(f"   {len(sub)} filas de medidas publicadas emparejadas con archivos .alb")
        rows.append(sub)
    cells = pd.concat(rows, ignore_index=True) if rows else pd.DataFrame()
    if not cells.empty:
        path = out / "otto2013" / "cells.csv"
        cells.to_csv(path, index=False)
        print(f"{len(cells)} filas en {path}")
    return cells


def prepare_scholl(src: Path, out: Path) -> pd.DataFrame:
    root = src / "SALBP-data-sets_Scholl"
    if not root.exists():
        raise SystemExit(f"No se encontró {root}")
    dest = out / "scholl"
    dest.mkdir(parents=True, exist_ok=True)
    for f in (root / "precedence graphs").glob("*"):
        if f.suffix.upper() == ".IN2":
            shutil.copy2(f, dest / f.name.upper())
    xlsx = root / "SALBP data sets.xlsx"
    graphs = pd.read_excel(xlsx, sheet_name="Precedence graphs", header=21)
    graphs.columns = [str(c).strip() for c in graphs.columns]
    graphs = graphs.dropna(subset=["File name", "Name"])
    name_to_file = {str(r["Name"]).strip().lower(): Path(str(r["File name"]).strip()).stem.upper()
                    for _, r in graphs.iterrows()}

    raw = pd.read_excel(xlsx, sheet_name="SALBP-1 data set", header=None)
    header = next(i for i in range(len(raw)) if str(raw.iloc[i, 0]).strip() == "Precedence graph")
    data = raw.iloc[header + 1:, :3].copy()
    data.columns = ["graph_name", "cycle_time", "m_star"]
    data = data.dropna(subset=["graph_name", "cycle_time"])
    data["graph"] = data["graph_name"].map(lambda v: name_to_file.get(str(v).strip().lower()))
    missing = sorted(set(data.loc[data["graph"].isna(), "graph_name"].astype(str)))
    if missing:
        print(f"[aviso] grafos sin archivo: {missing}")
    data = data.dropna(subset=["graph"])
    data["cycle_time"] = data["cycle_time"].astype(int)
    data["m_star"] = pd.to_numeric(data["m_star"], errors="coerce")
    path = dest / "cycle_times.csv"
    data[["graph", "cycle_time", "m_star", "graph_name"]].to_csv(path, index=False)
    print(f"{len(data)} instancias de SALBP-1 en {path}")
    return data


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Prepara los conjuntos públicos de SALBP")
    ap.add_argument("--src", required=True, help="carpeta con las descargas del sitio")
    ap.add_argument("--out", default="data/external", help="carpeta de salida")
    ap.add_argument("--sizes", type=int, nargs="*", default=[20, 50, 100])
    ap.add_argument("--skip-otto", action="store_true")
    ap.add_argument("--skip-scholl", action="store_true")
    args = ap.parse_args(argv)
    src, out = Path(args.src), Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    if not args.skip_otto:
        prepare_otto(src, out, args.sizes)
    if not args.skip_scholl:
        prepare_scholl(src, out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
