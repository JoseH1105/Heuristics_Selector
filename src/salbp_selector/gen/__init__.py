"""F2B/F2C: generador de instancias basado en SALBPGen (Otto, Otto y Scholl, 2013).

``generator`` mantiene las celdas del núcleo y la capa ampliada; ``families`` añade las familias
de experimentos de F2C §3 (cada factor fijo o en rango, incluido el tiempo de ciclo).
"""

from .families import (
    ARTICLE_OS_RANGE, CycleSpec, Draw, Factor, FamilyError, FamilySpec, core_cell_as_family,
    generate_family, generate_family_instance, load_families,
)
from .generator import (
    CORE_GRAPH_COMBOS, GENERATOR_VERSION, CellSpec, GenerationError, bottleneck_degree_range,
    bottleneck_min_degree, core_cells, derive_seed, generate, generate_batch, instance_id_for,
    load_config, os_tolerance, resolve_config, sample_extended_cell,
)
from .graphs import bottleneck_tasks, chain_tasks, graph_measures, order_strength
from .times import TIME_DISTS, sample_times

__all__ = [
    "ARTICLE_OS_RANGE", "CORE_GRAPH_COMBOS", "CellSpec", "CycleSpec", "Draw", "Factor",
    "FamilyError", "FamilySpec", "GENERATOR_VERSION", "GenerationError", "TIME_DISTS",
    "bottleneck_degree_range", "bottleneck_min_degree", "bottleneck_tasks", "chain_tasks",
    "core_cell_as_family", "core_cells", "derive_seed", "generate", "generate_batch",
    "generate_family", "generate_family_instance", "graph_measures", "instance_id_for",
    "load_config", "load_families", "order_strength", "os_tolerance", "resolve_config",
    "sample_extended_cell", "sample_times",
]
