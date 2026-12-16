"""Pruebas de la tabla de desempeño por par (instancia, c) — F2C §4.1 y §4.3."""

from pathlib import Path
import tempfile

import pytest

from salbp_selector.core import RULE_IDS, run_cocktail, run_rule, verify_solution
from salbp_selector.core.instance import Instance
from salbp_selector.dataset import (
    evaluate_instance, performance_record, read_records, rule_ranking, summary_frame, write_records,
)
from salbp_selector.dataset.performance import _stations_from_compact
from salbp_selector.gen import FamilySpec, generate_family


def test_lb2_by_hand():
    # c = 10: dos tareas con t > 5 no caben juntas; las de t = 5 van de dos en dos
    inst = Instance("lb2", 5, 10, (6, 7, 5, 5, 2), ())
    assert inst.lb2 == 2 + 1  # dos por encima de c/2 y una pareja de t = c/2
    assert inst.lb1 == 3 and inst.lb == 3
    assert Instance("lb2b", 3, 10, (1, 1, 1), ()).lb2 == 0


def test_record_has_every_rule_and_is_feasible(hand_instance):
    rec = performance_record(hand_instance, verify=True)
    assert rec["verify_errors"] == []
    assert set(rec["K"]) == {f"r{r}" for r in RULE_IDS}
    assert set(rec["stations"]) == set(rec["loads"]) == set(rec["idle"]) == set(rec["K"])
    for r in RULE_IDS:
        stations = _stations_from_compact(rec["stations"][f"r{r}"])
        assert len(stations) == rec["K"][f"r{r}"]
        assert verify_solution(hand_instance, stations) == []
        assert rec["loads"][f"r{r}"] == [sum(hand_instance.t[i] for i in s) for s in stations]
        assert all(l + i == hand_instance.cycle_time
                   for l, i in zip(rec["loads"][f"r{r}"], rec["idle"][f"r{r}"]))
    assert rec["error"][f"r{rec['min_k_rules'][0]}"] == 0
    assert min(rec["error"].values()) == 0


def test_detail_matches_the_fast_path(hand_instance):
    fast = run_cocktail(hand_instance)
    detailed = run_cocktail(hand_instance, detail=True)
    assert fast["K"] == detailed["K"] and fast["min_k_rules"] == detailed["min_k_rules"]
    for r in RULE_IDS:
        assert detailed["K"][r] == run_rule(hand_instance, r).K


def test_proven_optimal_only_when_k_equals_a_lower_bound(hand_instance):
    rec = performance_record(hand_instance)
    assert rec["proven_optimal"] == (rec["K_min"] <= max(rec["lb1"], rec["lb2"]))


def test_one_record_per_cycle_time():
    fam = FamilySpec.from_dict({
        "family": "P", "n": {"fixed": 20}, "os": {"fixed": 0.6}, "structure": {"fixed": "mixed"},
        "time_dist": {"fixed": "bm"}, "instances": 2,
        "cycle_time": {"mode": "reference", "reference": 1000, "values": [1000, 1200, 1500]}})
    insts = list(generate_family(fam, master_seed=9))
    recs = [r for i in insts for r in evaluate_instance(i)]
    assert len(recs) == 2 * 3
    assert {r["cycle_time"] for r in recs} == {1000, 1200, 1500}
    assert len({(r["instance_id"], r["cycle_time"]) for r in recs}) == len(recs)
    for r in recs:
        assert r["base_instance_id"] == r["instance_id"].split("-c")[0]
        assert r["family"] == "P" and r["engine_version"] >= 2
    # el mismo grafo con mayor c no necesita más estaciones
    by_inst = {}
    for r in recs:
        by_inst.setdefault(r["base_instance_id"], {})[r["cycle_time"]] = r["K_min"]
    for ks in by_inst.values():
        assert ks[1000] >= ks[1200] >= ks[1500]


def test_write_and_read_roundtrip_and_summary(hand_instance):
    recs = evaluate_instance(hand_instance, [10, 12], rollout=True)
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp) / "perf.jsonl.gz"
        assert write_records(recs, p) == 2
        back = list(read_records(p))
    assert [r["K_min"] for r in back] == [r["K_min"] for r in recs]
    assert all("decisions" in r and r["K_rollout"] <= r["K_min"] for r in back)
    s = summary_frame(back)
    assert len(s) == 2 and {f"K_r{r}" for r in RULE_IDS} <= set(s.columns)
    rank = rule_ranking(s, by="cycle_time")
    assert len(rank) == 2 and rank["sbs_rule"].str.startswith("R").all()
    assert (rank["gap_sbs_cocktail"] >= -1e-9).all()
