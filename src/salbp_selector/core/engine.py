"""Motor constructivo común (contrato §9).

Algoritmo orientado a estaciones: se abre una estación; entre las candidatas (disponibles y
que caben) se asigna la de mejor prioridad según la regla; si no hay candidatas y quedan
tareas, se cierra la estación y se abre otra. K de un estado terminal = estaciones cerradas + 1.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
import time

from .instance import Instance
from .rules import RULE_IDS, pick, rank_vector
from .state import ConstructionState, initial_state

Policy = Callable[[ConstructionState], int]  # devuelve rule_id


@dataclass
class Solution:
    instance_id: str
    K: int
    stations: list[list[int]]
    rule_sequence: list[int]  # regla aplicada en cada asignación (0 = sin decisión)
    seconds: float
    extra: dict = field(default_factory=dict)

    @property
    def task_sequence(self) -> list[int]:
        return [i for st in self.stations for i in st]

    def loads(self, inst: Instance) -> list[int]:
        return [sum(inst.t[i] for i in st) for st in self.stations]

    def station_of_task(self, n: int) -> list[int]:
        """Asignación en formato compacto (F2C §4.1): estación (1..K) de la tarea i en la
        posición i − 1. Es la forma en que se guarda la asignación en la tabla de desempeño."""
        out = [0] * n
        for k, st in enumerate(self.stations, start=1):
            for i in st:
                out[i - 1] = k
        return out

    def idle(self, inst: Instance) -> list[int]:
        """Tiempo ocioso de cada estación: c − carga."""
        return [inst.cycle_time - load for load in self.loads(inst)]

    def balance_summary(self, inst: Instance) -> dict:
        """Resumen de cargas de una solución (F2C §4.1): permite añadir más adelante un criterio
        secundario (tiempo ocioso o equilibrio de cargas) sin volver a ejecutar el motor."""
        loads = self.loads(inst)
        k = len(loads)
        c = inst.cycle_time
        total_idle = k * c - inst.total_time
        mean = inst.total_time / k if k else 0.0
        var = sum((x - mean) ** 2 for x in loads) / k if k else 0.0
        return {
            "loads": loads,
            "idle": [c - x for x in loads],
            "total_idle": total_idle,
            "max_idle": max((c - x for x in loads), default=0),
            "line_efficiency": inst.total_time / (k * c) if k else 0.0,
            "smoothness_index": var ** 0.5,
        }


def step(state: ConstructionState, rule_id: int) -> ConstructionState:
    """Devuelve un estado nuevo tras asignar exactamente una tarea con la regla ``rule_id``."""
    new = state.copy()
    task = pick(new, rule_id)
    new.apply(task, rule_id)
    return new


def run(inst: Instance, policy: Policy, tiebreak: str | None = None) -> Solution:
    """Aplica la política hasta el estado terminal."""
    t0 = time.perf_counter()
    state = initial_state(inst, tiebreak)
    while not state.is_terminal():
        r = policy(state)
        state.apply(pick(state, r), r)
    return Solution(inst.instance_id, state.num_stations, state.stations, state.rule_sequence,
                    time.perf_counter() - t0)


def run_rule(inst: Instance, rule_id: int, tiebreak: str | None = None) -> Solution:
    return run(inst, lambda _s: rule_id, tiebreak)


def complete_k(state: ConstructionState, rule_id: int) -> int:
    """K total si desde ``state`` se aplica la regla ``rule_id`` hasta el final.

    Versión rápida: no copia el estado completo ni guarda estaciones."""
    inst = state.instance
    rank = rank_vector(inst, rule_id, state.tiebreak)
    t = inst.t
    succ = inst.imm_succ
    pending = list(state.pending)
    available = state.available
    assigned = state.assigned
    full = inst.full_mask
    idle = state.idle
    closed = state.closed_stations
    c = inst.cycle_time
    big = inst.n + 2
    while assigned != full:
        best = -1
        best_rank = big
        m = available
        while m:
            low = m & -m
            i = low.bit_length() - 1
            m ^= low
            if t[i] <= idle and rank[i] < best_rank:
                best = i
                best_rank = rank[i]
        if best < 0:
            closed += 1
            idle = c
            continue
        bit = 1 << best
        assigned |= bit
        available &= ~bit
        idle -= t[best]
        for j in succ[best]:
            pending[j] -= 1
            if pending[j] == 0:
                available |= 1 << j
    return closed + 1


def run_cocktail(inst: Instance, tiebreak: str | None = None, detail: bool = False) -> dict:
    """Ejecuta las 12 reglas y conserva el menor K.

    Devuelve ``{"K": {r: K_r}, "seconds": {r: s_r}, "K_min", "min_k_rules", "seconds_total",
    "lb1", "lb2", "proven_optimal"}``.

    ``min_k_rules`` son las reglas que alcanzan el menor K entre las 12 (F2C §4.2: no es el
    conjunto óptimo del problema, porque otros métodos pueden dar menos estaciones).
    ``proven_optimal`` solo es cierto cuando K_min iguala máx(LB1, LB2): ahí sí está probado.

    Con ``detail`` añade, por regla, la asignación por estación en formato compacto, las cargas
    y el tiempo ocioso (F2C §4.1), de modo que un criterio secundario de desempate se pueda
    añadir después sin volver a ejecutar el motor.
    """
    ks: dict[int, int] = {}
    secs: dict[int, float] = {}
    stations: dict[int, list[int]] = {}
    loads: dict[int, list[int]] = {}
    idle: dict[int, list[int]] = {}
    for r in RULE_IDS:
        t0 = time.perf_counter()
        if detail:
            sol = run_rule(inst, r, tiebreak)
            ks[r] = sol.K
            stations[r] = sol.station_of_task(inst.n)
            loads[r] = sol.loads(inst)
            idle[r] = sol.idle(inst)
        else:
            ks[r] = complete_k(initial_state(inst, tiebreak), r)
        secs[r] = time.perf_counter() - t0
    k_min = min(ks.values())
    out = {
        "K": ks,
        "seconds": secs,
        "K_min": k_min,
        "min_k_rules": [r for r in RULE_IDS if ks[r] == k_min],
        "seconds_total": sum(secs.values()),
        "lb1": inst.lb1,
        "lb2": inst.lb2,
        "proven_optimal": k_min <= max(inst.lb1, inst.lb2),
    }
    if detail:
        out["stations"] = stations
        out["loads"] = loads
        out["idle"] = idle
    return out


def rule_error(ks: dict[int, int], rule_id: int) -> int:
    """Error de elegir ``rule_id`` (F2C §4.3): K_elegida − K_mínimo entre las 12. No es binario;
    si varias reglas empatan en el mínimo, todas cuestan 0."""
    return int(ks[rule_id]) - int(min(ks.values()))
