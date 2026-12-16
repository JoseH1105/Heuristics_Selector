"""Prueba de humo de la app del generador con streamlit.testing (sin navegador)."""

from pathlib import Path

import pytest

AppTest = pytest.importorskip("streamlit.testing.v1").AppTest
APP = str(Path(__file__).resolve().parents[1] / "apps" / "generator_app.py")


def _run(at):
    at.run(timeout=60)
    assert not at.exception, [e.value for e in at.exception]
    return at


def test_empty_state_and_example():
    at = _run(AppTest.from_file(APP))
    next(b for b in at.button if b.label.startswith("Cargar ejemplo")).click()
    _run(at)
    assert at.session_state["inst"].instance_id.startswith("gen-v1-core-n20")


@pytest.mark.parametrize("structure, n", [("chain", 100), ("bottleneck", 50), ("mixed", 20)])
def test_generate_and_all_views(structure, n):
    at = _run(AppTest.from_file(APP))
    at.segmented_control(key="n").set_value(n)
    at.segmented_control(key="structure").set_value(structure)
    _run(at)
    next(b for b in at.button if b.label == "Generar instancia").click()
    _run(at)
    # colorear por estación y resaltar una tarea
    at.segmented_control(key="color_mode").set_value("Estación")
    _run(at)
    at.selectbox(key="focus_task").set_value(3)
    _run(at)
    # rollout
    next(b for b in at.button if b.label == "Ejecutar rollout").click()
    _run(at)
    sol, recs = at.session_state["rollout"]
    assert sol.K >= 1
    # botones de limpiar
    next(b for b in at.button if b.label == "Borrar resultado").click()
    _run(at)
    assert "rollout" not in at.session_state
    next(b for b in at.button if b.label == "Limpiar instancia").click()
    _run(at)
    assert "inst" not in at.session_state


def test_extended_layer():
    at = _run(AppTest.from_file(APP))
    at.segmented_control(key="layer").set_value("extended")
    _run(at)
    next(b for b in at.button if b.label == "Generar instancia").click()
    _run(at)
    assert at.session_state["inst"].meta["layer"] == "extended"


def test_family_mode_generates_and_warns_out_of_range():
    """Modo familia (F2C §3.7): factores en rango, lote y aviso de extensión."""
    at = _run(AppTest.from_file(APP))
    at.segmented_control(key="unit").set_value("family")
    _run(at)
    at.segmented_control(key="k_n").set_value("range")       # n en rango
    _run(at)
    next(b for b in at.button if b.label == "Generar instancia").click()
    _run(at)
    inst = at.session_state["inst"]
    assert inst.meta["layer"] == "family" and inst.meta["family"]
    assert inst.meta["factor_values"]["n"] == inst.n
    # varios tiempos de ciclo: la cabecera ofrece elegir con cuál se evalúa
    at.multiselect(key="fam_cvals").set_value([1000, 1200]).run(timeout=60)
    assert not at.exception, [e.value for e in at.exception]
    # aviso cuando el OS sale del rango del artículo
    at.segmented_control(key="k_os").set_value("range")
    _run(at)
    at.slider(key="r_os").set_value((0.05, 0.95))
    _run(at)
    assert any("xtensión" in w.value for w in at.warning)


def test_batch_tab_reports_the_sbs_of_the_lot():
    at = _run(AppTest.from_file(APP))
    at.segmented_control(key="unit").set_value("family")
    _run(at)
    next(b for b in at.button if b.label == "Generar instancia").click()
    _run(at)
    at.number_input[0].set_value(3)          # instancias del lote
    _run(at)
    next(b for b in at.button if b.label == "Generar lote").click()
    at.run(timeout=120)
    assert not at.exception, [e.value for e in at.exception]
    batch = at.session_state["batch"]
    assert len(batch) == 3
    assert at.session_state["batch_family"] is not None
    labels = [b.label for b in at.download_button]
    assert any("Manifiesto" in x for x in labels) and any("Familia" in x for x in labels)
