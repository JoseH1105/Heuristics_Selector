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


def _generate_batch(size: int = 4, n_range: bool = True):
    """Deja un lote de una familia listo en la sesión."""
    at = _run(AppTest.from_file(APP))
    at.segmented_control(key="unit").set_value("family")
    _run(at)
    if n_range:
        at.segmented_control(key="k_n").set_value("range")
        _run(at)
    next(b for b in at.button if b.label == "Generar instancia").click()
    _run(at)
    next(w for w in at.number_input if w.label == "Instancias").set_value(size)
    _run(at)
    next(b for b in at.button if b.label == "Generar lote").click()
    at.run(timeout=180)
    assert not at.exception, [e.value for e in at.exception]
    return at


def test_batch_tab_summarizes_and_offers_one_download():
    at = _generate_batch(3)
    assert len(at.session_state["batch"]) == 3
    assert at.session_state["batch_family"] is not None
    pdf = at.session_state["batch_pairs"]
    assert len(pdf) == len(at.session_state["batch_rows"]) == 3
    assert {"K mínimo", "Empate total", "Óptimo demostrado", "K_R1", "K_R12"} <= set(pdf.columns)
    # una sola descarga del lote, con todo dentro
    labels = [b.label for b in at.download_button]
    assert "Descargar todo (.zip)" in labels
    assert not any(x in " ".join(labels) for x in ("Manifiesto", "Desempeño", "Familia (.yaml)"))


def test_zip_carries_every_file_needed():
    """El paquete del lote se arma en el paquete, no en el script: se prueba directo."""
    import io
    import zipfile

    from salbp_selector.app import batch_frames, batch_zip
    from salbp_selector.gen import FamilySpec, generate_family

    fam = FamilySpec.from_dict({
        "family": "Z", "n": {"range": [20, 25]}, "os": {"fixed": 0.6},
        "structure": {"fixed": "mixed"}, "time_dist": {"fixed": "bm"}, "instances": 3,
        "cycle_time": {"mode": "reference", "reference": 1000, "values": [1000, 1200]}})
    insts = list(generate_family(fam, master_seed=5))
    idf, pdf = batch_frames(insts)
    assert len(idf) == 3 and len(pdf) == 6          # dos tiempos de ciclo por instancia
    data, manifest = batch_zip(insts, idf, pdf, master_seed=5, family=fam)
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        names = set(z.namelist())
        assert z.read("family.yaml").decode().startswith("family: Z")
    assert names == {"instances.jsonl.gz", "manifest.json", "performance_summary.csv",
                     "instances_summary.csv", "rules_summary.csv", "family.yaml", "LEEME.txt"}
    assert manifest["pairs_instance_cycle"] == 6 and manifest["instances"] == 3
    assert manifest["sbs_rule"].startswith("R") and len(manifest["rules"]) == 12
    assert set(manifest["varying_factors"]) >= {"n", "c"}


def test_results_tab_charts_and_instance_selection():
    at = _generate_batch(4)
    # el factor variable se detecta y se puede seguir a las reglas a lo largo de él
    assert at.selectbox(key="trend_factor").value == "n"
    assert len(at.multiselect(key="trend_rules").value) == 4
    # abrir una instancia del lote la carga en el visualizador y conserva el lote
    before = at.session_state["inst"].instance_id
    if "batch_pick" in [w.key for w in at.selectbox]:
        at.selectbox(key="batch_pick").set_value(2)
        _run(at)
    next(b for b in at.button if b.label == "Abrir en el visualizador").click()
    at.run(timeout=120)
    assert not at.exception, [e.value for e in at.exception]
    assert at.session_state["origin"] == "del lote"
    assert len(at.session_state["batch"]) == 4          # el lote se conserva
    assert at.session_state["inst"].instance_id.startswith("gen-v1-")
    if "batch_pick" in [w.key for w in at.selectbox]:
        assert at.session_state["inst"].instance_id != before


def test_results_tab_without_batch_explains_where_to_generate():
    at = _run(AppTest.from_file(APP))
    next(b for b in at.button if b.label.startswith("Cargar ejemplo")).click()
    _run(at)
    assert any("Lote" in i.value for i in at.info)
