"""Tabla de desempeño por par (instancia, tiempo de ciclo) — F2C §4.1 y §4.3.

Se guarda **todo** lo que produce el motor, no solo la mejor regla, para que un criterio
secundario de desempate (tiempo ocioso, equilibrio de cargas) se pueda añadir más adelante sin
volver a ejecutar nada.

Clave del registro: ``(instance_id, cycle_time)``. Con la opción A del tiempo de ciclo (§3.6) un
mismo grafo aparece con varios c: cambian t/c, LB1 y LB2, y con ellos K.

Por cada par se guarda:

| Dato | Clave |
|---|---|
| K de las 12 reglas | ``K.r{1..12}`` |
| Tiempo de cada regla | ``seconds.r{1..12}`` |
| Asignación por estación de cada regla | ``stations.r{1..12}`` (estación de la tarea i en la posición i − 1) |
| Carga y tiempo ocioso por estación | ``loads.r{1..12}``, ``idle.r{1..12}`` |
| Menor K entre las 12 y qué reglas lo alcanzan | ``K_min``, ``min_k_rules`` |
| Cotas inferiores | ``lb1``, ``lb2``, ``lb``, ``proven_optimal`` |
| Error de elegir cada regla (§4.3) | ``error.r{1..12}`` = K_r − K_min |
| Rollout (opcional, F3A) | ``K_rollout``, ``rollout_rule_sequence``, ``decisions`` |
| Configuración del motor | ``tiebreak``, ``engine_version`` |

No se usa la palabra "óptimo" para el menor K entre las 12 reglas (§4.2): solo
``proven_optimal`` cuando K_min iguala máx(LB1, LB2).

Uso::

    python -m salbp_selector.dataset --instances data/raw/E1 --out data/perf/E1 --rollout
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
import gzip
import json
from pathlib import Path

import pandas as pd

from ..core.engine import run_cocktail
from ..core.instance import Instance
from ..core.rollout import run_rollout
from ..core.rules import DEFAULT_TIEBREAK, RULE_IDS
from ..core.verify import verify_solution

ENGINE_VERSION = 2  # 1: F2A; 2: F2C (asignaciones, cargas, ocio y LB2)


# ================================================================================ registros
def cycle_times_of(inst: Instance) -> list[int]:
    """Tiempos de ciclo con los que hay que evaluar la instancia (``meta['cycle_times']``)."""
    values = inst.meta.get("cycle_times")
    if not values:
        return [int(inst.cycle_time)]
    return sorted({int(c) for c in values})


def performance_record(inst: Instance, cycle_time: int | None = None,
                       tiebreak: str | None = None, rollout: bool = False,
                       verify: bool = False) -> dict:
    """Registro de desempeño de un par (instancia, c)."""
    base = inst if cycle_time is None else inst.with_cycle_time(int(cycle_time))
    res = run_cocktail(base, tiebreak=tiebreak, detail=True)
    k_min = res["K_min"]
    rec: dict = {
        "instance_id": base.instance_id,
        "base_instance_id": inst.instance_id,
        "family": inst.meta.get("family"),
        "layer": inst.meta.get("layer"),
        "cell_id": inst.meta.get("cell_id"),
        "source": inst.meta.get("source"),
        "n": base.n,
        "cycle_time": base.cycle_time,
        "cycle_time_reference": inst.meta.get("cycle_time_reference", inst.cycle_time),
        "total_time": base.total_time,
        "lb1": base.lb1,
        "lb2": base.lb2,
        "lb": base.lb,
        "K_min": k_min,
        "min_k_rules": list(res["min_k_rules"]),
        "n_min_k": len(res["min_k_rules"]),
        "tie_all_rules": len(res["min_k_rules"]) == len(RULE_IDS),
        "proven_optimal": bool(res["proven_optimal"]),
        "K": {f"r{r}": res["K"][r] for r in RULE_IDS},
        "error": {f"r{r}": res["K"][r] - k_min for r in RULE_IDS},
        "seconds": {f"r{r}": round(res["seconds"][r], 6) for r in RULE_IDS},
        "stations": {f"r{r}": res["stations"][r] for r in RULE_IDS},
        "loads": {f"r{r}": res["loads"][r] for r in RULE_IDS},
        "idle": {f"r{r}": res["idle"][r] for r in RULE_IDS},
        "total_idle": {f"r{r}": sum(res["idle"][r]) for r in RULE_IDS},
        "tiebreak": tiebreak or DEFAULT_TIEBREAK,
        "engine_version": ENGINE_VERSION,
    }
    if verify:
        errs = []
        for r in RULE_IDS:
            stations = _stations_from_compact(res["stations"][r])
            errs += [f"r{r}: {e}" for e in verify_solution(base, stations)]
        rec["verify_errors"] = errs
    if rollout:
        sol, recs = run_rollout(base, record=True, tiebreak=tiebreak)
        rec.update({
            "K_rollout": sol.K,
            "rollout_seconds": round(sol.seconds, 6),
            "rollout_rule_sequence": list(sol.rule_sequence),
            "rollout_stations": sol.station_of_task(base.n),
            "n_decision_states": sol.extra.get("n_decision_states", len(recs)),
            # estados de decisión con las 12 terminaciones (F3A)
            "decisions": [{"step": d.step, "applied_rule": d.applied_rule,
                           "completions": [int(x) for x in d.completions],
                           "picks": list(d.picks)} for d in recs],
        })
    return rec


def _stations_from_compact(station_of_task: list[int]) -> list[list[int]]:
    """Reconstruye la lista de estaciones desde el formato compacto."""
    k = max(station_of_task, default=0)
    out: list[list[int]] = [[] for _ in range(k)]
    for i, st in enumerate(station_of_task, start=1):
        if st:
            out[st - 1].append(i)
    return out


def evaluate_instance(inst: Instance, cycle_times: Iterable[int] | None = None,
                      tiebreak: str | None = None, rollout: bool = False,
                      verify: bool = False) -> list[dict]:
    """Registros de la instancia con cada uno de sus tiempos de ciclo."""
    values = list(cycle_times) if cycle_times is not None else cycle_times_of(inst)
    return [performance_record(inst, c, tiebreak, rollout, verify) for c in values]


def evaluate_instances(instances: Iterable[Instance], cycle_times: Iterable[int] | None = None,
                       tiebreak: str | None = None, rollout: bool = False,
                       verify: bool = False) -> Iterator[dict]:
    for inst in instances:
        yield from evaluate_instance(inst, cycle_times, tiebreak, rollout, verify)


# ============================================================================= persistencia
def write_records(records: Iterable[dict], path: str | Path) -> int:
    """Escribe los registros en ``.jsonl.gz`` de forma determinista (``mtime=0``)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    with open(path, "wb") as fh, gzip.GzipFile(filename="", mode="wb", fileobj=fh, mtime=0) as gz:
        for rec in records:
            gz.write((json.dumps(rec, ensure_ascii=False) + "\n").encode("utf-8"))
            count += 1
    return count


def read_records(path: str | Path) -> Iterator[dict]:
    with gzip.open(path, "rt", encoding="utf-8") as fh:
        for line in fh:
            if line.strip():
                yield json.loads(line)


FLAT_COLUMNS = ["instance_id", "base_instance_id", "family", "layer", "cell_id", "n", "cycle_time",
                "cycle_time_reference", "total_time", "lb1", "lb2", "lb", "K_min", "n_min_k",
                "tie_all_rules", "proven_optimal"]


def summary_frame(records: Iterable[dict]) -> pd.DataFrame:
    """Tabla plana (sin listas) para el análisis descriptivo: una fila por par (instancia, c)."""
    rows = []
    for rec in records:
        row = {k: rec.get(k) for k in FLAT_COLUMNS}
        row.update({f"K_r{r}": rec["K"][f"r{r}"] for r in RULE_IDS})
        row.update({f"error_r{r}": rec["error"][f"r{r}"] for r in RULE_IDS})
        row.update({f"idle_r{r}": rec["total_idle"][f"r{r}"] for r in RULE_IDS})
        row["min_k_rules"] = " ".join(f"R{r}" for r in rec["min_k_rules"])
        if "K_rollout" in rec:
            row["K_rollout"] = rec["K_rollout"]
            row["n_decision_states"] = rec.get("n_decision_states")
        rows.append(row)
    return pd.DataFrame(rows)


def rule_ranking(summary: pd.DataFrame, by: str | list[str] | None = None) -> pd.DataFrame:
    """K promedio por regla y SBS (``single best rule``) por grupo.

    El SBS del grupo es la regla con menor K promedio: es la referencia que el selector debe
    superar (acuerdo 10 de la reunión del 16-12-2026).
    """
    kcols = [f"K_r{r}" for r in RULE_IDS]
    keys = [by] if isinstance(by, str) else (by or [])
    groups = summary.groupby(keys, sort=False) if keys else [((), summary)]
    rows = []
    for gval, g in (groups if keys else groups):
        means = g[kcols].mean()
        sbs = int(means.idxmin()[3:])
        row = dict(zip(keys, gval if isinstance(gval, tuple) else (gval,))) if keys else {}
        row.update({
            "pairs": len(g),
            "sbs_rule": f"R{sbs}",
            "K_sbs": float(means.min()),
            "K_cocktail": float(g["K_min"].mean()),
            "gap_sbs_cocktail": float(means.min() - g["K_min"].mean()),
            "pct_other_beats_sbs": 100.0 * float((g["K_min"] < g[f"K_r{sbs}"]).mean()),
            "tie_all_pct": 100.0 * float(g["tie_all_rules"].mean()),
            "proven_optimal_pct": 100.0 * float(g["proven_optimal"].mean()),
            "mean_min_k_set_size": float(g["n_min_k"].mean()),
        })
        rows.append(row)
    return pd.DataFrame(rows)
