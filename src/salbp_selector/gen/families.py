"""Familias de experimentos (F2C §3).

Una **familia** es un conjunto de instancias en el que cada factor queda fijo o varía dentro de un
rango. Sustituye a la celda como unidad de generación: la celda del núcleo es el caso particular de
una familia con todos los factores fijos.

Cada instancia se genera a partir de una ``CellSpec`` sorteada desde la familia, así que el
procedimiento por etapas de ``graphs.py`` no cambia.

Factores (F2C §3.1)

| Factor | Clave | Forma |
|---|---|---|
| Número de tareas | ``n`` | ``{fixed: 50}`` o ``{range: [20, 50]}`` (entero uniforme) |
| Order strength | ``os`` | ``{fixed: 0.6}`` o ``{range: [0.2, 0.6]}`` (uniforme) |
| Estructura | ``structure`` | ``{fixed: mixed}`` o ``{choice: [mixed, chain, bottleneck], weights: [...]}`` |
| Tareas en cadenas | ``chain_share`` | ``{fixed: 0.40}`` o ``{range: [0.40, 0.60]}`` |
| Cuellos de botella | ``bottleneck_share``, ``bottleneck_degree`` | ``{range: [0.01, 0.06]}`` / ``{range: [8, 14]}`` |
| Distribución de tiempos | ``time_dist`` | ``{fixed: bm}`` o ``{choice: [pb, bm, pm]}`` |
| Parámetros de la distribución | ``time_params`` | extensión declarada (§3.5) |
| Tiempo de ciclo | ``cycle_time`` | opción A (varios c sobre el mismo grafo) u opción B (§3.6) |

Tiempo de ciclo

- **Opción A (por defecto).** ``mode: reference``: los tiempos se sortean una vez con el c de
  referencia y cada instancia se evalúa con todos los ``values``. Cambian t/c, LB1 y LB2, y con
  ellos K, sobre el mismo grafo. La unidad de evaluación es el par (instancia, c).
- **Opción B.** ``mode: generation``: c se sortea por instancia y los tiempos se generan en
  unidades absolutas con ese c. Cambia la proporción de tareas largas respecto al ciclo.

Para que t_i ≤ c en todos los c de la familia (§3.6), en la opción A el c de referencia no puede
superar al menor de los ``values``: los tiempos viven en [0,02·c_ref; c_ref].
"""

from __future__ import annotations

from collections.abc import Iterator
import copy
from dataclasses import dataclass, field
from pathlib import Path
import zlib

import numpy as np
import yaml

from ..core.instance import Instance
from .generator import (
    GENERATOR_VERSION, CellSpec, bottleneck_degree_range, derive_seed, generate, resolve_config,
)
from .times import TIME_DISTS

STRUCTURES = ("mixed", "chain", "bottleneck")
# Rangos del artículo (Otto, Otto y Scholl, 2013, §8). Fuera de ellos la familia debe declararse
# como extensión (F2C §3.4 y §3.5).
ARTICLE_OS_RANGE = {"mixed": (0.20, 0.90), "chain": (0.20, 0.60), "bottleneck": (0.20, 0.60)}
ARTICLE_N_RANGE = (20, 1000)


class FamilyError(ValueError):
    """La definición de la familia no es válida."""


# ================================================================================ factores
@dataclass(frozen=True)
class Factor:
    """Muestreador de un factor: ``fixed``, ``range`` o ``choice``."""

    kind: str  # "fixed" | "range" | "choice"
    value: object = None
    low: float | None = None
    high: float | None = None
    options: tuple = ()
    weights: tuple[float, ...] | None = None
    integer: bool = False
    decimals: int = 3

    @classmethod
    def parse(cls, spec, *, integer: bool = False, decimals: int = 3, name: str = "") -> "Factor":
        """Lee la forma YAML del factor. Un escalar suelto equivale a ``{fixed: valor}``."""
        if spec is None:
            raise FamilyError(f"factor {name}: definición vacía")
        if not isinstance(spec, dict):
            return cls("fixed", value=int(spec) if integer else spec)
        if "fixed" in spec:
            v = spec["fixed"]
            return cls("fixed", value=int(v) if integer else v)
        if "range" in spec:
            lo, hi = spec["range"]
            if float(hi) < float(lo):
                raise FamilyError(f"factor {name}: rango invertido [{lo}, {hi}]")
            return cls("range", low=float(lo), high=float(hi), integer=integer,
                       decimals=int(spec.get("decimals", decimals)))
        if "choice" in spec:
            opts = tuple(spec["choice"])
            if not opts:
                raise FamilyError(f"factor {name}: lista de opciones vacía")
            w = spec.get("weights")
            if w is not None and len(w) != len(opts):
                raise FamilyError(f"factor {name}: {len(w)} pesos para {len(opts)} opciones")
            return cls("choice", options=opts, weights=tuple(float(x) for x in w) if w else None)
        raise FamilyError(f"factor {name}: use fixed, range o choice (recibido {sorted(spec)})")

    def sample(self, rng: np.random.Generator):
        if self.kind == "fixed":
            return self.value
        if self.kind == "range":
            if self.integer:
                return int(rng.integers(int(self.low), int(self.high) + 1))
            return round(float(rng.uniform(self.low, self.high)), self.decimals)
        w = np.array(self.weights, dtype=float) if self.weights else None
        idx = int(rng.choice(len(self.options), p=w / w.sum() if w is not None else None))
        return self.options[idx]

    @property
    def span(self) -> tuple[float, float] | None:
        """Extremos que puede tomar el factor (para avisar de valores fuera del artículo)."""
        if self.kind == "fixed":
            v = self.value
            return (float(v), float(v)) if isinstance(v, (int, float)) else None
        if self.kind == "range":
            return (float(self.low), float(self.high))
        nums = [float(o) for o in self.options if isinstance(o, (int, float))]
        return (min(nums), max(nums)) if nums else None

    def to_dict(self) -> dict:
        if self.kind == "fixed":
            return {"fixed": self.value}
        if self.kind == "range":
            return {"range": [self.low, self.high]}
        d: dict = {"choice": list(self.options)}
        if self.weights:
            d["weights"] = list(self.weights)
        return d


# ================================================================================ familia
@dataclass(frozen=True)
class CycleSpec:
    """Tiempo de ciclo de la familia (F2C §3.6)."""

    mode: str = "reference"  # "reference" (opción A) | "generation" (opción B)
    reference: int = 1000
    values: tuple[int, ...] = (1000,)
    factor: Factor | None = None  # solo en modo generation

    @classmethod
    def parse(cls, spec) -> "CycleSpec":
        if spec is None:
            return cls()
        if not isinstance(spec, dict):
            c = int(spec)
            return cls("reference", c, (c,))
        mode = str(spec.get("mode", "reference")).lower()
        if mode not in ("reference", "generation"):
            raise FamilyError(f"cycle_time.mode debe ser reference o generation (recibido {mode})")
        if mode == "generation":
            inner = {k: v for k, v in spec.items() if k in ("fixed", "range", "choice", "weights")}
            factor = Factor.parse(inner or {"fixed": 1000}, integer=True, name="cycle_time")
            span = factor.span or (1000, 1000)
            return cls("generation", int(span[0]), tuple(sorted({int(span[0]), int(span[1])})), factor)
        if "values" in spec:
            values = tuple(sorted(int(v) for v in spec["values"]))
        elif "fixed" in spec:
            values = (int(spec["fixed"]),)
        elif "range" in spec:
            raise FamilyError("cycle_time: en modo reference use values: [c1, c2, …] o fixed")
        else:
            values = (1000,)
        reference = int(spec.get("reference", min(values)))
        if reference > min(values):
            raise FamilyError(
                f"cycle_time: el c de referencia ({reference}) supera al menor valor de evaluación "
                f"({min(values)}); los tiempos quedarían por encima de c (F2C §3.6)")
        return cls("reference", reference, values)

    def to_dict(self) -> dict:
        d: dict = {"mode": self.mode, "reference": self.reference, "values": list(self.values)}
        if self.factor is not None:
            d["factor"] = self.factor.to_dict()
        return d


@dataclass(frozen=True)
class FamilySpec:
    """Definición de una familia de experimentos."""

    family: str
    n: Factor
    os: Factor
    structure: Factor
    time_dist: Factor
    cycle: CycleSpec = field(default_factory=CycleSpec)
    chain_share: Factor | None = None
    bottleneck_share: Factor | None = None
    bottleneck_degree: Factor | None = None
    time_params: dict = field(default_factory=dict)  # extensión §3.5
    instances: int = 1000
    extension: bool = False
    notes: str = ""
    source: str = ""

    # ------------------------------------------------------------------ lectura
    @classmethod
    def from_dict(cls, d: dict, source: str = "") -> "FamilySpec":
        d = dict(d or {})
        name = str(d.get("family") or d.get("name") or "").strip()
        if not name:
            raise FamilyError("la familia necesita una clave 'family' con su identificador")
        known = {"family", "name", "n", "os", "structure", "time_dist", "cycle_time", "chain_share",
                 "bottleneck_share", "bottleneck_degree", "time_params", "instances", "extension",
                 "notes"}
        unknown = set(d) - known
        if unknown:
            raise FamilyError(f"familia {name}: claves desconocidas {sorted(unknown)}")
        fam = cls(
            family=name,
            n=Factor.parse(d.get("n", {"fixed": 50}), integer=True, name="n"),
            os=Factor.parse(d.get("os", {"fixed": 0.6}), name="os"),
            structure=Factor.parse(d.get("structure", {"fixed": "mixed"}), name="structure"),
            time_dist=Factor.parse(d.get("time_dist", {"fixed": "bm"}), name="time_dist"),
            cycle=CycleSpec.parse(d.get("cycle_time")),
            chain_share=(Factor.parse(d["chain_share"], name="chain_share")
                         if d.get("chain_share") is not None else None),
            bottleneck_share=(Factor.parse(d["bottleneck_share"], name="bottleneck_share")
                              if d.get("bottleneck_share") is not None else None),
            bottleneck_degree=(Factor.parse(d["bottleneck_degree"], integer=True,
                                            name="bottleneck_degree")
                               if d.get("bottleneck_degree") is not None else None),
            time_params=copy.deepcopy(d.get("time_params") or {}),
            instances=int(d.get("instances", 1000)),
            extension=bool(d.get("extension", False)),
            notes=str(d.get("notes", "")),
            source=source,
        )
        fam.validate()
        return fam

    @classmethod
    def load(cls, path: str | Path) -> "FamilySpec":
        path = Path(path)
        with open(path, encoding="utf-8") as fh:
            return cls.from_dict(yaml.safe_load(fh) or {}, source=path.as_posix())

    # --------------------------------------------------------------- validación
    def validate(self) -> None:
        for opt in (self.structure.options or ((self.structure.value,) if self.structure.kind == "fixed" else ())):
            if opt not in STRUCTURES:
                raise FamilyError(f"familia {self.family}: estructura desconocida {opt!r}")
        dists = self.time_dist.options or ((self.time_dist.value,) if self.time_dist.kind == "fixed" else ())
        for opt in dists:
            if opt not in TIME_DISTS:
                raise FamilyError(f"familia {self.family}: distribución de tiempos desconocida {opt!r}")
        if self.instances < 1:
            raise FamilyError(f"familia {self.family}: instances debe ser ≥ 1")
        warn = self.out_of_article_range()
        if warn and not self.extension:
            raise FamilyError(
                f"familia {self.family}: valores fuera de los rangos del artículo "
                f"({'; '.join(warn)}). Añada 'extension: true' para declararla como extensión "
                f"(F2C §3.4 y §3.5).")

    def out_of_article_range(self) -> list[str]:
        """Avisos por valores fuera de los rangos del artículo (F2C §3.4 y §3.5)."""
        out: list[str] = []
        span_n = self.n.span
        if span_n and (span_n[0] < ARTICLE_N_RANGE[0] or span_n[1] > ARTICLE_N_RANGE[1]):
            out.append(f"n en [{span_n[0]:.0f}, {span_n[1]:.0f}] fuera de "
                       f"[{ARTICLE_N_RANGE[0]}, {ARTICLE_N_RANGE[1]}]")
        span_os = self.os.span
        if span_os:
            structs = self.structure.options or (
                (self.structure.value,) if self.structure.kind == "fixed" else STRUCTURES)
            lo = min(ARTICLE_OS_RANGE[s][0] for s in structs)
            hi = max(ARTICLE_OS_RANGE[s][1] for s in structs)
            if span_os[0] < lo - 1e-9 or span_os[1] > hi + 1e-9:
                out.append(f"OS en [{span_os[0]:.2f}, {span_os[1]:.2f}] fuera de [{lo:.2f}, {hi:.2f}] "
                           f"para {', '.join(structs)}")
        if self.time_params:
            out.append("parámetros de la distribución de tiempos modificados (no están en el artículo)")
        return out

    # ------------------------------------------------------------------ muestreo
    @property
    def cell_index(self) -> int:
        """Índice estable de la familia para derivar semillas (CRC-32 del nombre)."""
        return int(zlib.crc32(self.family.encode("utf-8")) & 0xFFFF)

    def sample(self, rng: np.random.Generator, config: dict | None = None) -> "Draw":
        """Sortea una celda de la familia."""
        cfg = resolve_config(config)
        n = int(self.n.sample(rng))
        os_t = float(self.os.sample(rng))
        structure = str(self.structure.sample(rng))
        dist = str(self.time_dist.sample(rng))

        chain_share = None
        if self.chain_share is not None:
            chain_share = float(self.chain_share.sample(rng))
        elif structure == "chain":
            chain_share = float(cfg["structures"]["chain_min_share_core"])

        n_bn = deg = None
        if structure == "bottleneck":
            if self.bottleneck_share is not None:
                share = float(self.bottleneck_share.sample(rng))
                n_bn = max(1, int(round(share * n)))
            else:
                s_lo, s_hi = cfg["structures"]["bottleneck"]["share_range"]
                n_bn = max(1, int(rng.integers(max(1, int(np.ceil(s_lo * n - 1e-9))),
                                               max(1, int(np.floor(s_hi * n + 1e-9))) + 1)))
            if self.bottleneck_degree is not None:
                deg = int(self.bottleneck_degree.sample(rng))
            else:
                d_lo, d_hi = bottleneck_degree_range(n, cfg)
                deg = int(rng.integers(d_lo, d_hi + 1))

        if self.cycle.mode == "generation":
            c = int(self.cycle.factor.sample(rng))
            cycle_times = (c,)
            reference = c
        else:
            reference = int(self.cycle.reference)
            cycle_times = tuple(self.cycle.values)

        time_params = self._sample_time_params(rng)
        cell = CellSpec(n, round(os_t, 6), structure, dist, "family", chain_share, n_bn, deg,
                        reference, self.family)
        values = {"n": n, "os": round(os_t, 6), "structure": structure, "time_dist": dist,
                  "chain_share": chain_share, "n_bottlenecks": n_bn, "bottleneck_degree": deg,
                  "cycle_time_reference": reference, "cycle_times": list(cycle_times)}
        if time_params:
            values["time_params"] = time_params
        return Draw(cell=cell, cycle_times=cycle_times, time_params=time_params, values=values,
                    family=self.family)

    def _sample_time_params(self, rng: np.random.Generator) -> dict:
        """Sortea los parámetros de la distribución de tiempos (extensión §3.5)."""
        if not self.time_params:
            return {}
        out: dict = {}
        for dist, params in self.time_params.items():
            if not isinstance(params, dict):
                continue
            drawn = {}
            for key, spec in params.items():
                drawn[key] = Factor.parse(spec, name=f"time_params.{dist}.{key}").sample(rng)
            out[dist] = drawn
        return out

    def to_dict(self) -> dict:
        d = {"family": self.family, "n": self.n.to_dict(), "os": self.os.to_dict(),
             "structure": self.structure.to_dict(), "time_dist": self.time_dist.to_dict(),
             "cycle_time": self.cycle.to_dict(), "instances": self.instances,
             "extension": self.extension}
        if self.chain_share is not None:
            d["chain_share"] = self.chain_share.to_dict()
        if self.bottleneck_share is not None:
            d["bottleneck_share"] = self.bottleneck_share.to_dict()
        if self.bottleneck_degree is not None:
            d["bottleneck_degree"] = self.bottleneck_degree.to_dict()
        if self.time_params:
            d["time_params"] = self.time_params
        if self.notes:
            d["notes"] = self.notes
        if self.source:
            d["source"] = self.source
        return d


@dataclass(frozen=True)
class Draw:
    """Celda sorteada desde una familia, con su tiempo de ciclo y sus parámetros de tiempos."""

    cell: CellSpec
    cycle_times: tuple[int, ...]
    time_params: dict
    values: dict
    family: str


# ============================================================================== generación
def family_config(family: FamilySpec, draw: Draw, config: dict | None = None) -> dict:
    """Configuración del generador con los parámetros de tiempos sorteados de la familia."""
    cfg = resolve_config(config)
    if draw.time_params:
        for dist, params in draw.time_params.items():
            cfg["times"].setdefault(dist, {}).update(params)
    return cfg


def generate_family_instance(family: FamilySpec, index: int, master_seed: int,
                             config: dict | None = None,
                             skip_hashes: set[str] | None = None) -> Instance:
    """Genera la instancia ``index`` de la familia (celda sorteada + grafo + tiempos)."""
    cfg = resolve_config(config)
    cell_rng = np.random.default_rng(
        derive_seed(master_seed, "family", family.cell_index, index, purpose=0))
    draw = family.sample(cell_rng, cfg)
    cfg_i = family_config(family, draw, cfg)
    seed = derive_seed(master_seed, "family", family.cell_index, index, purpose=1)
    iid = f"gen-v{int(cfg_i['version'])}-{family.family}-{index:06d}"
    inst = generate(draw.cell, seed, cfg_i, index=index, skip_hashes=skip_hashes, instance_id=iid)
    meta = dict(inst.meta)
    meta.update({
        "family": family.family,
        "family_source": family.source,
        "extension": family.extension,
        "factor_values": draw.values,
        "cycle_time_reference": draw.cell.cycle_time,
        "cycle_times": list(draw.cycle_times),
        "cycle_time_mode": family.cycle.mode,
    })
    if draw.time_params:
        meta["time_params"] = draw.time_params
    # t_i ≤ c para cada c de la familia (F2C §3.6)
    c_min = min(draw.cycle_times)
    meta["times_fit_all_cycles"] = max(inst.times) <= c_min
    if not meta["times_fit_all_cycles"]:
        raise ValueError(
            f"{iid}: t_max = {max(inst.times)} supera el menor tiempo de ciclo de la familia ({c_min})")
    return Instance(inst.instance_id, inst.n, inst.cycle_time, inst.times, inst.precedences, meta)


def generate_family(family: FamilySpec, master_seed: int, config: dict | None = None,
                    instances: int | None = None,
                    skip_duplicates: bool = True) -> Iterator[Instance]:
    """Genera las instancias de la familia. Descarta duplicados exactos."""
    cfg = resolve_config(config)
    seen: set[str] | None = set() if skip_duplicates else None
    for k in range(int(instances if instances is not None else family.instances)):
        inst = generate_family_instance(family, k, master_seed, cfg, skip_hashes=seen)
        if seen is not None:
            seen.add(inst.meta["content_hash"])
        yield inst


def load_families(paths) -> list[FamilySpec]:
    """Lee varias definiciones de familia (archivos o carpetas con ``*.yaml``)."""
    out: list[FamilySpec] = []
    for p in paths:
        p = Path(p)
        if p.is_dir():
            # los archivos que empiezan por "_" son plantillas, no familias
            out += [FamilySpec.load(f) for f in sorted(p.glob("*.y*ml")) if not f.name.startswith("_")]
        else:
            out.append(FamilySpec.load(p))
    names = [f.family for f in out]
    dup = {x for x in names if names.count(x) > 1}
    if dup:
        raise FamilyError(f"identificadores de familia repetidos: {sorted(dup)}")
    return out


def core_cell_as_family(n: int, os_target: float, structure: str, time_dist: str,
                        cycle_time: int = 1000, instances: int = 1,
                        name: str | None = None) -> FamilySpec:
    """Familia con todos los factores fijos: reproduce la celda equivalente del núcleo (§4.5)."""
    code = {"mixed": "mix", "chain": "ch", "bottleneck": "bn"}[structure]
    fam = name or f"core-n{n}-os{int(round(os_target * 10)):02d}-{code}-{time_dist}"
    return FamilySpec.from_dict({
        "family": fam,
        "n": {"fixed": n},
        "os": {"fixed": os_target},
        "structure": {"fixed": structure},
        "time_dist": {"fixed": time_dist},
        "cycle_time": {"mode": "reference", "reference": cycle_time, "values": [cycle_time]},
        "instances": instances,
    })
