"""Las instancias públicas entran al flujo sin tratamiento especial (F2C §2.4 y §4.5).

Se omite si los conjuntos no están descargados. Para prepararlos::

    python scripts/prepare_external.py --src "C:/PFG/Datasets" --out data/external
"""

import os
from pathlib import Path

import pandas as pd
import pytest

from salbp_selector.core import run_cocktail, validate_instance
from salbp_selector.core.io import load_instance
from salbp_selector.dataset import evaluate_instance
from salbp_selector.gen.graphs import graph_measures

ROOT = Path(__file__).resolve().parents[2]
OTTO = Path(os.environ.get("OTTO_DIR", ROOT / "data" / "external" / "otto2013"))
SCHOLL = Path(os.environ.get("SCHOLL_DIR", ROOT / "data" / "external" / "scholl"))


def _otto(limit: int = 30):
    files = sorted(OTTO.rglob("*.alb"))[:limit] if OTTO.exists() else []
    if not files:
        pytest.skip(f"No están las instancias de Otto et al. en {OTTO}")
    return files


def test_alb_instances_load_and_validate():
    for p in _otto():
        inst = load_instance(p)
        assert validate_instance(inst) == [], f"{p.name}: {validate_instance(inst)}"
        assert inst.n == len(inst.times) and inst.cycle_time > 0
        assert all(1 <= i < j <= inst.n for i, j in inst.precedences)


def test_published_order_strength_matches_the_code():
    """El OS que trae el archivo .alb coincide con el que calcula el código."""
    for p in _otto(60):
        inst = load_instance(p)
        if "os_file" not in inst.meta:
            continue
        assert abs(graph_measures(inst.n, inst.precedences)["os"] - inst.meta["os_file"]) <= 5e-4


def test_public_instances_go_through_engine_and_features():
    for p in _otto(15):
        inst = load_instance(p)
        res = run_cocktail(inst)
        assert res["K_min"] >= max(inst.lb1, inst.lb2) or res["proven_optimal"]
        assert len(res["min_k_rules"]) >= 1
        recs = evaluate_instance(inst, verify=True)
        assert len(recs) == 1 and recs[0]["verify_errors"] == []
        g = graph_measures(inst.n, inst.precedences)
        assert 0.0 <= g["os"] <= 1.0 and g["n_stages"] >= 1


def test_cells_csv_matches_the_extracted_files():
    cells = OTTO / "cells.csv"
    if not cells.exists():
        pytest.skip("Falta cells.csv (ejecute scripts/prepare_external.py)")
    df = pd.read_csv(cells)
    stems = {p.stem for p in OTTO.rglob("*.alb")}
    assert set(df["file"]) <= stems
    assert set(df["structure"]) <= {"mixed", "chain", "bottleneck"}
    assert set(df["time_dist"]) <= {"pb", "bm", "pm"}


def test_scholl_cycle_times_cover_269_instances():
    csv = SCHOLL / "cycle_times.csv"
    if not csv.exists():
        pytest.skip(f"Falta {csv}")
    df = pd.read_csv(csv)
    assert len(df) == 269
    files = {p.stem.upper() for p in SCHOLL.glob("*.IN2")}
    assert set(df["graph"]) <= files
    inst = load_instance(SCHOLL / f"{df.iloc[0]['graph']}.IN2", int(df.iloc[0]["cycle_time"]))
    assert validate_instance(inst, require_topological=False) == []
