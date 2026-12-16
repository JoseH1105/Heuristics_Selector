"""Validación del generador y del motor contra los conjuntos públicos (F2C §2 y §4.4).

Compara, celda por celda:

1. **Definiciones** (§2.2): las medidas que calcula el código sobre las instancias públicas frente
   a las que publica Otto et al. para esas mismas instancias. Si no coinciden, la definición
   implementada no es la del artículo.
2. **Estructura** (§2.3): medias propias frente al rango intercuartílico público, con prueba de
   Kolmogorov-Smirnov.
3. **Desempeño** (§2.3): K promedio de cada regla, SBS de la celda, empate total y fracción en que
   el cóctel supera al SBS, en ambos conjuntos.
4. **Parámetros propios** (§2.5): desviación de PB y PM, longitud de cadena, etapas.

Escribe ``reports/F2C_validacion_externa.txt`` y los CSV de apoyo.

Uso::

    python scripts/validate_external.py --per-cell 25 --sizes 20 50 100
"""

from __future__ import annotations

import argparse
from pathlib import Path
import sys
import time

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from salbp_selector.core import RULE_IDS, run_cocktail  # noqa: E402
from salbp_selector.core.instance import Instance  # noqa: E402
from salbp_selector.core.io import load_instance, validate_instance  # noqa: E402
from salbp_selector.gen import (  # noqa: E402
    core_cells, derive_seed, generate, load_config, resolve_config,
)
from salbp_selector.gen.graphs import graph_measures  # noqa: E402

STRUCTURE_CODE = {"chain": "ch", "bottleneck": "bn", "mixed": "mix"}
# medidas propias <-> columnas publicadas en los Details*.xlsx
PAIRED = {
    "os": "os_published",
    "chain_share": "chain_share_published",
    "bottleneck_share": "bottleneck_share_published",
    "bottleneck_degree_mean": "bottleneck_degree_published",
    "tasks_per_stage": "tasks_per_stage_published",
    "max_degree": "max_degree_published",
    "sources_share": "sources_share_published",
    "tsum_over_c": "tsum_over_c_published",
    "tmin_over_c": "tmin_over_c_published",
    "tmax_over_c": "tmax_over_c_published",
    "t_sd": "t_sd_over_c_published",
}
STRUCT_MEASURES = ["os", "mean_in_degree", "mean_out_degree", "n_arcs", "n_stages", "chain_share",
                   "bottleneck_share", "tasks_per_stage", "t_mean", "t_sd", "lb1"]


def cell_id(n: int, os_t: float, structure: str, dist: str) -> str:
    return f"n{n}-os{int(round(os_t * 10)):02d}-{STRUCTURE_CODE[structure]}-{dist}"


def measures(inst: Instance) -> dict:
    g = graph_measures(inst.n, inst.precedences)
    t = np.array(inst.times, dtype=float) / inst.cycle_time
    bn_deg = g["bottleneck_degrees"]
    return {
        "instance_id": inst.instance_id, "n": inst.n,
        "os": g["os"], "n_arcs": g["n_arcs"], "n_stages": g["n_stages"],
        "mean_in_degree": g["mean_in_degree"], "mean_out_degree": g["mean_out_degree"],
        "max_degree": g["max_task_degree"],
        "chain_share": g["chain_share"], "n_chain_tasks": g["n_chain_tasks"],
        "bottleneck_share": g["n_bottlenecks"] / inst.n,
        "bottleneck_degree_mean": float(np.mean(bn_deg)) if bn_deg else 0.0,
        "tasks_per_stage": inst.n / g["n_stages"] if g["n_stages"] else 0.0,
        "sources_share": g["n_sources"] / inst.n,
        # Otto et al. publican la desviación poblacional (ddof = 0): verificado en F2C §2.2.
        "t_mean": float(t.mean()), "t_sd": float(t.std(ddof=0)) if t.size > 1 else 0.0,
        "tsum_over_c": float(t.sum()), "tmin_over_c": float(t.min()), "tmax_over_c": float(t.max()),
        "lb1": inst.lb1, "lb2": inst.lb2,
    }


def cocktail_row(inst: Instance) -> dict:
    r = run_cocktail(inst)
    row = {"instance_id": inst.instance_id, "n": inst.n, "K_cocktail": r["K_min"],
           "n_min_k": len(r["min_k_rules"]), "proven_optimal": r["proven_optimal"]}
    row.update({f"K_r{x}": r["K"][x] for x in RULE_IDS})
    return row


# ============================================================================= conjuntos
def load_public(ext: Path, sizes: list[int]) -> pd.DataFrame:
    cells = pd.read_csv(ext / "otto2013" / "cells.csv")
    cells = cells[cells["n"].isin(sizes)]
    recs = []
    pub_cols = [c for c in cells.columns if c.endswith("_published")]
    for n in sizes:
        files = {p.stem: p for p in (ext / "otto2013" / f"n{n}").rglob("*.alb")}
        sub = cells[cells["n"] == n]
        for r in sub.itertuples():
            p = files.get(r.file)
            if p is None:
                continue
            inst = load_instance(p)
            rec = {**measures(inst), "cell": cell_id(n, r.os, r.structure, r.time_dist),
                   "structure": r.structure, "os_target": r.os, "time_dist": r.time_dist,
                   "file": r.file, "n_errors": len(validate_instance(inst)),
                   "n_errors_free": len(validate_instance(inst, require_topological=False)),
                   "path": str(p)}
            for col in pub_cols:
                rec[col] = getattr(r, col, np.nan)
            recs.append(rec)
    return pd.DataFrame(recs)


def generate_own(per_cell: int, sizes: list[int], cfg: dict, seed: int, tag: str) -> pd.DataFrame:
    recs = []
    t0 = time.perf_counter()
    cells = [c for c in core_cells(tuple(sizes)) if c.n in sizes]
    for ci, cell in enumerate(cells):
        for k in range(per_cell):
            inst = generate(cell, derive_seed(seed, "core", ci, k), cfg, index=k)
            recs.append({**measures(inst), "cell": cell.cell_id, "structure": cell.structure,
                         "os_target": cell.os_target, "time_dist": cell.time_dist,
                         "attempts": inst.meta["attempts"], "n_stages_used": inst.meta["n_stages_used"],
                         "instance": inst})
        print(f"   [{tag}] {ci + 1}/{len(cells)} celdas ({time.perf_counter() - t0:.0f} s)", flush=True)
    return pd.DataFrame(recs)


# ============================================================================= informe
def fmt_table(df: pd.DataFrame, floatfmt: str = "{:.3f}", max_rows: int | None = None) -> str:
    d = df if max_rows is None else df.head(max_rows)
    out = d.copy()
    for c in out.columns:
        if pd.api.types.is_float_dtype(out[c]):
            out[c] = out[c].map(lambda v: "" if pd.isna(v) else floatfmt.format(v))
    return out.to_string(index=False)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--per-cell", type=int, default=25)
    ap.add_argument("--sizes", type=int, nargs="*", default=[20, 50, 100])
    ap.add_argument("--external", default="data/external")
    ap.add_argument("--out", default="reports")
    ap.add_argument("--seed", type=int, default=None)
    args = ap.parse_args(argv)
    ext, out = Path(args.external), Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    cfg_auto = load_config(ROOT / "configs" / "generator.yaml")
    seed = args.seed if args.seed is not None else int(cfg_auto["master_seed"])
    cfg_t5 = resolve_config({**cfg_auto, "stages": {**cfg_auto["stages"], "mode": "table5"}})
    # cfg_auto es la configuracion vigente de configs/generator.yaml; cfg_t5 usa la Tabla 5 sin
    # interpolar, como referencia.
    t_start = time.perf_counter()

    print("1. Cargando el conjunto público…", flush=True)
    pub = load_public(ext, args.sizes)
    print(f"   {len(pub)} instancias públicas", flush=True)

    print("2. Generando instancias propias (modo auto)…", flush=True)
    own = generate_own(args.per_cell, args.sizes, cfg_auto, seed, "auto")
    print("3. Generando instancias propias (modo table5)…", flush=True)
    own_t5 = generate_own(args.per_cell, args.sizes, cfg_t5, seed, "table5")

    print("4. Cóctel de 12 reglas en ambos conjuntos…", flush=True)
    pub_ck = pd.DataFrame([cocktail_row(load_instance(Path(p))) for p in pub["path"]])
    pub_perf = pub[["instance_id", "cell", "n", "structure", "time_dist"]].merge(
        pub_ck.drop(columns=["n"]), on="instance_id")
    own_ck = pd.DataFrame([cocktail_row(i) for i in own["instance"]])
    own_perf = own[["instance_id", "cell", "n", "structure", "time_dist"]].merge(
        own_ck.drop(columns=["n"]), on="instance_id")

    # ---------------------------------------------------------------- 1. definiciones
    defs = []
    for own_m, pub_m in PAIRED.items():
        a = pub[own_m].astype(float)
        b = pub[pub_m].astype(float)
        ok = (~a.isna()) & (~b.isna())
        if ok.sum() == 0:
            continue
        diff = (a[ok] - b[ok])
        defs.append({"medida": own_m, "columna_publicada": pub_m, "instancias": int(ok.sum()),
                     "media_propia": a[ok].mean(), "media_publicada": b[ok].mean(),
                     "dif_media": diff.mean(), "dif_abs_max": diff.abs().max(),
                     "coincide_3dec": float((diff.abs() < 5e-4).mean())})
    defs = pd.DataFrame(defs)

    # --------------------------------------------------------------- 2. estructura
    try:
        from scipy.stats import ks_2samp
        have_ks = True
    except ImportError:
        have_ks = False
    rows = []
    for cell, pg in pub.groupby("cell"):
        og = own[own["cell"] == cell]
        if og.empty:
            continue
        for m in STRUCT_MEASURES:
            q1, q3 = pg[m].quantile([0.25, 0.75])
            rows.append({"celda": cell, "medida": m, "pub_q1": q1, "pub_q3": q3,
                         "pub_media": pg[m].mean(), "propia_media": og[m].mean(),
                         "dentro_RIC": bool(q1 - 1e-12 <= og[m].mean() <= q3 + 1e-12),
                         "ks_p": ks_2samp(og[m], pg[m]).pvalue if have_ks else np.nan})
    struct = pd.DataFrame(rows)

    # --------------------------------------------------------------- 3. desempeño
    kcols = [f"K_r{r}" for r in RULE_IDS]

    def perf_by_cell(df):
        rows = []
        for cell, g in df.groupby("cell"):
            means = g[kcols].mean()
            sbs = int(means.idxmin()[3:])
            rows.append({"celda": cell, "instancias": len(g), "SBS": f"R{sbs}",
                         "K_SBS": means.min(), "K_coctel": g["K_cocktail"].mean(),
                         "brecha": means.min() - g["K_cocktail"].mean(),
                         "empate_total_pct": 100 * (g["n_min_k"] == 12).mean(),
                         "optimo_demostrado_pct": 100 * g["proven_optimal"].mean(),
                         "orden_reglas": " ".join(f"R{int(c[3:])}" for c in means.sort_values().index)})
            rows[-1]["_means"] = means
        return pd.DataFrame(rows)

    p_cell, o_cell = perf_by_cell(pub_perf), perf_by_cell(own_perf)
    comp = p_cell.merge(o_cell, on="celda", suffixes=("_pub", "_prop"))
    comp["SBS_coincide"] = comp["SBS_pub"] == comp["SBS_prop"]
    comp["corr_orden"] = [
        float(np.corrcoef(a.rank(), b.rank())[0, 1])
        for a, b in zip(comp["_means_pub"], comp["_means_prop"])]
    comp["dif_K_SBS"] = comp["K_SBS_prop"] - comp["K_SBS_pub"]
    comp["dif_K_coctel"] = comp["K_coctel_prop"] - comp["K_coctel_pub"]
    comp = comp.drop(columns=["_means_pub", "_means_prop"])

    rule_means = pd.DataFrame({
        "publico": pub_perf[kcols].mean(), "propio_auto": own_perf[kcols].mean()})
    rule_means["dif"] = rule_means["propio_auto"] - rule_means["publico"]

    # ------------------------------------------------- 4. parámetros propios (§2.5)
    param_rows = []
    for dist in ("pb", "bm", "pm"):
        pg = pub[pub["time_dist"] == dist]
        og = own[own["time_dist"] == dist]
        param_rows.append({"distribucion": dist.upper(),
                           "sd_t_publica": pg["t_sd_over_c_published"].mean(),
                           "sd_t_propia": og["t_sd"].mean(),
                           "media_t_publica": pg["tsum_over_c_published"].mean() / pg["n"].mean(),
                           "media_t_propia": og["t_mean"].mean()})
    params = pd.DataFrame(param_rows)

    stages_rows = []
    for n in args.sizes:
        stages_rows.append({
            "n": n,
            "tareas_por_etapa_publica": pub.loc[pub.n == n, "tasks_per_stage_published"].mean(),
            "tareas_por_etapa_actual": own.loc[own.n == n, "tasks_per_stage"].mean(),
            "tareas_por_etapa_table5_fijo": own_t5.loc[own_t5.n == n, "tasks_per_stage"].mean(),
            "etapas_publicas": (pub.loc[pub.n == n, "n"] /
                                pub.loc[pub.n == n, "tasks_per_stage_published"]).mean(),
            "etapas_actual": own.loc[own.n == n, "n_stages"].mean(),
            "etapas_table5_fijo": own_t5.loc[own_t5.n == n, "n_stages"].mean(),
            "rechazo_actual": 1 - args.per_cell / own.loc[own.n == n, "attempts"].sum() * 21,
        })
    stages = pd.DataFrame(stages_rows)

    chain_rows = []
    for n in args.sizes:
        pg = pub[(pub.n == n) & (pub.structure == "chain")]
        og = own[(own.n == n) & (own.structure == "chain")]
        chain_rows.append({"n": n, "largo_medio_publico": pg["chain_length_published"].mean(),
                           "cadenas_pct_publico": 100 * pg["chain_share"].mean(),
                           "cadenas_pct_propio": 100 * og["chain_share"].mean()})
    chains = pd.DataFrame(chain_rows)

    # ------------------------------------------------------------------- guardar
    pub.drop(columns=["path"]).to_csv(out / "F2C_publico_medidas.csv", index=False)
    own.drop(columns=["instance"]).to_csv(out / "F2C_propio_medidas.csv", index=False)
    defs.to_csv(out / "F2C_definiciones.csv", index=False)
    struct.to_csv(out / "F2C_estructura_por_celda.csv", index=False)
    comp.to_csv(out / "F2C_desempeno_por_celda.csv", index=False)
    pub_perf.to_csv(out / "F2C_publico_coctel.csv", index=False)
    own_perf.to_csv(out / "F2C_propio_coctel.csv", index=False)

    elapsed = time.perf_counter() - t_start
    lines = [
        "VALIDACION DEL GENERADOR CONTRA EL CONJUNTO PUBLICO (F2C seccion 2)",
        "=" * 78,
        f"Instancias publicas: {len(pub)}  |  propias por celda: {args.per_cell}  "
        f"|  tamanos: {args.sizes}  |  semilla: {seed}",
        f"Tiempo total: {elapsed:.0f} s",
        "",
        "1. DEFINICIONES: medidas calculadas por el codigo sobre las instancias PUBLICAS",
        "   frente a las que publica Otto et al. para esas mismas instancias.",
        "   (dif_media ~ 0 y coincide_3dec ~ 1 significa que la definicion es la misma)",
        "",
        fmt_table(defs, "{:.4f}"),
        "",
        "2. ESTRUCTURA POR CELDA: fraccion de medidas cuya media propia cae en el RIC publico",
        "",
        fmt_table(struct.groupby("medida").agg(
            celdas=("celda", "count"), dentro_RIC_pct=("dentro_RIC", lambda s: 100 * s.mean()),
            ks_p_mediana=("ks_p", "median")).reset_index(), "{:.3f}"),
        "",
        f"   Global: {100 * struct['dentro_RIC'].mean():.1f} % de las medias propias dentro del RIC publico",
        "",
        "3. DESEMPENO: K promedio de cada regla en los dos conjuntos",
        "",
        fmt_table(rule_means.reset_index().rename(columns={"index": "regla"}), "{:.3f}"),
        "",
        f"   SBS coincide en {int(comp['SBS_coincide'].sum())} de {len(comp)} celdas "
        f"({100 * comp['SBS_coincide'].mean():.0f} %)",
        f"   Correlacion de rangos del orden de reglas (mediana): {comp['corr_orden'].median():.3f}",
        f"   Diferencia media de K del coctel (propio - publico): {comp['dif_K_coctel'].mean():.3f}",
        f"   Empate total: publico {comp['empate_total_pct_pub'].mean():.1f} %, "
        f"propio {comp['empate_total_pct_prop'].mean():.1f} %",
        f"   Optimo demostrado (K = max(LB1, LB2)): publico "
        f"{comp['optimo_demostrado_pct_pub'].mean():.1f} %, propio "
        f"{comp['optimo_demostrado_pct_prop'].mean():.1f} %",
        "",
        "   Celdas donde el SBS NO coincide:",
        fmt_table(comp.loc[~comp["SBS_coincide"],
                           ["celda", "SBS_pub", "SBS_prop", "K_SBS_pub", "K_SBS_prop",
                            "dif_K_coctel", "corr_orden"]], "{:.3f}"),
        "",
        "4. PARAMETROS PROPIOS (seccion 2.5)",
        "",
        "   Desviacion de los tiempos por distribucion (en unidades de c):",
        fmt_table(params, "{:.4f}"),
        "",
        "   Etapas y tareas por etapa (configuracion actual frente a la Tabla 5 sin interpolar):",
        fmt_table(stages, "{:.3f}"),
        "",
        "   Cadenas (celdas CH):",
        fmt_table(chains, "{:.3f}"),
        "",
        "CSV de apoyo en reports/: F2C_definiciones.csv, F2C_estructura_por_celda.csv,",
        "F2C_desempeno_por_celda.csv, F2C_publico_medidas.csv, F2C_propio_medidas.csv,",
        "F2C_publico_coctel.csv, F2C_propio_coctel.csv",
    ]
    (out / "F2C_validacion_externa.txt").write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines))
    print(f"\nInforme: {out / 'F2C_validacion_externa.txt'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
