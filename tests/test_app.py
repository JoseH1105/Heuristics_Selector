"""Prueba de humo de la app del generador con streamlit.testing (sin navegador).

La app tiene dos flujos: una instancia suelta y una familia de instancias. Cada uno se comprueba
de punta a punta.
"""

from pathlib import Path

import pytest

AppTest = pytest.importorskip("streamlit.testing.v1").AppTest
APP = str(Path(__file__).resolve().parents[1] / "apps" / "generator_app.py")


def _run(at, timeout: int = 90):
    at.run(timeout=timeout)
    assert not at.exception, [e.value for e in at.exception]
    return at


def _app():
    return _run(AppTest.from_file(APP))


def _mode(at, value: str):
    at.segmented_control(key="mode").set_value(value)
    return _run(at)


# ===================================================================== una instancia
def test_empty_state_offers_the_three_modes():
    at = _app()
    assert at.segmented_control(key="mode").options == ["Una instancia", "Familia", "Cargar archivo"]
    assert "inst" not in at.session_state and "batch" not in at.session_state


def test_example_loads_and_shows_the_instance_tabs():
    at = _app()
    next(b for b in at.button if b.label.startswith("Cargar ejemplo")).click()
    _run(at)
    assert at.session_state["inst"].instance_id.startswith("gen-v1-core-n20")
    labels = [t.label for t in at.tabs]
    assert [x.split(" ", 1)[1] for x in labels] == ["Grafo", "Tareas", "Tiempos", "Heurísticas",
                                                     "Exportar"]


@pytest.mark.parametrize("structure, n", [("chain", 100), ("bottleneck", 50), ("mixed", 20)])
def test_single_instance_generates_and_every_view_works(structure, n):
    at = _app()
    at.segmented_control(key="n").set_value(n)
    at.segmented_control(key="structure").set_value(structure)
    _run(at)
    next(b for b in at.button if b.label == "Generar instancia").click()
    _run(at)
    assert at.session_state["inst"].meta["structure"] == structure
    at.segmented_control(key="color_mode_one").set_value("Estación")
    _run(at)
    at.selectbox(key="focus_task_one").set_value(3)
    _run(at)
    next(b for b in at.button if b.label == "Ejecutar rollout").click()
    _run(at)
    sol, recs = at.session_state[f"rollout::{at.session_state['inst'].instance_id}"]
    assert sol.K >= 1
    next(b for b in at.button if b.label == "Borrar resultado").click()
    _run(at)
    next(b for b in at.button if b.label == "Limpiar").click()
    _run(at)
    assert "inst" not in at.session_state


def test_extended_layer():
    at = _app()
    at.segmented_control(key="layer").set_value("extended")
    _run(at)
    next(b for b in at.button if b.label == "Generar instancia").click()
    _run(at)
    assert at.session_state["inst"].meta["layer"] == "extended"


# ============================================================================ familia
def _family(at, size: int = 4, n_range: bool = True):
    at = _mode(at, "family")
    if n_range:
        at.segmented_control(key="k_n").set_value("range")
        _run(at)
    at.number_input(key="n_batch").set_value(size)
    _run(at)
    next(b for b in at.button if b.label.startswith("Generar familia")).click()
    return _run(at, 240)


def test_family_without_a_batch_says_what_to_do():
    at = _mode(_app(), "family")
    assert "batch" not in at.session_state
    assert any("Generar familia" in i.value for i in at.info)


def test_family_generates_the_whole_batch_in_one_step():
    at = _family(_app(), 5)
    assert len(at.session_state["batch"]) == 5
    pdf = at.session_state["batch_pairs"]
    assert len(pdf) == 5 and {"K mínimo", "K_R1", "K_R12"} <= set(pdf.columns)
    # el tamaño del lote es el único número: también va al YAML que se exporta
    assert at.session_state["batch_family"].instances == 5
    # el botón lleva el número en la etiqueta
    assert any("5 instancias" in b.label for b in at.button)
    labels = [t.label.split(" ", 1)[1] for t in at.tabs]
    # tres pestañas de conjunto, dentro de "Instancias" las cuatro vistas de una instancia,
    # y la exportación al final
    assert labels[:3] == ["Las 12 reglas", "Tendencia", "Instancias"]
    assert labels[3:7] == ["Grafo", "Tareas", "Tiempos", "Heurísticas"]
    assert "Exportar" in labels


def test_family_tabs_show_trend_and_the_instance_detail():
    at = _family(_app(), 6)
    # tendencia sobre el factor que se dejó variable
    assert at.selectbox(key="trend_factor").value == "n"
    assert len(at.multiselect(key="trend_rules").value) == 4
    # la instancia elegida se despliega entera dentro de la pestaña Instancias
    assert at.selectbox(key="batch_pick").value == 0
    assert at.segmented_control(key="color_mode_fam") is not None
    assert at.selectbox(key="rule_loads_fam") is not None
    at.selectbox(key="batch_pick").set_value(3)
    _run(at, 150)
    pdf = at.session_state["batch_pairs"]
    assert at.session_state["batch_pick"] == 3
    # el lote sigue intacto al cambiar de instancia
    assert len(at.session_state["batch"]) == 6
    # y no se toca el flujo de una instancia suelta
    assert "inst" not in at.session_state


def test_family_has_one_download_with_everything():
    at = _family(_app(), 3)
    labels = [b.label for b in at.download_button]
    assert "Descargar todo (.zip)" in labels
    assert not any(x in " ".join(labels) for x in ("Manifiesto", "Desempeño", "Familia (.yaml)"))


def test_family_warns_when_a_factor_leaves_the_article_range():
    at = _mode(_app(), "family")
    at.segmented_control(key="k_os").set_value("range")
    _run(at)
    at.slider(key="r_os").set_value((0.05, 0.95))
    _run(at)
    assert any("xtensión" in w.value for w in at.warning)


def test_several_cycle_times_give_one_row_per_pair():
    at = _mode(_app(), "family")
    at.multiselect(key="fam_cvals").set_value([1000, 1200])
    _run(at)
    at.number_input(key="n_batch").set_value(3)
    _run(at)
    next(b for b in at.button if b.label.startswith("Generar familia")).click()
    _run(at, 240)
    pdf = at.session_state["batch_pairs"]
    assert len(pdf) == 6 and set(pdf["c"]) == {1000, 1200}


# ======================================================================= paquete del lote
def test_zip_carries_every_file_needed():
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
    assert len(idf) == 3 and len(pdf) == 6
    data, manifest = batch_zip(insts, idf, pdf, master_seed=5, family=fam)
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        names = set(z.namelist())
        assert z.read("family.yaml").decode().startswith("family: Z")
    assert names == {"instances.jsonl.gz", "manifest.json", "performance_summary.csv",
                     "instances_summary.csv", "rules_summary.csv", "family.yaml", "LEEME.txt"}
    assert manifest["pairs_instance_cycle"] == 6 and manifest["instances"] == 3
    assert set(manifest["varying_factors"]) >= {"n", "c"}
