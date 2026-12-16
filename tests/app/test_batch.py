"""Tablas del lote y paquete de exportación (apoyo de la app)."""

import io
import json
import zipfile

import pytest

from salbp_selector.app import (
    batch_frames, batch_manifest, batch_zip, instances_gz, rule_stats, sbs_rule, varying_factors,
)
from salbp_selector.core.rules import RULE_IDS
from salbp_selector.gen import FamilySpec, generate_family


def _family(**over) -> FamilySpec:
    base = {"family": "L", "n": {"fixed": 20}, "os": {"fixed": 0.6}, "structure": {"fixed": "mixed"},
            "time_dist": {"fixed": "bm"}, "instances": 3}
    return FamilySpec.from_dict({**base, **over})


@pytest.fixture(scope="module")
def lote():
    fam = _family(n={"range": [20, 30]},
                  cycle_time={"mode": "reference", "reference": 1000, "values": [1000, 1200]})
    insts = list(generate_family(fam, master_seed=31))
    idf, pdf = batch_frames(insts)
    return fam, insts, idf, pdf


def test_one_row_per_pair(lote):
    _, insts, idf, pdf = lote
    assert len(idf) == len(insts) == 3
    assert len(pdf) == 6                                   # dos tiempos de ciclo por instancia
    assert set(pdf["c"]) == {1000, 1200}
    assert len({(r.instance_id, r.c) for r in pdf.itertuples()}) == len(pdf)
    assert {f"K_R{r}" for r in RULE_IDS} <= set(pdf.columns)
    # "K mínimo" es de verdad el menor de las 12, y las reglas marcadas son las que lo alcanzan
    kcols = [f"K_R{r}" for r in RULE_IDS]
    assert (pdf[kcols].min(axis=1) == pdf["K mínimo"]).all()
    for _, row in pdf.iterrows():
        ganan = {int(x[1:]) for x in row["Reglas con menor K"].split()}
        assert ganan == {r for r in RULE_IDS if row[f"K_R{r}"] == row["K mínimo"]}
        assert row["Nº con menor K"] == len(ganan)
        assert row["Empate total"] == (len(ganan) == 12)
    # con más c no hacen falta más estaciones
    for iid, g in pdf.groupby("instance_id"):
        g = g.sort_values("c")
        assert list(g["K mínimo"]) == sorted(g["K mínimo"], reverse=True)


def test_rule_stats_and_sbs(lote):
    _, _, _, pdf = lote
    stats = rule_stats(pdf)
    assert len(stats) == 12 and list(stats["regla"]) == list(RULE_IDS)
    assert (stats["error_medio"] >= -1e-9).all()
    assert (stats["acierto_pct"].between(0, 100)).all()
    assert stats["acierto_pct"].max() > 0                  # alguna regla alcanza el mínimo
    sbs = sbs_rule(pdf)
    assert stats.loc[stats["regla"] == sbs, "K_medio"].iloc[0] == pytest.approx(stats["K_medio"].min())


def test_varying_factors_only_lists_what_moves(lote):
    _, _, _, pdf = lote
    assert set(varying_factors(pdf)) >= {"n", "c"}
    assert "Estructura" not in varying_factors(pdf)        # fija en la familia
    fijo = _family(cycle_time={"mode": "reference", "reference": 1000, "values": [1000]})
    _, pdf2 = batch_frames(list(generate_family(fijo, master_seed=3)))
    assert varying_factors(pdf2) in ([], ["OS"])           # solo el OS medido puede moverse


def test_zip_has_everything_and_a_readable_manifest(lote):
    fam, insts, idf, pdf = lote
    data, manifest = batch_zip(insts, idf, pdf, master_seed=31, family=fam)
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        names = set(z.namelist())
        man = json.loads(z.read("manifest.json"))
        assert z.read("LEEME.txt").decode().startswith("Lote generado")
        assert z.read("family.yaml").decode().startswith("family: L")
        assert len(z.read("performance_summary.csv").decode().splitlines()) == len(pdf) + 1
    assert names == {"instances.jsonl.gz", "manifest.json", "performance_summary.csv",
                     "instances_summary.csv", "rules_summary.csv", "family.yaml", "LEEME.txt"}
    assert man == manifest
    assert man["instances"] == 3 and man["pairs_instance_cycle"] == 6
    assert man["sha256_instances"] == __import__("hashlib").sha256(instances_gz(insts)).hexdigest()
    assert len(man["rules"]) == 12 and man["sbs_rule"].startswith("R")
    assert man["K_sbs"] >= man["K_cocktail"] and man["gap_sbs_cocktail"] >= -1e-9


def test_manifest_without_family_uses_the_cell(lote):
    from salbp_selector.gen import CellSpec, derive_seed, generate
    cell = CellSpec(20, 0.6, "mixed", "bm")
    insts = [generate(cell, derive_seed(1, "core", 0, k), index=k) for k in range(2)]
    idf, pdf = batch_frames(insts)
    man = batch_manifest(insts, idf, pdf, instances_gz(insts), master_seed=1, cell=cell)
    assert man["cell"]["cell_id"] == cell.cell_id and "family" not in man
    assert man["rejection_rate"] >= 0


def test_instances_gz_is_deterministic(lote):
    _, insts, _, _ = lote
    assert instances_gz(insts) == instances_gz(insts)
