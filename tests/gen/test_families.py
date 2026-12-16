"""Pruebas de las familias de experimentos (F2C §4.5)."""

from collections import Counter
from pathlib import Path
import tempfile

import numpy as np
import pytest

from salbp_selector.core import run_cocktail, validate_instance
from salbp_selector.core.io import file_sha256, write_jsonl_gz
from salbp_selector.gen import (
    CellSpec, FamilyError, FamilySpec, bottleneck_degree_range, core_cell_as_family, core_cells,
    derive_seed, generate, generate_family, generate_family_instance, graph_measures, load_families,
    os_tolerance, resolve_config,
)
from salbp_selector.gen.generator import check_cell

CFG = resolve_config()
ROOT = Path(__file__).resolve().parents[2]


def _fam(**over) -> FamilySpec:
    base = {"family": "T", "n": {"fixed": 20}, "os": {"fixed": 0.6}, "structure": {"fixed": "mixed"},
            "time_dist": {"fixed": "bm"}, "instances": 5}
    return FamilySpec.from_dict({**base, **over})


# ------------------------------------------------- 1. familia fija = celda del núcleo
@pytest.mark.parametrize("ci", [0, 10, 25, 40, 62])
def test_fixed_family_reproduces_core_cell(ci):
    """Una familia con todos los factores fijos reproduce la celda equivalente del núcleo."""
    cell = core_cells()[ci]
    fam = core_cell_as_family(cell.n, cell.os_target, cell.structure, cell.time_dist,
                              cell.cycle_time, instances=3)
    drawn = fam.sample(np.random.default_rng(0), CFG)
    assert (drawn.cell.n, drawn.cell.os_target, drawn.cell.structure, drawn.cell.time_dist) == \
           (cell.n, cell.os_target, cell.structure, cell.time_dist)
    assert drawn.cell.cycle_time == cell.cycle_time and drawn.cycle_times == (cell.cycle_time,)
    for inst in generate_family(fam, master_seed=7):
        assert validate_instance(inst) == []
        g = graph_measures(inst.n, inst.precedences)
        # cumple exactamente los mismos criterios que la celda del núcleo
        real = CellSpec(cell.n, cell.os_target, cell.structure, cell.time_dist, "core",
                        inst.meta["chain_share_target"], inst.meta["n_bottlenecks_target"],
                        inst.meta["bottleneck_degree_target"], cell.cycle_time)
        assert check_cell(real, g, CFG) is None
        assert abs(g["os"] - cell.os_target) <= os_tolerance(cell.n, CFG) + 1e-12
        assert inst.meta["family"] == fam.family and inst.meta["layer"] == "family"


# --------------------------------------------------- 2. el muestreo respeta los rangos
def test_factor_sampling_covers_its_range():
    """Histogramas sobre 2000 celdas sorteadas: sin valores fuera de rango y sin huecos."""
    fam = _fam(n={"range": [20, 60]}, os={"range": [0.25, 0.85]},
               structure={"choice": ["mixed", "chain", "bottleneck"], "weights": [3, 2, 2]},
               time_dist={"choice": ["pb", "bm", "pm"]})
    rng = np.random.default_rng(0)
    draws = [fam.sample(rng, CFG) for _ in range(2000)]
    ns = np.array([d.cell.n for d in draws])
    os_v = np.array([d.cell.os_target for d in draws])
    assert ns.min() >= 20 and ns.max() <= 60
    assert os_v.min() >= 0.25 - 1e-9 and os_v.max() <= 0.85 + 1e-9
    # sin huecos: todos los enteros de n y los 10 tramos de OS aparecen
    assert set(ns.tolist()) == set(range(20, 61))
    assert (np.histogram(os_v, bins=10, range=(0.25, 0.85))[0] > 0).all()
    structs = Counter(d.cell.structure for d in draws)
    assert set(structs) == {"mixed", "chain", "bottleneck"}
    assert structs["mixed"] > structs["chain"]  # pesos 3-2-2
    assert set(d.cell.time_dist for d in draws) == {"pb", "bm", "pm"}
    # el grado de los cuellos de botella respeta el rango interpolado para su n
    for d in draws:
        if d.cell.structure == "bottleneck":
            lo, hi = bottleneck_degree_range(d.cell.n, CFG)
            assert lo <= d.cell.bottleneck_degree <= hi
            assert d.cell.n_bottlenecks >= 1


def test_fixed_factor_is_constant():
    fam = _fam(n={"fixed": 37}, os={"fixed": 0.42})
    rng = np.random.default_rng(1)
    draws = [fam.sample(rng, CFG) for _ in range(50)]
    assert {d.cell.n for d in draws} == {37}
    assert {d.cell.os_target for d in draws} == {0.42}


# --------------------------------------------- 3. reproducibilidad (huella SHA-256)
def test_same_family_and_seed_give_same_file():
    fam = _fam(n={"range": [20, 30]}, os={"range": [0.3, 0.6]}, instances=6)
    hashes = []
    with tempfile.TemporaryDirectory() as tmp:
        for k in range(2):
            insts = []
            for i in generate_family(fam, master_seed=4242):
                meta = {kk: v for kk, v in i.meta.items() if kk != "seconds"}
                insts.append(type(i)(i.instance_id, i.n, i.cycle_time, i.times, i.precedences, meta))
            p = Path(tmp) / f"run{k}.jsonl.gz"
            write_jsonl_gz(insts, p)
            hashes.append(file_sha256(p))
    assert hashes[0] == hashes[1]


def test_instance_ids_follow_the_family_pattern():
    fam = _fam(instances=3)
    ids = [i.instance_id for i in generate_family(fam, master_seed=1)]
    assert ids == ["gen-v1-T-000000", "gen-v1-T-000001", "gen-v1-T-000002"]


# ------------------------------------------------------ 4. varios tiempos de ciclo
def test_several_cycle_times_keep_graph_and_times():
    """La opción A no toca el grafo ni los tiempos: solo cambia c (y con él LB1, LB2 y K)."""
    fam = _fam(cycle_time={"mode": "reference", "reference": 1000, "values": [1000, 1200, 1500]},
               instances=2)
    for inst in generate_family(fam, master_seed=11):
        assert inst.meta["cycle_times"] == [1000, 1200, 1500]
        assert inst.cycle_time == 1000 and max(inst.times) <= 1000
        ks = []
        for c in inst.meta["cycle_times"]:
            other = inst.with_cycle_time(c)
            assert other.precedences == inst.precedences and other.times == inst.times
            assert other.cycle_time == c
            assert validate_instance(other) == []
            ks.append(run_cocktail(other)["K_min"])
        # al crecer c no hacen falta más estaciones
        assert ks == sorted(ks, reverse=True)


def test_reference_cycle_above_the_smallest_value_is_rejected():
    with pytest.raises(FamilyError, match="referencia"):
        _fam(cycle_time={"mode": "reference", "reference": 1500, "values": [1000, 1500]})


def test_generation_mode_samples_the_cycle_time():
    fam = _fam(cycle_time={"mode": "generation", "choice": [500, 800, 1100]}, instances=6)
    cs = {i.cycle_time for i in generate_family(fam, master_seed=3)}
    assert cs <= {500, 800, 1100}
    for inst in generate_family(fam, master_seed=3):
        assert max(inst.times) <= inst.cycle_time
        assert inst.meta["cycle_time_mode"] == "generation"


# ------------------------------------------------------------- avisos y extensión
def test_out_of_article_range_needs_extension():
    with pytest.raises(FamilyError, match="extension"):
        _fam(os={"range": [0.05, 0.95]})
    fam = _fam(os={"range": [0.05, 0.95]}, extension=True)
    assert fam.out_of_article_range()
    assert "OS" in fam.out_of_article_range()[0]


def test_chain_and_bottleneck_os_limits():
    # para CH el artículo llega a 0,6: 0,9 exige declarar la extensión
    with pytest.raises(FamilyError):
        _fam(structure={"fixed": "chain"}, os={"fixed": 0.9})
    assert _fam(structure={"fixed": "chain"}, os={"fixed": 0.6}).out_of_article_range() == []


def test_time_params_are_an_extension():
    fam = _fam(time_params={"bm": {"low_sd": {"range": [0.10, 0.20]}}}, extension=True)
    assert any("distribución" in w for w in fam.out_of_article_range())
    inst = generate_family_instance(fam, 0, 5)
    assert "time_params" in inst.meta and "low_sd" in inst.meta["time_params"]["bm"]


def test_unknown_keys_and_values_are_rejected():
    with pytest.raises(FamilyError, match="desconocidas"):
        FamilySpec.from_dict({"family": "X", "tamanio": {"fixed": 20}})
    with pytest.raises(FamilyError, match="estructura"):
        _fam(structure={"fixed": "arbol"})
    with pytest.raises(FamilyError, match="identificador"):
        FamilySpec.from_dict({"n": {"fixed": 20}})


# ---------------------------------------------------------- familias del proyecto
def test_project_families_load():
    fams = load_families([ROOT / "configs" / "experiments"])
    assert {f.family for f in fams} == {"E1", "E2", "E3"}
    e1 = next(f for f in fams if f.family == "E1")
    assert e1.n.span == (20.0, 50.0) and e1.cycle.values == (1000, 1200, 1500)
    for f in fams:
        inst = generate_family_instance(f, 0, 20261216)
        assert validate_instance(inst) == []
        assert inst.meta["family"] == f.family
