"""Lotes de instancias: tablas, resumen por regla y paquete de exportación.

Lo usa la app del generador (``apps/generator_app.py``) para la pestaña Lote y la pestaña
Resultados, y se puede usar suelto desde Python. No depende de Streamlit.

Dos tablas por lote:

- **por instancia**: OS medido, cadenas, cuellos de botella, arcos, etapas e intentos;
- **por par (instancia, c)**: LB1, LB2, el K de las 12 reglas, el menor K y qué reglas lo alcanzan.

El par (instancia, c) es la unidad de evaluación (F2C §3.6): un mismo grafo con varios tiempos de
ciclo da varias filas.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
import datetime as _dt
import gzip
import hashlib
import io
import json
import zipfile

import pandas as pd
import yaml

from ..core.engine import run_cocktail
from ..core.instance import Instance
from ..core.io import instance_to_json
from ..core.rules import RULES, RULE_IDS

LEEME = """Lote generado con la app del generador SALBP-1 (apps/generator_app.py).

instances.jsonl.gz        Las instancias, una por linea (formato del proyecto).
manifest.json             Como se genero el lote: familia o celda, semilla maestra, numero de
                          instancias y de pares (instancia, c), tasa de rechazo, SBS del lote,
                          resumen por regla y huella SHA-256 del archivo de instancias.
performance_summary.csv   Una fila por par (instancia, c): LB1, LB2, el K de las 12 reglas, el
                          menor K y que reglas lo alcanzan.
instances_summary.csv     Una fila por instancia: OS medido, cadenas, cuellos de botella, arcos,
                          etapas e intentos de generacion.
rules_summary.csv         Una fila por regla: K medio y su desviacion, error medio y fraccion de
                          pares en que alcanza el menor K.
family.yaml               Definicion de la familia, lista para
                          python -m salbp_selector.gen --experiment family.yaml --out data/raw/

Para rehacer el analisis completo (asignacion por estacion, cargas, tiempo ocioso y rollout):
  python -m salbp_selector.dataset --instances instances.jsonl.gz --out data/perf/ --rollout
"""

STRUCTURE_LABEL = {"mixed": "MIXED", "chain": "CH", "bottleneck": "BN"}
DIST_LABEL = {"pb": "PB", "bm": "BM", "pm": "PM"}
K_COLUMNS = [f"K_R{r}" for r in RULE_IDS]


def cycle_times_of(inst: Instance) -> list[int]:
    values = inst.meta.get("cycle_times") or [inst.cycle_time]
    return sorted({int(c) for c in values})


# ================================================================================== tablas
def batch_frames(instances: Sequence[Instance], tiebreak: str | None = None,
                 cocktail=None) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Tablas del lote: una por instancia y otra por par (instancia, c).

    ``cocktail`` permite inyectar una versión con caché (la app usa la de Streamlit); por
    defecto se llama a ``run_cocktail`` directamente.
    """
    solve = cocktail or (lambda inst, c: run_cocktail(inst.with_cycle_time(c), tiebreak=tiebreak))
    rows, pairs = [], []
    for b in instances:
        rows.append({
            "instance_id": b.instance_id, "Semilla": b.meta.get("seed"), "n": b.n,
            "OS": b.meta.get("os"), "Cadenas": b.meta.get("chain_share"),
            "Cuellos": b.meta.get("n_bottlenecks"), "Arcos": b.meta.get("n_arcs"),
            "Etapas": b.meta.get("n_stages"), "Intentos": b.meta.get("attempts", 1), "LB1": b.lb1,
        })
        for c in cycle_times_of(b):
            bi = b.with_cycle_time(c)
            res = solve(b, c)
            row = {
                "instance_id": b.instance_id, "c": c, "n": b.n, "OS": b.meta.get("os"),
                "Estructura": STRUCTURE_LABEL.get(b.meta.get("structure"), ""),
                "Tiempos": DIST_LABEL.get(b.meta.get("time_dist"), ""),
                "LB1": bi.lb1, "LB2": bi.lb2, "K mínimo": res["K_min"],
                "Reglas con menor K": " ".join(f"R{x}" for x in res["min_k_rules"]),
                "Nº con menor K": len(res["min_k_rules"]),
                "Empate total": len(res["min_k_rules"]) == len(RULE_IDS),
                "Óptimo demostrado": bool(res["proven_optimal"]),
            }
            row.update({f"K_R{x}": res["K"][x] for x in RULE_IDS})
            pairs.append(row)
    return pd.DataFrame(rows), pd.DataFrame(pairs)


def rule_stats(pairs: pd.DataFrame) -> pd.DataFrame:
    """Por regla: K medio y su desviación, error medio y fracción de pares en que gana.

    El error es K_regla − K_mínimo entre las 12, que es la medida de F2C §4.3: no es binaria, y
    si varias reglas empatan en el mínimo todas cuestan 0.
    """
    rows = []
    for r in RULE_IDS:
        k = pairs[f"K_R{r}"]
        err = k - pairs["K mínimo"]
        rows.append({"regla": r, "codigo": RULES[r].code, "nombre": RULES[r].name,
                     "K_medio": float(k.mean()), "K_sd": float(k.std(ddof=0)),
                     "error_medio": float(err.mean()), "error_max": int(err.max()),
                     "acierto_pct": 100.0 * float((err == 0).mean())})
    return pd.DataFrame(rows)


def sbs_rule(pairs: pd.DataFrame) -> int:
    """Regla con menor K promedio en el lote: la referencia que el selector debe superar."""
    return int(pairs[K_COLUMNS].mean().idxmin()[3:])


def varying_factors(pairs: pd.DataFrame, candidates=("n", "OS", "c", "Estructura", "Tiempos")) -> list[str]:
    """Factores que de verdad varían en el lote (los únicos que tiene sentido graficar)."""
    return [f for f in candidates if f in pairs.columns and pairs[f].nunique() > 1]


# ============================================================================= exportación
def instances_gz(instances: Iterable[Instance]) -> bytes:
    """Las instancias en ``.jsonl.gz``, de forma determinista (``mtime=0``)."""
    buf = io.BytesIO()
    with gzip.GzipFile(filename="", mode="wb", fileobj=buf, mtime=0) as gz:
        for inst in instances:
            gz.write((instance_to_json(inst) + "\n").encode("utf-8"))
    return buf.getvalue()


def batch_manifest(instances: Sequence[Instance], inst_df: pd.DataFrame, pairs: pd.DataFrame,
                   data: bytes, master_seed: int, family=None, cell=None,
                   config_version: int = 1, origin: str = "apps/generator_app.py") -> dict:
    stats = rule_stats(pairs)
    sbs = sbs_rule(pairs)
    attempts = int(inst_df["Intentos"].sum()) if "Intentos" in inst_df else len(inst_df)
    manifest = {
        "created": _dt.datetime.now().isoformat(timespec="seconds"),
        "origin": origin,
        "master_seed": int(master_seed),
        "instances": len(instances),
        "pairs_instance_cycle": len(pairs),
        "cycle_times": sorted(int(c) for c in pairs["c"].unique()),
        "attempts": attempts,
        "rejection_rate": round(1 - len(inst_df) / attempts, 4) if attempts else 0.0,
        "sbs_rule": f"R{sbs}",
        "K_sbs": float(stats["K_medio"].min()),
        "K_cocktail": float(pairs["K mínimo"].mean()),
        "gap_sbs_cocktail": float(stats["K_medio"].min() - pairs["K mínimo"].mean()),
        "tie_all_pct": float(100 * pairs["Empate total"].mean()),
        "proven_optimal_pct": float(100 * pairs["Óptimo demostrado"].mean()),
        "varying_factors": varying_factors(pairs),
        "sha256_instances": hashlib.sha256(data).hexdigest(),
        "generator_config_version": int(config_version),
        "rules": stats.drop(columns=["nombre"]).to_dict("records"),
    }
    if family is not None:
        manifest["family"] = family.to_dict()
        manifest["extension_warnings"] = family.out_of_article_range()
    elif cell is not None:
        manifest["cell"] = {"cell_id": cell.cell_id, "n": cell.n, "os_target": cell.os_target,
                            "structure": cell.structure, "time_dist": cell.time_dist,
                            "cycle_time": cell.cycle_time}
    return manifest


def batch_zip(instances: Sequence[Instance], inst_df: pd.DataFrame, pairs: pd.DataFrame,
              master_seed: int, family=None, cell=None, config_version: int = 1) -> tuple[bytes, dict]:
    """Todo lo que hace falta para seguir trabajando con el lote fuera de la app, en un .zip."""
    data = instances_gz(instances)
    manifest = batch_manifest(instances, inst_df, pairs, data, master_seed, family, cell,
                              config_version)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("instances.jsonl.gz", data)
        z.writestr("manifest.json", json.dumps(manifest, indent=1, ensure_ascii=False, default=str))
        z.writestr("performance_summary.csv", pairs.to_csv(index=False))
        z.writestr("instances_summary.csv", inst_df.to_csv(index=False))
        z.writestr("rules_summary.csv", rule_stats(pairs).to_csv(index=False))
        if family is not None:
            z.writestr("family.yaml", yaml.safe_dump(family.to_dict(), allow_unicode=True,
                                                     sort_keys=False))
        z.writestr("LEEME.txt", LEEME)
    return buf.getvalue(), manifest
