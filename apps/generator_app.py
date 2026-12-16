"""Generador de instancias SALBP-1: interfaz de apoyo (fuera del paquete).

Sirve para generar instancias del núcleo o de la capa ampliada, cargar instancias existentes
(.json, .alb, .IN2), ver el grafo por etapas, las tareas y los tiempos, resolver con las 12 reglas,
el cóctel y el rollout, y guardar o descargar el resultado.

Ejecutar desde la raíz del proyecto:

    streamlit run apps/generator_app.py
"""

from __future__ import annotations

from collections import Counter
import datetime as _dt
from html import escape
import inspect
from dataclasses import replace as _replace
import io
import json
from pathlib import Path
import random
import time
import zipfile

import yaml

import matplotlib

matplotlib.use("Agg")
from matplotlib.colors import LinearSegmentedColormap, to_hex, to_rgb  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import streamlit as st  # noqa: E402

import sys  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:  # sin `pip install -e .` (p. ej., en el navegador)
    sys.path.insert(0, str(ROOT / "src"))
# En GitHub Pages la app corre en el navegador (Pyodide): no hay disco del proyecto, solo descargas.
IN_BROWSER = sys.platform == "emscripten"

from salbp_selector.app import batch_frames, batch_zip, rule_stats, varying_factors  # noqa: E402
from salbp_selector.core import RULE_IDS, RULES, run_cocktail, run_rollout, run_rule, validate_instance  # noqa: E402
from salbp_selector.core.io import (  # noqa: E402
    instance_from_json, instance_to_alb, instance_to_json, parse_alb, parse_in2, save_instance,
    write_jsonl_gz,
)
from salbp_selector.gen import CellSpec, GenerationError, generate, load_config, os_tolerance  # noqa: E402
from salbp_selector.gen import sample_extended_cell  # noqa: E402
from salbp_selector.gen.families import (  # noqa: E402
    ARTICLE_OS_RANGE, FamilyError, FamilySpec, generate_family_instance,
)
from salbp_selector.gen.generator import (  # noqa: E402
    bottleneck_degree_range, bottleneck_min_degree, check_cell,
)
from salbp_selector.gen.graphs import graph_measures, levels  # noqa: E402
from salbp_selector.gen.times import time_bounds  # noqa: E402

CONFIG_PATH = ROOT / "configs" / "generator.yaml"
# st.dataframe admite selección de filas desde Streamlit 1.35; en versiones anteriores (algunas
# compilaciones de stlite) se cae a un selector clásico.
SUPPORTS_ROW_SELECTION = "on_select" in inspect.signature(st.dataframe).parameters

# ------------------------------------------------------------------------------ paleta
INK, MUTED, LINE, SURFACE = "#0F172A", "#64748B", "#E2E8F0", "#FFFFFF"
PRIMARY, PRIMARY_SOFT, PRIMARY_DARK = "#4F46E5", "#E0E7FF", "#3730A3"
TEAL, TEAL_SOFT = "#0D9488", "#CCFBF1"
AMBER, AMBER_SOFT = "#D97706", "#FEF3C7"
ROSE = "#E11D48"
NODE_FILL, NODE_LINE = "#F1F5F9", "#94A3B8"
STATION_COLORS = ["#6366F1", "#14B8A6", "#F59E0B", "#F43F5E", "#0EA5E9",
                  "#8B5CF6", "#84CC16", "#F97316", "#64748B", "#EC4899"]
TIME_CMAP = LinearSegmentedColormap.from_list("time", ["#EEF2FF", "#A5B4FC", "#4F46E5", "#312E81"])

STRUCTURES = {"mixed": "MIXED", "chain": "CH", "bottleneck": "BN"}
STRUCT_HELP = {
    "mixed": "Sin requisito de estructura.",
    "chain": "Al menos 40 % de tareas en cadenas.",
    "bottleneck": "Cuellos de botella de grado ≥ 8 (≥ 4 con n = 20).",
}
DISTS = {"pb": "PB", "bm": "BM", "pm": "PM"}
DIST_HELP = {
    "pb": "Pico inferior: predominan las tareas cortas.",
    "bm": "Bimodal: 85 % tareas cortas, 15 % cercanas a 0,5c.",
    "pm": "Pico central: tiempos cercanos a 0,5c; instancias más difíciles.",
}
CORE_OS = {"mixed": [0.2, 0.6, 0.9], "chain": [0.2, 0.6], "bottleneck": [0.2, 0.6]}
MODE_CAPTION = {
    "single": "Una instancia con todos los factores fijos, para mirarla por dentro.",
    "family": "Varias instancias con factores en rango, para ver qué cambia entre ellas.",
    "load": "Una instancia que ya existe, en .json, .alb o .IN2.",
}

# ------------------------------------------------------------------------------- ayudas
# Cada ayuda dice qué cambia en la instancia al mover el factor y qué significa cada opción.
HELP = {
    "layer": (
        "**Núcleo** — las 63 celdas del conjunto de referencia: n, OS y distribución en los valores "
        "exactos del artículo.\n\n"
        "**Ampliada** — los mismos factores con valores intermedios dentro de esos rangos: más "
        "variedad sin salirse del artículo."
    ),
    "ext_mode": (
        "**Aleatorios** — la semilla sortea también la celda dentro de los rangos de la capa "
        "ampliada.\n\n"
        "**Manuales** — tú fijas n, estructura, OS y distribución; la semilla solo sortea el grafo "
        "y los tiempos."
    ),
    "n": (
        "**Qué cambia:** el tamaño de la instancia. Más tareas significan más estaciones, más "
        "puntos donde las reglas pueden discrepar y más tiempo de cálculo del cóctel y del "
        "rollout.\n\n"
        "- **20** — el grafo entero se ve de un vistazo y resuelve al instante.\n"
        "- **50** — tamaño de referencia del conjunto público.\n"
        "- **100** — el más exigente de los tres."
    ),
    "os": (
        "**Qué cambia:** la fracción de pares de tareas ligados por precedencia, directa o "
        "indirecta. Al subir el OS el grafo se encadena: en cada paso quedan menos tareas "
        "disponibles para elegir, así que las 12 reglas coinciden más y la instancia se vuelve "
        "fácil.\n\n"
        "- **0,2** — grafo ancho, muchas tareas disponibles a la vez: es donde más se diferencian "
        "las reglas.\n"
        "- **0,6** — intermedio, el valor de referencia.\n"
        "- **0,9** — casi una cadena en serie: las 12 reglas empatan casi siempre. Solo aplica a "
        "MIXED."
    ),
    "structure": (
        "**Qué cambia:** cómo se reparten los arcos, con el mismo OS.\n\n"
        "- **MIXED** — sin requisito: etapas y arcos al azar.\n"
        "- **CH** — al menos el 40 % de las tareas en cadenas: tramos con una sola predecesora y "
        "una sola sucesora, que se arrastran casi en bloque y quitan libertad para ordenar.\n"
        "- **BN** — cuellos de botella: tareas que reúnen varias ramas y abren otras tantas, así "
        "que obligan a terminar un grupo antes de seguir. Grado ≥ 8 (≥ 4 con n = 20)."
    ),
    "dist": (
        "**Qué cambia:** cómo de largas son las tareas respecto al ciclo c y, con ello, cuántas "
        "caben por estación.\n\n"
        "- **PB** (pico inferior) — casi todas cortas, alrededor de 0,11c: caben muchas por "
        "estación y K sale bajo.\n"
        "- **BM** (bimodal) — 85 % cortas y 15 % cerca de 0,5c: la mezcla deja huecos difíciles de "
        "llenar y es donde más se nota la regla.\n"
        "- **PM** (pico central) — casi todas cerca de 0,5c: entran de dos en dos por estación, "
        "K sale alto y las reglas empatan mucho."
    ),
    "chain_share": (
        "**Qué cambia:** cuántas tareas quedan dentro de cadenas. Cuantas más, menos libertad hay "
        "para ordenar, porque la cadena se arrastra entera.\n\n"
        "El conjunto de referencia pide al menos 0,40 en las celdas CH."
    ),
    "bn_share": (
        "**Qué cambia:** cuántos cuellos de botella hay, como fracción de n. Cada uno concentra el "
        "grafo: hay que terminar sus ramas de entrada antes de abrir las de salida.\n\n"
        "El artículo usa entre el 1 % y el 6 % de las tareas."
    ),
    "bn_degree": (
        "**Qué cambia:** cuántas ramas reúne y abre cada cuello de botella (entradas más salidas). "
        "A mayor grado, más tareas quedan bloqueadas detrás de él.\n\n"
        "Por defecto el rango se interpola con n: 4-8 en n = 20 y 8-14 desde n = 50."
    ),
    "cycle_mode": (
        "**Qué cambia:** cómo entra el tiempo de ciclo c, que es la capacidad de cada estación.\n\n"
        "- **A · varios c** — los tiempos se sortean una vez y la misma instancia se evalúa con "
        "cada c. El grafo y los tiempos no cambian; sí t/c, LB1, LB2 y K. La unidad de evaluación "
        "pasa a ser el par (instancia, c).\n"
        "- **B · c sorteado** — se sortea un c por instancia y los tiempos se generan con él. "
        "Cambia la proporción de tareas largas respecto al ciclo."
    ),
    "cycle_values": (
        "**Qué cambia:** la capacidad de cada estación. Al subir c caben más tareas por estación, "
        "así que K baja y las reglas empatan más.\n\n"
        "Cada valor que marques añade un par (instancia, c) al lote, sobre el mismo grafo."
    ),
    "cycle_gen": (
        "**Qué cambia:** la capacidad de cada estación. Aquí los tiempos se generan con el c "
        "sorteado, así que la dificultad relativa no cambia tanto como en el modo A: lo que cambia "
        "es la proporción de tareas largas respecto al ciclo."
    ),
    "factor_kind": (
        "**Fijo** — el mismo valor en todas las instancias de la familia.\n\n"
        "**Rango** — se sortea un valor distinto por instancia, uniforme dentro del rango. Es lo "
        "que permite ver qué cambia en los resultados cuando ese factor se mueve."
    ),
    "family_name": (
        "Identificador de la familia. Entra en el instance_id (`gen-v1-{familia}-{índice}`) y da "
        "nombre a los archivos que exportes."
    ),
    "family_structs": (
        "**Qué cambia:** con una sola estructura, todas las instancias la comparten. Con varias, "
        "cada instancia sortea la suya con pesos iguales, así que la familia mezcla tipos de grafo."
    ),
    "family_dists": (
        "**Qué cambia:** con una sola distribución todas las instancias la comparten; con varias, "
        "cada instancia sortea la suya, así que la familia mezcla instancias fáciles y difíciles."
    ),
    "seed": (
        "**Qué cambia:** todo el sorteo (la celda de la familia, el grafo y los tiempos). Los "
        "mismos factores con la misma semilla dan siempre la misma instancia, en cualquier "
        "equipo.\n\n"
        "En modo familia es la semilla maestra: la instancia nº k del lote sale siempre igual."
    ),
    "generate": (
        "Una sola instancia. En modo familia es la nº 0 de la familia: la misma que encabeza el "
        "lote con esta semilla."
    ),
    "c_eval": (
        "**Qué cambia:** solo la capacidad de cada estación. El grafo y los tiempos son los "
        "mismos; cambian t/c, LB1, LB2 y, con ellos, K y qué reglas ganan.\n\n"
        "Al subir c caben más tareas por estación, así que K baja."
    ),
    "batch_size": (
        "Cuántas instancias se generan y se resuelven con las 12 reglas. Con pocas el SBS de la "
        "familia es ruidoso; con 50 o más empieza a ser estable."
    ),
    "color_mode": (
        "**Estructura** — resalta cadenas y cuellos de botella.\n\n"
        "**Tiempo** — el tono indica t_i/c: cuanto más oscuro, más larga la tarea.\n\n"
        "**Estación** — color según la estación en que la regla elegida coloca cada tarea."
    ),
    "rule_color": (
        "La regla cuya solución se pinta. Cambiarla no cambia la instancia, solo la asignación que "
        "se muestra."
    ),
    "focus": (
        "**Qué muestra:** de qué tareas depende la elegida y cuáles dependen de ella.\n\n"
        "- **Azul** — predecesoras: tienen que ir en su estación o antes.\n"
        "- **Ámbar** — sucesoras: van en su estación o después.\n"
        "- **Gris** — sin relación: pueden ir en cualquier orden respecto a ella."
    ),
    "show_times": "Muestra t_i debajo del número de tarea, para ver de un vistazo qué tareas son largas.",
    "mode": (
        "**Una instancia** — generas una sola y la miras por dentro: grafo, tareas, tiempos y las "
        "12 reglas.\n\n"
        "**Familia** — defines qué factores quedan fijos y cuáles varían, generas varias instancias "
        "de golpe y ves el conjunto: cómo se comportan las reglas y qué cambia a lo largo del "
        "factor variable. Cada instancia se puede abrir desde la lista.\n\n"
        "**Cargar archivo** — abres una instancia que ya existe (.json, .alb o .IN2) y la analizas "
        "igual que una generada."
    ),
    "generate_family": (
        "Genera las instancias de la familia y resuelve las 12 reglas en cada par (instancia, c). "
        "La misma semilla con los mismos factores repite la familia entera."
    ),
    "origin": (
        "**Generar** — crea una instancia nueva con los parámetros de abajo.\n\n"
        "**Cargar archivo** — abre una instancia que ya tengas y la analiza igual: por ejemplo una "
        "del conjunto público de Otto et al. (.alb) o de Scholl (.IN2). Sirve para comparar las "
        "propias con las de referencia en las mismas pestañas."
    ),
    "upload": (
        "**.json** — formato del proyecto, trae los metadatos de generación.\n\n"
        "**.alb** — formato de assembly-line-balancing.de; incluye el tiempo de ciclo.\n\n"
        "**.IN2** — formato clásico de Scholl: solo grafo y tiempos, así que hay que indicar el "
        "tiempo de ciclo aparte."
    ),
    "download_all": (
        "Un solo archivo con todo lo del lote: las instancias, el manifiesto, la tabla de "
        "desempeño por par (instancia, c), el resumen por instancia y por regla, el YAML de la "
        "familia y un LEEME que explica cada archivo."
    ),
    "trend_factor": (
        "**Qué muestra:** cómo cambian los resultados a lo largo del factor que dejaste en rango. "
        "Solo aparecen los factores que de verdad varían en este lote.\n\n"
        "Si las líneas de dos reglas se cruzan, la regla que conviene cambia con ese factor: es "
        "exactamente lo que el selector tiene que aprender."
    ),
    "trend_rules": (
        "Qué reglas seguir en las gráficas. Por defecto, el SBS del lote y las tres que más veces "
        "alcanzan el menor K."
    ),
    "open_instance": (
        "Carga esa instancia con ese tiempo de ciclo en las pestañas Grafo, Tareas, Tiempos y "
        "Heurísticas. El lote se conserva."
    ),
    "cycle_in2": (
        "Los archivos .IN2 no traen el tiempo de ciclo: cada grafo de Scholl se usa con varios. "
        "Al subirlo caben más tareas por estación y K baja."
    ),
}

st.set_page_config(page_title="Generador SALBP-1", page_icon=":material/account_tree:", layout="wide")

# Colores de tarjetas y bordes translúcidos y texto heredado: se leen bien con el tema claro del
# proyecto (.streamlit/config.toml) y también si Streamlit usa el tema oscuro del sistema.
UI_INK, UI_MUTED = "inherit", MUTED
UI_LINE, UI_SURFACE, UI_SUBTLE = "rgba(100,116,139,.22)", "rgba(148,163,184,.10)", "rgba(148,163,184,.07)"

CSS = f"""
<style>
.block-container {{padding-top: 3.2rem; padding-bottom: 3rem; max-width: 1440px;}}
/* Cabecera fija: el identificador y las etiquetas quedan visibles al bajar, justo bajo la barra de
   Streamlit (3.75rem). Se fija el contenedor del elemento, que es hijo directo del bloque principal. */
div[data-testid="stElementContainer"]:has(.hero),
div.element-container:has(.hero) {{position: sticky; top: 3.75rem; z-index: 50;}}
.hero {{background: #F8FAFC; padding: .55rem 0 .15rem; border-bottom: 1px solid {UI_LINE};
        box-shadow: 0 6px 8px -8px rgba(15, 23, 42, .25);}}
.hero .chips {{margin-bottom: .35rem;}}
h1, h2, h3 {{letter-spacing: -0.01em;}}
.step {{font-size: .72rem; font-weight: 700; color: {PRIMARY}; letter-spacing: .08em;
        text-transform: uppercase; margin: 1.1rem 0 .1rem;}}
.step-title {{font-size: .95rem; font-weight: 650; color: {UI_INK}; margin-bottom: .35rem;}}
.hero-id {{font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 1.45rem;
           font-weight: 650; color: {UI_INK}; margin: 0 0 .35rem; word-break: break-all;}}
.chips {{margin: .1rem 0 .8rem;}}
.chip {{display: inline-block; padding: 3px 11px; border-radius: 999px; font-size: .76rem;
        font-weight: 600; margin: 0 6px 6px 0; border: 1px solid transparent;}}
.chip-info {{background: {PRIMARY_SOFT}; color: {PRIMARY_DARK};}}
.chip-ok {{background: #DCFCE7; color: #166534;}}
.chip-bad {{background: #FFE4E6; color: #9F1239;}}
.chip-muted {{background: {UI_SURFACE}; color: {UI_MUTED}; border-color: {UI_LINE};}}
.kpi {{background: {UI_SURFACE}; border: 1px solid {UI_LINE}; border-radius: 14px; padding: 14px 16px 12px;
       height: 100%; box-shadow: 0 1px 2px rgba(15, 23, 42, .04);}}
.kpi .label {{font-size: .72rem; color: {UI_MUTED}; text-transform: uppercase; letter-spacing: .06em;
              font-weight: 600;}}
.kpi .value {{font-size: 1.7rem; font-weight: 700; color: {UI_INK}; line-height: 1.25; margin-top: 2px;}}
.kpi .sub {{font-size: .78rem; color: {UI_MUTED}; margin-top: 2px;}}
.osbar {{position: relative; height: 8px; background: {UI_LINE}; border-radius: 999px; margin: 9px 0 4px;}}
.osband {{position: absolute; top: 0; height: 8px; background: {PRIMARY_SOFT}; border-radius: 999px;}}
.osmark {{position: absolute; top: -4px; width: 4px; height: 16px; background: {PRIMARY}; border-radius: 2px;}}
.legend {{font-size: .8rem; color: {UI_INK}; margin: .2rem 0 .6rem;}}
.legend span.item {{margin-right: 16px; white-space: nowrap;}}
.legend span.dot {{display: inline-block; width: 11px; height: 11px; border-radius: 50%;
                   margin-right: 6px; vertical-align: -1px; border: 1.5px solid;}}
.empty {{background: {UI_SURFACE}; border: 1px solid {UI_LINE}; border-radius: 16px; padding: 26px 28px;}}
.empty h3 {{margin-top: 0;}}
.howto {{display: grid; grid-template-columns: repeat(3, 1fr); gap: 14px; margin-top: 14px;}}
.howto div {{background: {UI_SUBTLE}; border: 1px solid {UI_LINE}; border-radius: 12px; padding: 14px;}}
.howto b {{color: {PRIMARY}; display: block; font-size: .75rem; letter-spacing: .06em;}}
.muted {{color: {UI_MUTED}; font-size: .85rem;}}
</style>
"""
st.markdown(CSS, unsafe_allow_html=True)


@st.cache_data(show_spinner=False)
def get_config() -> dict:
    return load_config(CONFIG_PATH if CONFIG_PATH.exists() else None)


cfg = get_config()
C = int(cfg["cycle_time"])


# ================================================================================ utilidades
def soft(color: str, amount: float = 0.72) -> str:
    """Mezcla un color con blanco (amount = proporción de blanco)."""
    r, g, b = to_rgb(color)
    return to_hex((r + (1 - r) * amount, g + (1 - g) * amount, b + (1 - b) * amount))


def kpi(col, label: str, value, sub: str = "", extra_html: str = "") -> None:
    col.markdown(f'<div class="kpi"><div class="label">{escape(label)}</div>'
                 f'<div class="value">{value}</div>{extra_html}'
                 f'<div class="sub">{sub}</div></div>', unsafe_allow_html=True)


def chips(items: list[tuple[str, str]]) -> None:
    html = "".join(f'<span class="chip chip-{kind}">{escape(text)}</span>' for text, kind in items)
    st.markdown(f'<div class="chips">{html}</div>', unsafe_allow_html=True)


def legend(items: list[tuple[str, str, str]]) -> None:
    html = "".join(f'<span class="item"><span class="dot" style="background:{fill};border-color:{line}">'
                   f'</span>{escape(text)}</span>' for text, fill, line in items)
    st.markdown(f'<div class="legend">{html}</div>', unsafe_allow_html=True)


def style_axes(ax) -> None:
    ax.spines[["top", "right"]].set_visible(False)
    ax.spines[["left", "bottom"]].set_color(LINE)
    ax.tick_params(colors=MUTED, labelsize=9)
    ax.grid(axis="x", color="#EEF2F7", linewidth=0.8)
    ax.set_axisbelow(True)
    ax.xaxis.label.set_color(MUTED)
    ax.yaxis.label.set_color(MUTED)


def set_instance(inst, origin: str, keep_batch: bool = False) -> None:
    st.session_state["inst"] = inst
    st.session_state["origin"] = origin
    if not keep_batch:
        clear_keys("batch", "batch_pairs", "batch_rows", "batch_family", "batch_pick",
                   "batch_table")


def clear_keys(*keys: str) -> None:
    """Borra resultados guardados en la sesión (botones Limpiar)."""
    for key in keys:
        st.session_state.pop(key, None)


def clear_all() -> None:
    clear_keys("inst", "origin", "batch", "batch_pairs", "batch_rows", "batch_family",
               "batch_pick", "batch_table")
    for key in [k for k in st.session_state if str(k).startswith("rollout")]:
        st.session_state.pop(key, None)


def new_seed() -> None:
    st.session_state["seed"] = random.randint(0, 999_999)


def pick(label: str, options: list, default, fmt=str, key: str | None = None, help: str | None = None):
    """Control segmentado que nunca queda vacío."""
    value = st.segmented_control(label, options, default=default, format_func=fmt, key=key, help=help)
    return default if value is None else value


@st.cache_data(show_spinner=False, max_entries=256)
def cached_cocktail(inst_json: str, cycle_time: int | None = None) -> dict:
    inst = instance_from_json(inst_json)
    if cycle_time is not None and cycle_time != inst.cycle_time:
        inst = inst.with_cycle_time(cycle_time)
    return run_cocktail(inst)


@st.cache_data(show_spinner=False, max_entries=64)
def cached_stations(inst_json: str, rule: int) -> list[list[int]]:
    return run_rule(instance_from_json(inst_json), rule).stations


# ================================================================================= gráficos
def graph_dot(inst, g: dict, mode: str, stations, show_times: bool, focus: int | None) -> str:
    lev = levels(inst.n, inst.precedences)
    chains, bns = set(g["chain_task_list"]), set(g["bottleneck_tasks"])
    station_of = {i: k for k, st_ in enumerate(stations or []) for i in st_}
    anc = desc = 0
    if focus:
        anc, desc = inst.pred_all[focus], inst.succ_all[focus]
    size = 0.5 if show_times else 0.36
    out = ["digraph G {",
           'graph [rankdir=LR, bgcolor="transparent", nodesep=0.18, ranksep=0.5, splines=true];',
           f'node [shape=circle, style=filled, fixedsize=true, width={size}, fontname="Helvetica", '
           f'fontsize=10, penwidth=1.4];',
           f'edge [color="#B6C2D2", arrowsize=0.55, penwidth=1.0];']
    for i in range(1, inst.n + 1):
        font = INK
        if focus:
            if i == focus:
                fill, line, font = PRIMARY, PRIMARY_DARK, "#FFFFFF"
            elif (anc >> i) & 1:
                fill, line = PRIMARY_SOFT, PRIMARY
            elif (desc >> i) & 1:
                fill, line = AMBER_SOFT, AMBER
            else:
                fill, line, font = "#F8FAFC", "#E2E8F0", "#94A3B8"
        elif mode == "Estación" and station_of:
            base = STATION_COLORS[station_of[i] % len(STATION_COLORS)]
            fill, line = soft(base, 0.55), base
        elif mode == "Tiempo":
            x = inst.t[i] / inst.cycle_time
            fill, line = to_hex(TIME_CMAP(x)), PRIMARY_DARK
            font = "#FFFFFF" if x > 0.45 else INK
        else:
            if i in bns:
                fill, line = AMBER_SOFT, AMBER
            elif i in chains:
                fill, line = TEAL_SOFT, TEAL
            else:
                fill, line = NODE_FILL, NODE_LINE
        label = f"{i}\\n{inst.t[i]}" if show_times else str(i)
        tip = f"Tarea {i} | t = {inst.t[i]} | etapa {lev[i]} | NS = {inst.ns[i]}"
        out.append(f'{i} [label="{label}", fillcolor="{fill}", color="{line}", fontcolor="{font}", '
                   f'tooltip="{tip}"];')
    by_level: dict[int, list[int]] = {}
    for i in range(1, inst.n + 1):
        by_level.setdefault(lev[i], []).append(i)
    out += ["{rank=same; " + " ".join(map(str, nodes)) + ";}" for nodes in by_level.values()]
    up_set = anc | (1 << focus) if focus else 0
    down_set = desc | (1 << focus) if focus else 0
    for i, j in inst.precedences:
        if not focus:
            out.append(f"{i} -> {j};")
        elif (up_set >> i) & 1 and (up_set >> j) & 1:
            out.append(f'{i} -> {j} [color="{PRIMARY}", penwidth=1.6];')
        elif (down_set >> i) & 1 and (down_set >> j) & 1:
            out.append(f'{i} -> {j} [color="{AMBER}", penwidth=1.6];')
        else:
            out.append(f'{i} -> {j} [color="#E2E8F0"];')
    out.append("}")
    return "\n".join(out)


def fig_times(inst):
    x = np.array(inst.times) / inst.cycle_time
    fig, ax = plt.subplots(figsize=(7, 2.9))
    bins = np.linspace(0, 1, 26)
    counts, edges, patches = ax.hist(x, bins=bins, color=PRIMARY, edgecolor="white", linewidth=1)
    for p, left in zip(patches, edges[:-1]):
        p.set_facecolor(TIME_CMAP(0.25 + 0.7 * left))
    ax.axvline(x.mean(), color=ROSE, lw=1.4, ls="--")
    ax.text(x.mean(), ax.get_ylim()[1] * 0.95, f"  media {x.mean():.2f}", color=ROSE, fontsize=9, va="top")
    ax.set_xlabel("t_i / c")
    ax.set_ylabel("tareas")
    ax.set_xlim(0, 1)
    style_axes(ax)
    ax.grid(axis="y", color="#EEF2F7")
    fig.tight_layout()
    return fig


def fig_rules(res: dict, lb1: int):
    rules = list(RULES)
    ks = [res["K"][r] for r in rules]
    best = set(res["min_k_rules"])
    fig, ax = plt.subplots(figsize=(7, 3.9))
    y = np.arange(len(rules))[::-1]
    lo = min(lb1, min(ks)) - 1
    for yi, r, k in zip(y, rules, ks):
        color = PRIMARY if r in best else "#94A3B8"
        ax.hlines(yi, lo, k, color=soft(color, 0.55), lw=3)
        ax.plot(k, yi, "o", color=color, ms=9, zorder=3)
        ax.text(k + 0.12, yi, str(k), va="center", fontsize=9, color=INK if r in best else MUTED)
    ax.axvline(lb1, color=ROSE, ls="--", lw=1.3)
    ax.text(lb1, len(rules) - 0.2, " LB1", color=ROSE, fontsize=9, va="bottom")
    ax.set_yticks(y, [f"{RULES[r].code}  {RULES[r].name}" for r in rules])
    ax.set_xlim(lo, max(ks) + 1)
    ax.xaxis.get_major_locator().set_params(integer=True)
    ax.set_xlabel("estaciones K")
    style_axes(ax)
    fig.tight_layout()
    return fig


def fig_stations(inst, stations):
    k = len(stations)
    fig, ax = plt.subplots(figsize=(8, max(2.2, 0.42 * k + 0.9)))
    for s, tasks in enumerate(stations):
        left = 0
        base = STATION_COLORS[s % len(STATION_COLORS)]
        for j, task in enumerate(tasks):
            w = inst.t[task]
            ax.barh(s, w, left=left, color=soft(base, 0.25 if j % 2 == 0 else 0.5), edgecolor="white", height=0.72)
            if w >= 0.045 * inst.cycle_time:
                ax.text(left + w / 2, s, str(task), ha="center", va="center", fontsize=8, color=INK)
            left += w
        ax.text(inst.cycle_time * 1.01, s, f"{100 * left / inst.cycle_time:.0f} %", va="center",
                fontsize=8.5, color=MUTED)
    ax.axvline(inst.cycle_time, color=ROSE, lw=1.3, ls="--")
    ax.set_yticks(range(k), [f"E{s + 1}" for s in range(k)])
    ax.invert_yaxis()
    ax.set_xlim(0, inst.cycle_time * 1.08)
    ax.set_xlabel("tiempo acumulado en la estación (la línea es el ciclo c)")
    style_axes(ax)
    fig.tight_layout()
    return fig


def fig_batch(df: pd.DataFrame, target: float | None, tol: float | None):
    fig, axes = plt.subplots(1, 2, figsize=(9, 2.6))
    ax = axes[0]
    if target is not None:
        ax.axvspan(target - tol, target + tol, color=PRIMARY_SOFT)
    ax.hist(df["OS"], bins=15, color=PRIMARY, edgecolor="white")
    ax.set_xlabel("order strength medido")
    style_axes(ax)
    ax = axes[1]
    ax.hist(df["LB1"], bins=range(int(df["LB1"].min()), int(df["LB1"].max()) + 2), color=TEAL,
            edgecolor="white", align="left")
    ax.set_xlabel("LB1")
    style_axes(ax)
    fig.tight_layout()
    return fig


# ============================================================================ familias (F2C §3)
CYCLE_OPTIONS = [600, 800, 1000, 1200, 1500, 2000]
# Factores que una familia puede dejar variables, y su nombre en las gráficas.
FACTOR_LABELS = {"n": "número de tareas (n)", "OS": "order strength medido",
                 "c": "tiempo de ciclo c", "Estructura": "estructura del grafo",
                 "Tiempos": "distribución de tiempos"}


def _factor_controls(label: str, key: str, lo: float, hi: float, default, step: float,
                     integer: bool = False, fmt: str | None = None, help: str | None = None) -> dict:
    """Control de un factor numérico: fijo o rango (F2C §3.1)."""
    kind = pick(label, ["fixed", "range"], "fixed", fmt=lambda v: "Fijo" if v == "fixed" else "Rango",
                key=f"k_{key}", help=help or HELP["factor_kind"])
    inner = help or HELP["factor_kind"]
    if kind == "fixed":
        if integer:
            v = int(st.number_input(label, int(lo), int(hi), int(default), int(step),
                                    key=f"v_{key}", label_visibility="collapsed", help=inner))
        else:
            v = float(st.slider(label, float(lo), float(hi), float(default), float(step),
                                format=fmt, key=f"v_{key}", label_visibility="collapsed", help=inner))
        return {"fixed": v}
    a, b = st.slider(label, float(lo), float(hi), (float(default), float(hi)), float(step),
                     format=fmt, key=f"r_{key}", label_visibility="collapsed", help=inner)
    return {"range": [int(a), int(b)] if integer else [round(a, 3), round(b, 3)]}


def family_controls(cfg: dict) -> tuple[FamilySpec | None, list[str]]:
    """Controles de la familia en la barra lateral. Devuelve la familia y los avisos de extensión."""
    name = st.text_input("Identificador", "APP", key="fam_name",
                         help=HELP["family_name"]).strip() or "APP"
    spec: dict = {"family": name}
    spec["n"] = _factor_controls("Tareas (n)", "n", 10, 200, 50, 1, integer=True,
                                 help=HELP["n"] + "\n\n" + HELP["factor_kind"])
    spec["os"] = _factor_controls("Order strength", "os", 0.05, 0.95, 0.6, 0.01, fmt="%.2f",
                                  help=HELP["os"] + "\n\nRango del artículo: 0,20 a 0,90 "
                                       "(0,20 a 0,60 en CH y BN).")
    structs = st.multiselect("Estructura del grafo", list(STRUCTURES), default=["mixed"],
                             format_func=STRUCTURES.get, key="fam_struct",
                             help=HELP["structure"] + "\n\n" + HELP["family_structs"])
    structs = structs or ["mixed"]
    spec["structure"] = {"fixed": structs[0]} if len(structs) == 1 else {"choice": structs}
    dists = st.multiselect("Tiempos de tarea", list(DISTS), default=["bm"], format_func=DISTS.get,
                           key="fam_dist", help=HELP["dist"] + "\n\n" + HELP["family_dists"])
    dists = dists or ["bm"]
    spec["time_dist"] = {"fixed": dists[0]} if len(dists) == 1 else {"choice": dists}
    if "chain" in structs:
        spec["chain_share"] = _factor_controls("Tareas en cadenas", "chain", 0.1, 0.9, 0.40, 0.01,
                                               fmt="%.2f", help=HELP["chain_share"])
    if "bottleneck" in structs:
        spec["bottleneck_share"] = _factor_controls("Cuellos de botella (fracción de n)", "bnshare",
                                                    0.01, 0.20, 0.01, 0.01, fmt="%.2f",
                                                    help=HELP["bn_share"])
        spec["bottleneck_degree"] = _factor_controls("Grado del cuello de botella", "bndeg", 4, 20, 8, 1,
                                                     integer=True, help=HELP["bn_degree"])

    st.caption("**Tiempo de ciclo** (§3.6)")
    cmode = pick("Modo", ["reference", "generation"], "reference",
                 fmt=lambda v: "A · varios c" if v == "reference" else "B · c sorteado", key="fam_cmode",
                 help=HELP["cycle_mode"])
    if cmode == "reference":
        values = st.multiselect("Valores de c", CYCLE_OPTIONS, default=[1000], key="fam_cvals",
                                help=HELP["cycle_values"])
        values = sorted(values) or [1000]
        spec["cycle_time"] = {"mode": "reference", "reference": min(values), "values": values}
    else:
        spec["cycle_time"] = {"mode": "generation",
                              **_factor_controls("Tiempo de ciclo", "cgen", 200, 3000, 1000, 50,
                                                 integer=True, help=HELP["cycle_gen"])}
    spec["instances"] = 1   # lo fija el tamaño del lote al generar (paso 3)
    try:
        fam = FamilySpec.from_dict({**spec, "extension": True})
    except FamilyError as exc:
        st.error(f"Familia no válida: {exc}")
        return None, []
    warnings = fam.out_of_article_range()
    if not warnings:
        fam = FamilySpec.from_dict({**spec, "extension": False})
    extra = []
    if fam.cycle.mode == "reference" and len(fam.cycle.values) > 1:
        extra.append(f"{len(fam.cycle.values)} tiempos de ciclo por instancia")
    st.caption("Familia " + name + ": " + ", ".join(
        [f"n {_span_text(fam.n)}", f"OS {_span_text(fam.os)}",
         "/".join(STRUCTURES[x] for x in structs), "/".join(DISTS[x] for x in dists)] + extra))
    return fam, warnings


def _span_text(factor) -> str:
    sp = factor.span
    if sp is None:
        return "—"
    lo, hi = sp
    if abs(hi - lo) < 1e-9:
        return f"{lo:g}"
    return f"{lo:g}–{hi:g}"


def fig_rules_overview(stats: pd.DataFrame, k_cocktail: float):
    """Las 12 reglas en el lote: estaciones, error frente al mejor y aciertos (F2C §4.3).

    El eje de la primera vista se ajusta al rango de las reglas: las diferencias entre ellas son
    de décimas de estación, así que a escala completa no se verían. La variación no se dibuja
    sobre K (que depende sobre todo del tamaño de cada instancia) sino sobre el error, con el
    peor caso del lote.
    """
    rules = stats["regla"].tolist()
    x = np.arange(len(rules))
    sbs = int(stats.loc[stats["K_medio"].idxmin(), "regla"])
    colors = [PRIMARY if r == sbs else "#94A3B8" for r in rules]
    labels = [RULES[r].code for r in rules]
    fig, ax = plt.subplots(1, 3, figsize=(13, 3.2))

    lo = min(float(stats["K_medio"].min()), k_cocktail)
    hi = float(stats["K_medio"].max())
    pad = max((hi - lo) * 0.35, 0.02)
    ax[0].bar(x, stats["K_medio"] - (lo - pad), bottom=lo - pad, color=colors, edgecolor="white")
    ax[0].axhline(k_cocktail, color=TEAL, lw=1.5, ls="--")
    ax[0].text(len(rules) - 0.4, k_cocktail, " cóctel ", color=TEAL, fontsize=8.5, va="bottom",
               ha="right")
    ax[0].set_ylim(lo - pad, hi + pad)
    ax[0].set_title("Estaciones medias por regla", fontsize=10, color=INK)
    ax[0].set_ylabel("K")

    ax[1].bar(x, stats["error_medio"], color=colors, edgecolor="white")
    top = float(stats["error_medio"].max()) * 1.35 or 1.0
    ax[1].set_ylim(0, top)
    # El peor caso iría en otra escala (varias estaciones frente a décimas de media): va como cifra.
    for xi, worst in zip(x, stats["error_max"]):
        ax[1].text(xi, top * 0.95, str(int(worst)), ha="center", va="top", fontsize=7.5,
                   color=MUTED)
    ax[1].text(0.015, 0.95, "cifra gris: peor caso", transform=ax[1].transAxes, fontsize=7.5,
               color=MUTED, va="top")
    ax[1].set_title("Estaciones de más frente al mejor", fontsize=10, color=INK)
    ax[1].set_ylabel("K − K mínimo (media)")

    ax[2].bar(x, stats["acierto_pct"], color=colors, edgecolor="white")
    ax[2].set_title("Pares en que alcanza el menor K", fontsize=10, color=INK)
    ax[2].set_ylabel("%")
    ax[2].set_ylim(0, 100)

    for a in ax:
        a.set_xticks(x, labels, fontsize=8.5)
        style_axes(a)
        a.grid(axis="y", color="#EEF2F7")
    fig.tight_layout()
    return fig


def _bins_for(pdf: pd.DataFrame, factor: str, max_groups: int = 6):
    """Agrupa el factor: por valor si tiene pocos, en tramos de igual ancho si es continuo."""
    col = pdf[factor]
    if col.dtype == object or col.nunique() <= max_groups:
        keys = sorted(col.unique(), key=lambda v: (isinstance(v, str), v))
        fmt = (lambda v: f"{v:g}") if col.dtype != object else str
        return col, [fmt(k) for k in keys], keys
    edges = np.linspace(col.min(), col.max(), max_groups + 1)
    cut = pd.cut(col, bins=edges, include_lowest=True)
    keys = list(cut.cat.categories)
    entero = float(col.min()).is_integer() and float(col.max()).is_integer() and col.max() - col.min() >= max_groups
    if entero:
        labels = [f"{int(np.ceil(i.left))}–{int(np.floor(i.right))}" for i in keys]
    else:
        labels = [f"{i.left:.3g}–{i.right:.3g}" for i in keys]
    return cut, labels, keys


def fig_trend(pdf: pd.DataFrame, factor: str, highlight: list[int]):
    """Qué cambia a lo largo del factor que se dejó variable.

    Izquierda: la dificultad de las instancias (K del cóctel y LB1). Centro y derecha: cómo se
    comporta cada regla destacada, en estaciones de más y en frecuencia de acierto. Las dos
    últimas son comparables entre tramos; K a secas no lo es, porque depende sobre todo del
    tamaño y de la distribución de tiempos de cada instancia.
    """
    group, labels, keys = _bins_for(pdf, factor)
    x = np.arange(len(keys))
    grouped = pdf.groupby(group, observed=False)
    counts = [int(grouped.size().get(k, 0)) for k in keys]
    fig, ax = plt.subplots(1, 3, figsize=(13, 3.3))

    ax[0].plot(x, [grouped["K mínimo"].mean().get(k, np.nan) for k in keys], "o-", color=TEAL,
               lw=2.2, ms=5, label="cóctel")
    ax[0].plot(x, [grouped["LB1"].mean().get(k, np.nan) for k in keys], ":", color=ROSE, lw=1.6,
               label="LB1")
    ax[0].set_title("Dificultad de las instancias", fontsize=10, color=INK)
    ax[0].set_ylabel("K")
    ax[0].legend(fontsize=7.5, frameon=False)

    for j, r in enumerate(highlight):
        c = STATION_COLORS[j % len(STATION_COLORS)]
        err = grouped.apply(lambda g, r=r: float((g[f"K_R{r}"] - g["K mínimo"]).mean()),
                            include_groups=False)
        ax[1].plot(x, [err.get(k, np.nan) for k in keys], "o-", color=c, lw=1.6, ms=4,
                   label=RULES[r].code)
        share = grouped.apply(lambda g, r=r: 100.0 * float((g[f"K_R{r}"] == g["K mínimo"]).mean()),
                              include_groups=False)
        ax[2].plot(x, [share.get(k, np.nan) for k in keys], "o-", color=c, lw=1.6, ms=4,
                   label=RULES[r].code)
    ax[1].axhline(0, color=TEAL, lw=1.2, ls="--")
    ax[1].set_title("Estaciones de más frente al mejor", fontsize=10, color=INK)
    ax[1].set_ylabel("K − K mínimo")
    ax[2].set_title("Pares en que alcanza el menor K", fontsize=10, color=INK)
    ax[2].set_ylabel("%")
    ax[2].set_ylim(0, 102)
    for a in (ax[1], ax[2]):
        a.legend(fontsize=7.5, ncol=4, frameon=False)

    rot = 20 if max((len(t) for t in labels), default=0) > 5 else 0
    for a in ax:
        a.set_xticks(x, labels, fontsize=8.5, rotation=rot)
        a.set_xlabel(FACTOR_LABELS.get(factor, factor))
        style_axes(a)
        a.grid(axis="y", color="#EEF2F7")
    fig.text(0.995, 0.01, "pares por tramo: " + ", ".join(map(str, counts)), ha="right",
             fontsize=7.5, color=MUTED)
    fig.tight_layout(rect=(0, 0.04, 1, 1))
    return fig


# ============================================================== bloques de una instancia
LAYER_LABEL = {"core": "Núcleo", "extended": "Capa ampliada", "family": "Familia"}


def instance_context(inst):
    """Todo lo que necesitan los bloques de una instancia, calculado una sola vez."""
    return {"m": inst.meta, "g": graph_measures(inst.n, inst.precedences),
            "errors": validate_instance(inst), "json": instance_to_json(inst),
            "res": cached_cocktail(instance_to_json(inst))}


def instance_chips(inst, ctx, origin: str = "") -> None:
    """Identificador, validez y procedencia de la instancia."""
    m, errors = ctx["m"], ctx["errors"]
    head = [("Válida" if not errors else "Inválida", "ok" if not errors else "bad")]
    if m.get("layer"):
        head += [(LAYER_LABEL.get(m["layer"], m["layer"]), "info"),
                 (f"familia {m['family']}" if m.get("family") else f"celda {m.get('cell_id')}", "muted"),
                 (f"semilla {m.get('seed')}", "muted"),
                 (f"{m.get('attempts')} intento(s)", "muted")]
        if m.get("extension"):
            head.append(("extensión declarada", "info"))
    elif origin:
        head.append((f"Instancia {origin}", "muted"))
    head_html = "".join(f'<span class="chip chip-{kind}">{escape(text)}</span>' for text, kind in head)
    st.markdown(f'<div class="hero"><div class="hero-id">{escape(inst.instance_id)}</div>'
                f'<div class="chips">{head_html}</div></div>', unsafe_allow_html=True)


def instance_compliance(inst, ctx) -> float | None:
    """Cumplimiento de la celda y aviso de óptimo demostrado. Devuelve la tolerancia usada."""
    m, g, errors, res = ctx["m"], ctx["g"], ctx["errors"], ctx["res"]
    if errors:
        st.error("La instancia no es válida: " + "; ".join(errors))
    tol_used = None
    if "os_target" in m and m.get("structure"):
        tol = os_tolerance(inst.n, cfg)
        t_lo, t_hi = time_bounds(inst.cycle_time, cfg["times"])
        cell_real = CellSpec(inst.n, m["os_target"], m["structure"], m["time_dist"], m["layer"],
                             m.get("chain_share_target"), m.get("n_bottlenecks_target"),
                             m.get("bottleneck_degree_target"), inst.cycle_time)
        reason = check_cell(cell_real, g, cfg)
        os_ok = abs(g["os"] - m["os_target"]) <= tol + 1e-12
        if m["structure"] == "chain":
            struct_txt = f"cadenas {g['chain_share']:.0%} ≥ {cell_real.chain_share or 0.4:.0%}"
        elif m["structure"] == "bottleneck":
            struct_txt = f"cuello de botella de grado ≥ {bottleneck_min_degree(inst.n, cfg)}"
        else:
            struct_txt = "estructura libre"
        times_ok = all(t_lo <= t <= t_hi for t in inst.times)
        chips([(f"OS dentro de ±{tol}", "ok" if os_ok else "bad"),
               (struct_txt, "ok" if reason in (None, "os_out_of_tolerance") else "bad"),
               (f"tiempos en [{t_lo}, {t_hi}]", "ok" if times_ok else "bad"),
               ("grafo acíclico y numeración topológica", "ok" if not errors else "bad")])
        tol_used = tol
    if res["proven_optimal"]:
        chips([(f"óptimo demostrado: K = máx(LB1, LB2) = {max(inst.lb1, inst.lb2)}", "ok")])
    return tol_used


def instance_kpis(inst, ctx, tol_used: float | None) -> None:
    m, g, res = ctx["m"], ctx["g"], ctx["res"]
    os_target = m.get("os_target")
    os_html = ""
    if os_target is not None and tol_used is not None:
        left = max(0.0, os_target - tol_used) * 100
        width = (min(1.0, os_target + tol_used) - max(0.0, os_target - tol_used)) * 100
        os_html = (f'<div class="osbar"><div class="osband" style="left:{left:.1f}%;'
                   f'width:{max(width, 0.8):.1f}%"></div>'
                   f'<div class="osmark" style="left:calc({g["os"] * 100:.1f}% - 2px)"></div></div>')
    cols = st.columns(4)
    kpi(cols[0], "Tareas", inst.n, f"c = {inst.cycle_time} · Σt = {inst.total_time}")
    kpi(cols[1], "Order strength", f"{g['os']:.3f}",
        f"objetivo {os_target} ± {tol_used}" if os_target is not None else "medido", os_html)
    kpi(cols[2], "Estaciones (cóctel)", res["K_min"],
        f"LB1 = {inst.lb1} · LB2 = {inst.lb2} · {len(res['min_k_rules'])} de 12 reglas alcanzan el menor K")
    kpi(cols[3], "Etapas", g["n_stages"], f"{g['n_arcs']} arcos directos")
    st.write("")
    cols = st.columns(4)
    kpi(cols[0], "Tareas en cadena", f"{g['chain_share']:.0%}", f"{g['n_chain_tasks']} tareas")
    kpi(cols[1], "Cuellos de botella", g["n_bottlenecks"],
        "grados " + ", ".join(map(str, g["bottleneck_degrees"])) if g["bottleneck_degrees"] else "ninguno")
    kpi(cols[2], "Grado medio", f"{g['mean_degree']:.2f}",
        f"máx. entrada {g['max_in_degree']} · máx. salida {g['max_out_degree']}")
    x_t = np.array(inst.times) / inst.cycle_time
    kpi(cols[3], "Tiempo medio", f"{x_t.mean():.2f}c",
        f"desv. {x_t.std(ddof=1) if inst.n > 1 else 0:.2f}c")
    st.write("")


def block_graph(inst, ctx, key: str) -> None:
    g, res = ctx["g"], ctx["res"]
    c1, c2, c3, c4 = st.columns([2.2, 2, 1.6, 1.2], vertical_alignment="bottom")
    color_mode = c1.segmented_control("Color de los nodos", ["Estructura", "Tiempo", "Estación"],
                                      default="Estructura", key=f"color_mode_{key}",
                                      help=HELP["color_mode"]) or "Estructura"
    rule_color = c2.selectbox("Regla para las estaciones", list(RULES),
                              format_func=lambda r: f"{RULES[r].code} · {RULES[r].name}",
                              index=res["min_k_rules"][0] - 1, disabled=color_mode != "Estación",
                              key=f"rule_color_{key}", help=HELP["rule_color"])
    focus = c3.selectbox("Resaltar una tarea", [None, *range(1, inst.n + 1)],
                         format_func=lambda v: "Ninguna" if v is None else f"Tarea {v}",
                         key=f"focus_task_{key}", help=HELP["focus"])
    show_times = c4.toggle("Tiempos", value=inst.n <= 50, key=f"show_times_{key}",
                           help=HELP["show_times"])
    stations = cached_stations(ctx["json"], rule_color) if color_mode == "Estación" else None

    if focus:
        legend([(f"Tarea {focus}", PRIMARY, PRIMARY_DARK),
                (f"{inst.pred_all[focus].bit_count()} predecesoras", PRIMARY_SOFT, PRIMARY),
                (f"{inst.succ_all[focus].bit_count()} sucesoras", AMBER_SOFT, AMBER),
                ("sin relación", "#F8FAFC", "#E2E8F0")])
    elif color_mode == "Estructura":
        legend([("cuello de botella", AMBER_SOFT, AMBER), ("tarea de cadena", TEAL_SOFT, TEAL),
                ("resto", NODE_FILL, NODE_LINE)])
    elif color_mode == "Tiempo":
        legend([("tarea corta", to_hex(TIME_CMAP(0.05)), PRIMARY_DARK),
                ("media", to_hex(TIME_CMAP(0.45)), PRIMARY_DARK),
                ("cercana a c", to_hex(TIME_CMAP(0.95)), PRIMARY_DARK)])
    else:
        legend([(f"E{k + 1}", soft(STATION_COLORS[k % len(STATION_COLORS)], 0.55),
                 STATION_COLORS[k % len(STATION_COLORS)]) for k in range(min(len(stations), 10))]
               + ([("…", "#FFFFFF", "#FFFFFF")] if len(stations) > 10 else []))
    with st.container(border=True):
        # Grafos con pocas etapas se dibujan a tamaño natural; los anchos se ajustan al contenedor.
        st.graphviz_chart(graph_dot(inst, g, color_mode, stations, show_times, focus),
                          width="stretch" if g["n_stages"] > 11 else "content")
    st.caption("Columnas: etapas (camino más largo desde las tareas iniciales). "
               "Al pasar el cursor sobre un nodo se ven su tiempo y su número de sucesoras.")


def block_tasks(inst, ctx, key: str) -> None:
    g = ctx["g"]
    lev = levels(inst.n, inst.precedences)
    chains_set, bns_set = set(g["chain_task_list"]), set(g["bottleneck_tasks"])
    df_tasks = pd.DataFrame([{
        "Tarea": i, "t_i": inst.t[i], "t_i / c": inst.t[i] / inst.cycle_time, "Etapa": lev[i],
        "Papel": "cuello de botella" if i in bns_set else "cadena" if i in chains_set else "",
        "Predecesoras": ", ".join(map(str, inst.imm_pred[i])) or "",
        "Sucesoras": ", ".join(map(str, inst.imm_succ[i])) or "",
        "NSI": inst.nsi[i], "NS": inst.ns[i], "PP": inst.pp[i], "CI": inst.ci[i], "CS": inst.cs[i],
        "Holgura": inst.cs[i] - inst.ci[i]} for i in range(1, inst.n + 1)])
    c1, c2 = st.columns([3, 1], vertical_alignment="bottom")
    query = c1.text_input("Filtrar", placeholder="Número de tarea o papel (cadena, cuello)",
                          label_visibility="collapsed", key=f"task_q_{key}")
    c2.download_button("Descargar CSV", df_tasks.to_csv(index=False),
                       f"{inst.instance_id}-tareas.csv", "text/csv", icon=":material/download:",
                       width="stretch", key=f"task_dl_{key}")
    if query:
        q = query.strip().lower()
        df_tasks = df_tasks[df_tasks["Tarea"].astype(str).eq(q)
                            | df_tasks["Papel"].str.contains(q, case=False)]
    st.dataframe(
        df_tasks, hide_index=True, width="stretch", height=min(560, 38 + 35 * len(df_tasks)),
        column_config={
            "t_i / c": st.column_config.ProgressColumn("t_i / c", min_value=0.0, max_value=1.0,
                                                       format="%.2f"),
            "NS": st.column_config.NumberColumn("NS", help="Número de sucesoras (todas)"),
            "NSI": st.column_config.NumberColumn("NSI", help="Sucesoras inmediatas"),
            "PP": st.column_config.NumberColumn("PP", help="Peso posicional: t_i más los tiempos de "
                                                           "todas sus sucesoras"),
            "CI": st.column_config.NumberColumn("CI", help="Cota inferior de estación"),
            "CS": st.column_config.NumberColumn("CS", help="Cota superior de estación")})
    st.caption("NS, NSI, PP, CI y CS: atributos que usan las reglas de prioridad.")


def block_times(inst, ctx) -> None:
    x_t = np.array(inst.times) / inst.cycle_time
    c1, c2 = st.columns([3, 1.3])
    with c1:
        st.pyplot(fig_times(inst), width="stretch")
    with c2:
        for label, value in [("Suma de tiempos", f"{inst.total_time}"),
                             ("Tarea más corta", f"{min(inst.times)}"),
                             ("Tarea más larga", f"{max(inst.times)}"),
                             ("Tareas > c/2", f"{int((x_t > 0.5).sum())}"),
                             ("LB1 = ⌈Σt / c⌉", f"{inst.lb1}"),
                             ("LB2 (tareas > c/2)", f"{inst.lb2}")]:
            st.markdown(f'<div class="kpi" style="margin-bottom:8px;padding:10px 14px">'
                        f'<div class="label">{label}</div>'
                        f'<div class="value" style="font-size:1.2rem">{value}</div></div>',
                        unsafe_allow_html=True)
    if ctx["m"].get("time_dist"):
        st.caption(f"Distribución {DISTS[ctx['m']['time_dist']]}: {DIST_HELP[ctx['m']['time_dist']]}")


def block_rules(inst, ctx, key: str) -> None:
    res = ctx["res"]
    c1, c2 = st.columns([1.35, 1])
    with c1:
        st.markdown("**Estaciones con cada regla**")
        st.pyplot(fig_rules(res, inst.lb1), width="stretch")
        st.caption("Azul: las reglas que alcanzan el menor K entre las 12 (resultado del cóctel). "
                   "No es el óptimo del problema: otros métodos pueden dar menos estaciones. "
                   "Línea roja: cota inferior LB1.")
    with c2:
        st.markdown("**Resumen**")
        k_sorted = sorted(RULES, key=lambda r: (res["K"][r], r))
        df_rules = pd.DataFrame([{"Regla": RULES[r].code, "Criterio": RULES[r].name,
                                  "K": res["K"][r], "Error": res["K"][r] - res["K_min"],
                                  "ms": round(1000 * res["seconds"][r], 2)} for r in k_sorted])
        st.dataframe(df_rules, hide_index=True, width="stretch", height=455, column_config={
            "Error": st.column_config.NumberColumn(
                help="Estaciones de más frente al menor K entre las 12 (F2C §4.3): es la medida "
                     "con la que se evalúa al selector. No es binaria.")})

    ro_key = f"rollout::{inst.instance_id}"
    with st.container(border=True):
        c1, c2 = st.columns([3, 1], vertical_alignment="center")
        c1.markdown(
            "**Rollout**  \n"
            "Antes de asignar cada tarea, simula el resto de la solución con cada una de las 12 "
            "reglas (un cóctel desde ese punto) y asigna la tarea con la regla que termina con "
            "menos estaciones. La regla puede cambiar de una asignación a otra. El resultado nunca "
            "usa más estaciones que el cóctel.")
        with c2:
            if st.button("Ejecutar rollout", icon=":material/route:", width="stretch",
                         key=f"ro_run_{key}"):
                with st.spinner("Simulando"):
                    st.session_state[ro_key] = run_rollout(inst, record=True)
            if ro_key in st.session_state:
                st.button("Borrar resultado", icon=":material/delete:", width="stretch",
                          key=f"ro_clear_{key}", on_click=clear_keys, args=(ro_key,))
        if ro_key in st.session_state:
            ro, recs = st.session_state[ro_key]
            assigned = Counter(ro.rule_sequence)
            decided = Counter(r.applied_rule for r in recs)
            used = sorted((r for r in assigned if r), key=lambda r: (-assigned[r], r))
            cols = st.columns(4)
            kpi(cols[0], "Estaciones (rollout)", ro.K, f"cóctel {res['K_min']} · LB1 {inst.lb1}")
            kpi(cols[1], "Reglas usadas", len(used),
                ", ".join(RULES[r].code for r in used) or "ninguna")
            kpi(cols[2], "Puntos de decisión", len(recs),
                "asignaciones en las que las 12 reglas no eligen la misma tarea")
            kpi(cols[3], "Tiempo de cálculo", f"{ro.seconds:.2f} s",
                "mejora al cóctel" if ro.K < res["K_min"] else "igual que el cóctel")
            st.write("")
            rows_ro = [{"Regla": RULES[r].code, "Criterio": RULES[r].name,
                        "Veces elegida": decided[r], "Tareas asignadas": assigned[r],
                        "% de las tareas": 100 * assigned[r] / inst.n} for r in used]
            if assigned[0]:
                rows_ro.append({"Regla": "(ninguna)", "Criterio": "Antes de la primera decisión",
                                "Veces elegida": 0, "Tareas asignadas": assigned[0],
                                "% de las tareas": 100 * assigned[0] / inst.n})
            st.dataframe(pd.DataFrame(rows_ro), hide_index=True, width="stretch", column_config={
                "% de las tareas": st.column_config.ProgressColumn(min_value=0.0, max_value=100.0,
                                                                   format="%.0f %%"),
                "Veces elegida": st.column_config.NumberColumn(
                    help="Puntos de decisión en los que el rollout eligió esta regla."),
                "Tareas asignadas": st.column_config.NumberColumn(
                    help="Tareas asignadas mientras esta regla estaba activa, incluidas las "
                         "asignaciones en las que todas las reglas coinciden.")})

    st.markdown("**Asignación por estación**")
    rule_sel = st.selectbox("Regla", list(RULES),
                            format_func=lambda r: f"{RULES[r].code} · {RULES[r].name}",
                            index=res["min_k_rules"][0] - 1, key=f"rule_loads_{key}")
    sol_st = cached_stations(ctx["json"], rule_sel)
    st.pyplot(fig_stations(inst, sol_st), width="stretch")
    util = inst.total_time / (len(sol_st) * inst.cycle_time)
    st.caption(f"{len(sol_st)} estaciones con {RULES[rule_sel].code}, utilización media {util:.0%}. "
               "Cada bloque es una tarea; a la derecha, la carga de la estación.")


def block_export(inst) -> None:
    c1, c2 = st.columns(2)
    with c1, st.container(border=True):
        st.markdown("**Descargar**")
        st.download_button("JSON del proyecto", instance_to_json(inst, indent=1),
                           f"{inst.instance_id}.json", "application/json",
                           icon=":material/data_object:", width="stretch")
        st.download_button("Formato .alb", instance_to_alb(inst), f"{inst.instance_id}.alb",
                           "text/plain", icon=":material/description:", width="stretch")
    with c2, st.container(border=True):
        st.markdown("**Guardar en el proyecto**")
        if IN_BROWSER:
            st.caption("La versión web no accede a carpetas locales: use las descargas. Para "
                       "guardar en `data/`, ejecute la app en local "
                       "(`streamlit run apps/generator_app.py`).")
        else:
            folder = st.text_input("Carpeta", "data/raw/app")
            fmt = pick("Formato", [".json", ".alb"], ".json", key="save_fmt")
            if st.button("Guardar", icon=":material/save:", width="stretch"):
                path = ROOT / folder / f"{inst.instance_id}{fmt}"
                save_instance(inst, path)
                st.success(f"Guardada en {path}")
    with st.expander("Metadatos de la generación"):
        st.json(inst.meta, expanded=True)
    with st.expander("JSON completo"):
        st.code(instance_to_json(inst, indent=1), language="json")


def render_instance_tabs(inst, key: str, with_export: bool = True) -> None:
    """Las cuatro vistas de una instancia (y la exportación), reutilizables en los dos flujos."""
    ctx = instance_context(inst)
    names = [":material/account_tree: Grafo", ":material/table_rows: Tareas",
             ":material/timer: Tiempos", ":material/leaderboard: Heurísticas"]
    if with_export:
        names.append(":material/download: Exportar")
    tabs = st.tabs(names)
    with tabs[0]:
        block_graph(inst, ctx, key)
    with tabs[1]:
        block_tasks(inst, ctx, key)
    with tabs[2]:
        block_times(inst, ctx)
    with tabs[3]:
        block_rules(inst, ctx, key)
    if with_export:
        with tabs[4]:
            block_export(inst)


# ================================================================================ barra lateral
MODES = {"single": "Una instancia", "family": "Familia", "load": "Cargar archivo"}


def sidebar_single(cfg: dict):
    """Parámetros de una instancia suelta: celda del núcleo o de la capa ampliada."""
    layer = pick("Capa", ["core", "extended"], "core",
                 fmt=lambda v: "Núcleo" if v == "core" else "Ampliada", key="layer",
                 help=HELP["layer"])
    if layer == "core":
        n = pick("Tareas (n)", list(cfg["sizes"]), 50, key="n", help=HELP["n"])
        structure = pick("Estructura del grafo", list(STRUCTURES), "mixed", fmt=STRUCTURES.get,
                         key="structure", help=HELP["structure"])
        os_opts = CORE_OS[structure]
        os_t = pick("Order strength", os_opts, 0.6 if 0.6 in os_opts else os_opts[0],
                    fmt=lambda v: f"{v:.1f}", key=f"os_{structure}", help=HELP["os"])
        dist = pick("Tiempos de tarea", list(DISTS), "bm", fmt=DISTS.get, key="dist",
                    help=HELP["dist"])
        st.caption(f"{STRUCT_HELP[structure]} {DIST_HELP[dist]}")
        return CellSpec(int(n), os_t, structure, dist, "core", cycle_time=C), "core", "manual"

    ext_mode = pick("Parámetros", ["random", "manual"], "random",
                    fmt=lambda v: "Aleatorios" if v == "random" else "Manuales", key="ext_mode",
                    help=HELP["ext_mode"])
    ext = cfg["extended"]
    if ext_mode == "random":
        return None, "extended", "random"          # la celda la sortea la semilla
    n = int(pick("Tareas (n)", list(cfg["sizes"]), 50, key="n_ext", help=HELP["n"]))
    structure = pick("Estructura del grafo", list(STRUCTURES), "mixed", fmt=STRUCTURES.get,
                     key="structure_ext", help=HELP["structure"])
    lo, hi = ext["os_range"][structure]
    os_t = st.slider("Order strength objetivo", float(lo), float(hi),
                     float(round((lo + hi) / 2, 2)), 0.01, help=HELP["os"])
    chain_share = n_bn = deg = None
    if structure in ext["chain_share_range"]:
        a, b = ext["chain_share_range"][structure]
        chain_share = st.slider("Tareas en cadenas (mínimo)", float(a), float(b), float(a), 0.01,
                                format="%.2f", help=HELP["chain_share"])
    if structure == "bottleneck":
        bcfg = cfg["structures"]["bottleneck"]
        k_lo = max(1, int(np.ceil(bcfg["share_range"][0] * n - 1e-9)))
        k_hi = max(k_lo, int(np.floor(bcfg["share_range"][1] * n + 1e-9)))
        n_bn = int(st.number_input("Cuellos de botella", k_lo, k_hi, k_lo,
                                   help=HELP["bn_share"])) if k_hi > k_lo else k_lo
        d_rng = bottleneck_degree_range(n, cfg)
        deg = int(st.slider("Grado de cada cuello de botella", int(d_rng[0]), int(d_rng[1]),
                            int(d_rng[0]), help=HELP["bn_degree"]))
    dist = pick("Tiempos de tarea", list(DISTS), "bm", fmt=DISTS.get, key="dist_ext",
                help=HELP["dist"])
    return (CellSpec(n, round(os_t, 3), structure, dist, "extended", chain_share, n_bn, deg, C),
            "extended", "manual")


def sidebar_load() -> None:
    """Abrir una instancia que ya existe (.json, .alb o .IN2)."""
    up = st.file_uploader("Instancia .json, .alb o .IN2", type=["json", "alb", "in2"],
                          help=HELP["upload"])
    c_in2 = int(st.number_input("Tiempo de ciclo (solo .IN2)", min_value=1, value=1000,
                                help=HELP["cycle_in2"]))
    st.markdown('<div class="step">Paso 3</div><div class="step-title">Abrir</div>',
                unsafe_allow_html=True)
    if st.button("Cargar", type="primary", icon=":material/upload_file:", width="stretch",
                 disabled=up is None):
        text = up.getvalue().decode("utf-8", errors="replace")
        stem, suffix = Path(up.name).stem, Path(up.name).suffix.lower()
        try:
            if suffix == ".json":
                loaded = instance_from_json(text)
            elif suffix == ".alb":
                loaded = parse_alb(text, stem)
            else:
                loaded = parse_in2(text, f"{stem}-c{c_in2}", c_in2)
            set_instance(loaded, f"cargada de {up.name}")
        except Exception as exc:  # noqa: BLE001
            st.error(f"No se pudo leer el archivo: {exc}")


with st.sidebar:
    st.markdown("## Generador SALBP-1")
    st.caption("Método SALBPGen (Otto, Otto y Scholl, 2013).")

    st.markdown('<div class="step">Paso 1</div><div class="step-title">Qué quieres generar</div>',
                unsafe_allow_html=True)
    mode = pick("Modo", list(MODES), "single", fmt=MODES.get, key="mode", help=HELP["mode"])
    st.caption(MODE_CAPTION[mode])

    cell: CellSpec | None = None
    family: FamilySpec | None = None
    fam_warnings: list[str] = []

    if mode == "load":
        st.markdown('<div class="step">Paso 2</div><div class="step-title">Archivo</div>',
                    unsafe_allow_html=True)
        sidebar_load()
    else:
        label = "Factores de la familia" if mode == "family" else "Parámetros de la instancia"
        st.markdown(f'<div class="step">Paso 2</div><div class="step-title">{label}</div>',
                    unsafe_allow_html=True)
        if mode == "family":
            family, fam_warnings = family_controls(cfg)
            ext_mode = "manual"
        else:
            cell, _layer, _ext_mode = sidebar_single(cfg)

        step3 = "Semilla y tamaño del lote" if mode == "family" else "Semilla"
        st.markdown(f'<div class="step">Paso 3</div><div class="step-title">{step3}</div>',
                    unsafe_allow_html=True)
        if "seed" not in st.session_state:
            st.session_state["seed"] = 12345
        c1, c2 = st.columns([1.3, 1], vertical_alignment="bottom")
        seed = int(c1.number_input("Semilla", min_value=0, max_value=2**32 - 1, step=1, key="seed",
                                   help=HELP["seed"]))
        c2.button("Aleatoria", icon=":material/casino:", on_click=new_seed, width="stretch",
                  help="Semilla aleatoria entre 0 y 999 999.")
        n_batch = 20
        if mode == "family":
            n_batch = int(st.number_input("Instancias a generar", 1, 500, 20, 5, key="n_batch",
                                          help=HELP["batch_size"]))
            if family is not None:   # el YAML que se exporta lleva este mismo número
                family = _replace(family, instances=n_batch)
        elif cell is None:  # capa ampliada con celda aleatoria
            cell = sample_extended_cell(np.random.default_rng(seed), cfg)
            extra = []
            if cell.chain_share is not None:
                extra.append(f"cadenas ≥ {cell.chain_share:.0%}")
            if cell.n_bottlenecks:
                extra.append(f"{cell.n_bottlenecks} cuello(s) de botella de grado "
                             f"{cell.bottleneck_degree}")
            st.caption(f"Celda aleatoria: n = {cell.n}, {STRUCTURES[cell.structure]}, "
                       f"OS {cell.os_target}, {DISTS[cell.time_dist]}"
                       + (", " + ", ".join(extra) if extra else ""))
        st.session_state["cell"] = cell
        st.session_state["family"] = family
        if fam_warnings:
            st.warning("Extensión declarada: " + "; ".join(fam_warnings), icon=":material/warning:")

        st.markdown('<div class="step">Paso 4</div><div class="step-title">Generar</div>',
                    unsafe_allow_html=True)
        if mode == "family":
            go = st.button(f"Generar familia ({n_batch} instancias)", type="primary",
                           icon=":material/stacks:", width="stretch", disabled=family is None,
                           help=HELP["generate_family"])
            if go:
                try:
                    insts, prog = [], st.progress(0.0, text="Generando")
                    for j in range(n_batch):
                        insts.append(generate_family_instance(family, j, seed, cfg))
                        prog.progress((j + 1) / n_batch, text=f"Generando {j + 1} de {n_batch}")
                    prog.progress(1.0, text="Resolviendo las 12 reglas")
                    bdf, pdf = batch_frames(
                        insts, cocktail=lambda b, c: cached_cocktail(instance_to_json(b), c))
                    prog.empty()
                    clear_keys("inst", "origin", "batch_pick", "batch_table")
                    st.session_state.update({"batch": insts, "batch_rows": bdf, "batch_pairs": pdf,
                                             "batch_family": family})
                except (GenerationError, FamilyError, ValueError) as exc:
                    st.error(f"No se pudo generar la familia: {exc}")
        else:
            if st.button("Generar instancia", type="primary", icon=":material/play_arrow:",
                         width="stretch", disabled=cell is None, help=HELP["generate"]):
                try:
                    with st.spinner("Generando"):
                        set_instance(generate(cell, seed, cfg), "generada")
                except (GenerationError, ValueError) as exc:
                    st.error(f"No se pudo generar: {exc}")

    if st.session_state.get("inst") is not None or st.session_state.get("batch"):
        st.divider()
        st.button("Limpiar", icon=":material/delete_sweep:", on_click=clear_all, width="stretch",
                  help="Borra la instancia o el lote y todos los resultados calculados.")


# ================================================================================ área principal
def empty_state(mode: str) -> None:
    pasos = {
        "single": ("1 · PARÁMETROS", "Capa, tamaño, estructura, order strength y distribución de "
                   "tiempos, en el panel izquierdo.",
                   "2 · SEMILLA", "La misma semilla con los mismos parámetros da siempre la misma "
                   "instancia.",
                   "3 · ANÁLISIS", "Grafo, tareas, tiempos y las 12 reglas con el cóctel y el "
                   "rollout."),
        "family": ("1 · FACTORES", "Deja fijo lo que quieras controlar y en rango lo que quieras "
                   "estudiar, incluido el tiempo de ciclo.",
                   "2 · TAMAÑO", "Cuántas instancias generar. La misma semilla repite la familia "
                   "entera.",
                   "3 · RESULTADOS", "Las 12 reglas comparadas, la tendencia según el factor "
                   "variable y cada instancia por dentro."),
        "load": ("1 · ARCHIVO", "Una instancia .json del proyecto, .alb del conjunto público o "
                 ".IN2 de Scholl.",
                 "2 · CICLO", "Los .IN2 no traen tiempo de ciclo: se indica aparte.",
                 "3 · ANÁLISIS", "Las mismas vistas que una instancia generada."),
    }[mode]
    titulo = {"single": "Una instancia", "family": "Una familia de instancias",
              "load": "Una instancia desde archivo"}[mode]
    st.markdown(
        f'<div class="empty"><h3>Generador de instancias SALBP-1 · {escape(titulo)}</h3>'
        f'<p class="muted">{escape(MODE_CAPTION[mode])}</p><div class="howto">'
        + "".join(f'<div><b>{escape(pasos[i])}</b>{escape(pasos[i + 1])}</div>'
                  for i in range(0, 6, 2))
        + '</div></div>', unsafe_allow_html=True)
    st.write("")
    if mode == "single":
        if st.button("Cargar ejemplo (n = 20, MIXED, OS 0,6, BM)", icon=":material/bolt:"):
            set_instance(generate(CellSpec(20, 0.6, "mixed", "bm", cycle_time=C), 12345, cfg),
                         "generada")
            st.rerun()
    elif mode == "family":
        st.info("Pulsa **Generar familia** en el panel izquierdo. Hasta entonces no hay "
                "resultados que mostrar: una familia se ve en conjunto, no de una en una.")


def render_single(inst) -> None:
    """Flujo de una sola instancia: cabecera, indicadores y sus vistas."""
    ctx = instance_context(inst)
    instance_chips(inst, ctx, st.session_state.get("origin", ""))
    # Un mismo grafo evaluado con varios tiempos de ciclo (F2C §3.6, opción A).
    cycles = sorted({int(c) for c in (ctx["m"].get("cycle_times") or [])} | {int(inst.cycle_time)})
    if len(cycles) > 1:
        c_sel = pick("Tiempo de ciclo de evaluación", cycles, int(inst.cycle_time),
                     fmt=lambda v: f"c = {v}", key="c_eval", help=HELP["c_eval"])
        if int(c_sel) != inst.cycle_time:
            inst = inst.with_cycle_time(int(c_sel))
            ctx = instance_context(inst)
    tol_used = instance_compliance(inst, ctx)
    instance_kpis(inst, ctx, tol_used)
    render_instance_tabs(inst, key="one", with_export=True)


def render_family(batch, bdf, pdf, family) -> None:
    """Flujo de familia: primero el conjunto, después cada instancia por dentro."""
    stats = rule_stats(pdf)
    sbs = int(stats.loc[stats["K_medio"].idxmin(), "regla"])
    rej = sum((Counter(b.meta["rejections"]) for b in batch), Counter())
    head = [(f"familia {family.family}" if family is not None else "lote", "info"),
            (f"{len(bdf)} instancias", "muted"), (f"{len(pdf)} pares (instancia, c)", "muted"),
            (f"semilla {st.session_state.get('seed')}", "muted"),
            (f"rechazo {1 - len(bdf) / bdf['Intentos'].sum():.0%}", "muted")]
    if family is not None and family.out_of_article_range():
        head.append(("extensión declarada", "info"))
    head_html = "".join(f'<span class="chip chip-{k}">{escape(t)}</span>' for t, k in head)
    title = family.family if family is not None else "Lote"
    st.markdown(f'<div class="hero"><div class="hero-id">{escape(str(title))}</div>'
                f'<div class="chips">{head_html}</div></div>', unsafe_allow_html=True)
    if family is not None and family.out_of_article_range():
        st.warning("Extensión declarada: " + "; ".join(family.out_of_article_range()),
                   icon=":material/warning:")

    cols = st.columns(4)
    kpi(cols[0], "Mejor regla del lote (SBS)", RULES[sbs].code,
        f"{RULES[sbs].name} · K medio {stats['K_medio'].min():.2f}")
    kpi(cols[1], "K medio del cóctel", f"{pdf['K mínimo'].mean():.2f}",
        f"brecha con el SBS {stats['K_medio'].min() - pdf['K mínimo'].mean():.2f} estaciones")
    kpi(cols[2], "Empate total", f"{100 * pdf['Empate total'].mean():.0f} %",
        "pares en que las 12 reglas dan el mismo K")
    kpi(cols[3], "Óptimo demostrado", f"{100 * pdf['Óptimo demostrado'].mean():.0f} %",
        "pares con K = máx(LB1, LB2)")
    st.write("")

    t_rules, t_trend, t_inst, t_export = st.tabs([
        ":material/leaderboard: Las 12 reglas", ":material/insights: Tendencia",
        ":material/account_tree: Instancias", ":material/download: Exportar"])

    with t_rules:
        st.pyplot(fig_rules_overview(stats, float(pdf["K mínimo"].mean())), width="stretch")
        st.caption("Azul: el SBS, la regla con menor K promedio. El error es K − K mínimo del par, "
                   "la medida con la que se evalúa el selector; el tercer panel es la fracción de "
                   "pares en que la regla ya acierta por sí sola.")
        st.dataframe(stats.rename(columns={
            "codigo": "Regla", "nombre": "Criterio", "K_medio": "K medio", "K_sd": "Desviación",
            "error_medio": "Error medio", "error_max": "Peor caso", "acierto_pct": "Acierto %"})
            .drop(columns=["regla"]), hide_index=True, width="stretch", column_config={
                "Acierto %": st.column_config.ProgressColumn(min_value=0.0, max_value=100.0,
                                                             format="%.0f %%")})
        with st.expander("Variación estructural del lote (OS y LB1)"):
            st.pyplot(fig_batch(bdf, None, None), width="stretch")
            st.dataframe(bdf, hide_index=True, width="stretch", column_config={
                "OS": st.column_config.NumberColumn(format="%.3f"),
                "Cadenas": st.column_config.NumberColumn(format="%.2f")})

    with t_trend:
        varying = varying_factors(pdf)
        if not varying:
            st.info("En esta familia no varía ningún factor: todas las instancias salen de la "
                    "misma celda. Deja un factor en rango en el panel izquierdo para ver su efecto.")
        else:
            c1, c2 = st.columns([1.4, 2], vertical_alignment="bottom")
            factor = c1.selectbox("Factor", varying, format_func=lambda f: FACTOR_LABELS[f],
                                  key="trend_factor", help=HELP["trend_factor"])
            top = stats.sort_values("acierto_pct", ascending=False)["regla"].tolist()
            default = [RULES[r].code for r in ([sbs] + [r for r in top if r != sbs])[:4]]
            picked = c2.multiselect("Reglas a seguir", [RULES[r].code for r in RULE_IDS],
                                    default=default, key="trend_rules", help=HELP["trend_rules"])
            highlight = [r for r in RULE_IDS if RULES[r].code in picked] or [sbs]
            st.pyplot(fig_trend(pdf, factor, highlight), width="stretch")
            st.caption("Izquierda: la dificultad de las instancias a lo largo del factor. Centro y "
                       "derecha: cómo se comporta cada regla. Si dos líneas se cruzan, la regla que "
                       "conviene cambia con ese factor, que es justo lo que el selector tiene que "
                       "aprender.")

    with t_inst:
        st.caption("Una fila por par (instancia, tiempo de ciclo). Elige una y debajo aparece esa "
                   "instancia completa: su grafo, sus tareas, sus tiempos y sus 12 reglas.")
        show = pdf.drop(columns=[f"K_R{r}" for r in RULE_IDS])
        if SUPPORTS_ROW_SELECTION:
            ev = st.dataframe(show, hide_index=True, width="stretch",
                              height=min(360, 38 + 35 * len(show)), on_select="rerun",
                              selection_mode="single-row", key="batch_table",
                              column_config={"OS": st.column_config.NumberColumn(format="%.3f")})
            rows = list(ev.selection["rows"]) if getattr(ev, "selection", None) else []
            if rows and st.session_state.get("batch_pick") != rows[0]:
                st.session_state["batch_pick"] = rows[0]
        else:
            st.dataframe(show, hide_index=True, width="stretch",
                         height=min(360, 38 + 35 * len(show)),
                         column_config={"OS": st.column_config.NumberColumn(format="%.3f")})
        picked = st.selectbox(
            "Instancia abierta", list(range(len(pdf))), key="batch_pick",
            format_func=lambda i: f"{pdf['instance_id'].iloc[i]} · c = {pdf['c'].iloc[i]} · "
                                  f"n = {pdf['n'].iloc[i]} · K = {pdf['K mínimo'].iloc[i]}",
            help=HELP["open_instance"])
        row = pdf.iloc[int(picked)]
        chosen = next(b for b in batch if b.instance_id == row["instance_id"])
        chosen = chosen.with_cycle_time(int(row["c"]))
        st.divider()
        ctx = instance_context(chosen)
        instance_chips(chosen, ctx)
        tol_used = instance_compliance(chosen, ctx)
        instance_kpis(chosen, ctx, tol_used)
        render_instance_tabs(chosen, key="fam", with_export=False)

    with t_export:
        data, manifest = batch_zip(batch, bdf, pdf, int(st.session_state.get("seed", 0)),
                                   family=family, config_version=int(cfg["version"]))
        stem = (f"{family.family}-{len(batch)}" if family is not None
                else f"{batch[0].meta['cell_id']}-{len(batch)}")
        c1, c2 = st.columns([1, 2], vertical_alignment="bottom")
        c1.download_button("Descargar todo (.zip)", data, f"{stem}.zip", "application/zip",
                           type="primary", icon=":material/download:", width="stretch",
                           help=HELP["download_all"])
        c2.caption("Instancias, manifiesto, tabla de desempeño por par (instancia, c), resumen por "
                   "instancia y por regla, el YAML de la familia y un LEEME con qué es cada archivo.")
        if not IN_BROWSER:
            folder = st.text_input("Carpeta del proyecto", "data/raw/app_batches")
            if st.button("Guardar en el proyecto", icon=":material/save:"):
                dest = ROOT / folder / stem
                dest.mkdir(parents=True, exist_ok=True)
                with zipfile.ZipFile(io.BytesIO(data)) as z:
                    z.extractall(dest)
                st.success(f"Familia completa guardada en {dest}")
        with st.expander("Manifiesto"):
            st.json(manifest, expanded=False)
        if family is not None:
            with st.expander("Definición de la familia (YAML)"):
                st.code(yaml.safe_dump(family.to_dict(), allow_unicode=True, sort_keys=False),
                        language="yaml")


_mode = st.session_state.get("mode", "single")
_batch = st.session_state.get("batch")
_inst = st.session_state.get("inst")
if _mode == "family":
    if _batch:
        render_family(_batch, st.session_state["batch_rows"], st.session_state["batch_pairs"],
                      st.session_state.get("batch_family"))
    else:
        empty_state("family")
elif _inst is not None:
    render_single(_inst)
else:
    empty_state(_mode)
