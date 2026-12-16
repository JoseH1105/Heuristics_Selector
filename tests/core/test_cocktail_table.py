"""Prueba de reproducción de la tabla publicada del cóctel (F2A §5).

Necesita las 269 instancias de Scholl en ``data/external/scholl/`` (o en la carpeta de la
variable de entorno ``SCHOLL_DIR``), en una de estas formas:
- archivos ``.alb`` (una instancia = grafo + tiempo de ciclo por archivo), o
- archivos ``.IN2`` más ``cycle_times.csv`` con columnas ``graph,cycle_time`` (una fila por instancia).

Si no están, la prueba se omite. Criterio: |media propia − media publicada| ≤ 0,02 por regla con
alguna variante de desempate. Si ninguna variante cumple, se documenta la diferencia (no se fuerza).
"""

import os
from pathlib import Path

import pandas as pd
import pytest

from salbp_selector.core import DEFAULT_TIEBREAK, RULE_IDS, TIEBREAKS, load_instance, run_cocktail

PUBLISHED = {1: 22.513, 2: 22.595, 3: 22.981, 4: 22.743, 5: 23.520, 6: 23.260, 7: 22.788,
             8: 23.186, 9: 22.535, 10: 22.535, 11: 22.751, 12: 22.881}
PUBLISHED_COCKTAIL = 22.290
# Diferencias medidas el 16-12-2026 sobre las 269 instancias con desempate por menor número de
# tarea (P1). Se probaron sin éxito: las tres variantes de desempate, el límite M de
# CS = M + 1 − ⌈PP/c⌉ con M = n, M = K(R1) y M = LB1, CS sin t_i, CS con piso y CI sin t_i.
# R6 es invariante al valor de M, así que la diferencia está en la definición de la regla y no
# en la implementación de CS: hay que contrastarla con Corominas, García-Villoria y Pastor (2012).
# Ver reports/F2C_hallazgos_validacion.txt. La prueba vigila que no aparezcan diferencias nuevas.
KNOWN_DEVIATIONS = {6: -0.546, 7: 0.045, 9: 0.197, 10: 0.008, 11: 0.019}
TOL = 0.02

ROOT = Path(__file__).resolve().parents[2]
SCHOLL = Path(os.environ.get("SCHOLL_DIR", ROOT / "data" / "external" / "scholl"))


def _load_scholl():
    albs = sorted(SCHOLL.rglob("*.alb")) if SCHOLL.exists() else []
    if albs:
        return [load_instance(p) for p in albs]
    csv = SCHOLL / "cycle_times.csv"
    if csv.exists():
        files = {p.stem.upper(): p for p in SCHOLL.rglob("*") if p.suffix.lower() == ".in2"}
        df = pd.read_csv(csv)
        return [load_instance(files[str(r.graph).upper()], int(r.cycle_time)) for r in df.itertuples()]
    return []


@pytest.mark.slow
def test_reproduce_cocktail_table():
    """Reproducción de la tabla publicada del cóctel (F2A §5, F2C §4.4).

    Criterio: las reglas sin desviación conocida quedan a 0,02 estaciones o menos de la media
    publicada; las conocidas no se alejan más de 0,02 de la desviación ya medida. La diferencia
    no se fuerza: se documenta (F2C §4.4).
    """
    insts = _load_scholl()
    if len(insts) == 0:
        pytest.skip(f"No se encontraron las instancias de Scholl en {SCHOLL}")
    assert len(insts) == 269, f"se esperaban 269 instancias y hay {len(insts)}"
    report = {}
    for tb in TIEBREAKS:
        res = [run_cocktail(i, tiebreak=tb) for i in insts]
        means = {r: sum(x["K"][r] for x in res) / len(res) for r in RULE_IDS}
        report[tb] = {r: means[r] - PUBLISHED[r] for r in RULE_IDS}
        report[tb][0] = sum(x["K_min"] for x in res) / len(res) - PUBLISHED_COCKTAIL
    diff = pd.DataFrame(report)
    print("\nDiferencia (propia − publicada) por regla y desempate (0 = cóctel):\n", diff.round(3))

    d = report[DEFAULT_TIEBREAK]
    exact = [r for r in RULE_IDS if r not in KNOWN_DEVIATIONS]
    bad = {r: round(d[r], 3) for r in exact if abs(d[r]) > TOL}
    assert not bad, f"reglas que antes reproducían la tabla y ahora no: {bad}"
    drifted = {r: round(d[r], 3) for r, expected in KNOWN_DEVIATIONS.items()
               if abs(d[r] - expected) > TOL}
    assert not drifted, f"desviaciones conocidas que cambiaron: {drifted} (esperadas {KNOWN_DEVIATIONS})"
    assert abs(d[0]) <= 0.05, f"el cóctel se aleja {d[0]:.3f} de la media publicada"
