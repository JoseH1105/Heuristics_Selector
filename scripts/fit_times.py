"""Estima los parámetros de las distribuciones de tiempos desde el conjunto público (F2C §2.5).

PB y PM se implementaron con desviaciones supuestas (0,15c y 0,05c). Este script toma los tiempos
reales de las instancias de Otto et al., los agrupa por distribución y ajusta por máxima
verosimilitud una normal truncada a [0,02c; c] (PB y PM) y una mezcla de dos normales truncadas
(BM, con p fijo en el valor del artículo o libre).

Uso::

    python scripts/fit_times.py --external data/external --out reports
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd
from scipy.optimize import minimize
from scipy.stats import norm

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from salbp_selector.core.io import load_instance  # noqa: E402

LO, HI = 0.02, 1.0


def _trunc_logpdf(x, mu, sd):
    sd = max(sd, 1e-6)
    z = norm.logpdf(x, mu, sd)
    mass = norm.cdf(HI, mu, sd) - norm.cdf(LO, mu, sd)
    return z - np.log(max(mass, 1e-12))


def fit_single(x):
    def nll(p):
        return -_trunc_logpdf(x, p[0], p[1]).sum()
    best = None
    for mu0 in (0.1, 0.3, 0.5):
        for sd0 in (0.05, 0.1, 0.2):
            r = minimize(nll, [mu0, sd0], method="Nelder-Mead",
                         options={"xatol": 1e-5, "fatol": 1e-3, "maxiter": 4000})
            if best is None or r.fun < best.fun:
                best = r
    return {"mean": round(float(best.x[0]), 4), "sd": round(float(abs(best.x[1])), 4),
            "nll": float(best.fun)}


def fit_mixture(x, p_low=None):
    free_p = p_low is None

    def nll(p):
        pl = np.clip(p[0], 0.01, 0.99) if free_p else p_low
        i = 1 if free_p else 0
        m1, s1, m2, s2 = p[i], abs(p[i + 1]), p[i + 2], abs(p[i + 3])
        a = np.exp(_trunc_logpdf(x, m1, s1)) * pl
        b = np.exp(_trunc_logpdf(x, m2, s2)) * (1 - pl)
        return -np.log(np.maximum(a + b, 1e-300)).sum()

    x0 = ([0.85] if free_p else []) + [0.10, 0.15, 0.50, 0.05]
    r = minimize(nll, x0, method="Nelder-Mead",
                 options={"xatol": 1e-5, "fatol": 1e-3, "maxiter": 20000, "maxfev": 20000})
    v = list(r.x)
    pl = float(np.clip(v.pop(0), 0.01, 0.99)) if free_p else p_low
    return {"p_low": round(pl, 4), "low_mean": round(float(v[0]), 4), "low_sd": round(abs(float(v[1])), 4),
            "high_mean": round(float(v[2]), 4), "high_sd": round(abs(float(v[3])), 4),
            "nll": float(r.fun)}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--external", default="data/external")
    ap.add_argument("--out", default="reports")
    ap.add_argument("--max-per-dist", type=int, default=200, help="instancias por distribución")
    args = ap.parse_args(argv)
    ext, out = Path(args.external), Path(args.out)
    cells = pd.read_csv(ext / "otto2013" / "cells.csv")
    pools: dict[str, list[float]] = {"pb": [], "bm": [], "pm": []}
    counts: dict[str, int] = {"pb": 0, "bm": 0, "pm": 0}
    for n in sorted(cells["n"].unique()):
        files = {p.stem: p for p in (ext / "otto2013" / f"n{n}").rglob("*.alb")}
        for r in cells[cells["n"] == n].itertuples():
            d = r.time_dist
            if d not in pools or counts[d] >= args.max_per_dist * len(cells["n"].unique()):
                continue
            p = files.get(r.file)
            if p is None:
                continue
            inst = load_instance(p)
            pools[d] += [t / inst.cycle_time for t in inst.times]
            counts[d] += 1

    result = {}
    rows = []
    for d, vals in pools.items():
        x = np.array(vals)
        emp = {"instancias": counts[d], "tiempos": len(x), "media": float(x.mean()),
               "sd": float(x.std(ddof=0)), "p05": float(np.quantile(x, 0.05)),
               "mediana": float(np.median(x)), "p95": float(np.quantile(x, 0.95)),
               "frac_sobre_0.35c": float((x > 0.35).mean())}
        if d == "bm":
            fit = fit_mixture(x, p_low=None)
            fit_fixed = fit_mixture(x, p_low=0.85)
            result[d] = {"empirico": emp, "ajuste_p_libre": fit, "ajuste_p_085": fit_fixed}
        else:
            fit = fit_single(x)
            result[d] = {"empirico": emp, "ajuste": fit}
        rows.append({"dist": d.upper(), **emp})
    (out / "F2C_ajuste_tiempos.json").write_text(json.dumps(result, indent=1, ensure_ascii=False),
                                                 encoding="utf-8")
    print(pd.DataFrame(rows).to_string(index=False, float_format=lambda v: f"{v:.4f}"))
    print()
    print(json.dumps(result, indent=1, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
