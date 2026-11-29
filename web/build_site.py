"""Arma el sitio estático de GitHub Pages en ``_site/``.

La app de Streamlit corre en el navegador con stlite (Streamlit sobre Pyodide/WebAssembly):
no hace falta servidor. El sitio copia la app, el paquete ``salbp_selector`` y la configuración del
generador con la misma estructura del repositorio, y escribe un ``index.html`` que los monta.

Uso::

    python web/build_site.py            # escribe _site/
    python -m http.server -d _site 8000 # prueba local en http://localhost:8000
"""

from __future__ import annotations

import json
from pathlib import Path
import shutil

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "_site"
STLITE_VERSION = "1.13.0"
REQUIREMENTS = ["numpy", "pandas", "matplotlib", "pyyaml"]
THEME = {
    "theme.base": "light",
    "theme.primaryColor": "#4F46E5",
    "theme.backgroundColor": "#F8FAFC",
    "theme.secondaryBackgroundColor": "#EEF2F7",
    "theme.textColor": "#0F172A",
    "client.toolbarMode": "viewer",
}

HTML = """<!doctype html>
<html lang="es">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1, shrink-to-fit=no" />
  <title>Generador SALBP-1</title>
  <meta name="description" content="Generador de instancias SALBP-1 (SALBPGen) con las 12 reglas de prioridad, el cóctel y el rollout." />
  <link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/@stlite/browser@__V__/build/stlite.css" />
  <style>
    body {{ margin: 0; background: #F8FAFC; font-family: system-ui, -apple-system, "Segoe UI", sans-serif; }}
    #boot {{ position: fixed; inset: 0; display: flex; align-items: center; justify-content: center;
             flex-direction: column; gap: 14px; color: #334155; }}
    #boot .bar {{ width: 240px; height: 6px; background: #E0E7FF; border-radius: 999px; overflow: hidden; }}
    #boot .bar div {{ width: 40%; height: 100%; background: #4F46E5; border-radius: 999px;
                      animation: slide 1.2s ease-in-out infinite; }}
    @keyframes slide {{ 0% {{ transform: translateX(-100%); }} 100% {{ transform: translateX(250%); }} }}
    #boot small {{ color: #64748B; }}
  </style>
</head>
<body>
  <div id="boot">
    <strong>Generador SALBP-1</strong>
    <div class="bar"><div></div></div>
    <small>Cargando Python en el navegador. La primera visita tarda unos 20 a 40 segundos.</small>
  </div>
  <div id="root"></div>
  <script type="module">
    import {{ mount }} from "https://cdn.jsdelivr.net/npm/@stlite/browser@__V__/build/stlite.js";
    const files = __FILES__;
    const controller = mount(
      {{
        requirements: __REQS__,
        entrypoint: "apps/generator_app.py",
        files: Object.fromEntries(files.map((f) => [f, {{ url: "./" + f }}])),
        streamlitConfig: __THEME__,
      }},
      document.getElementById("root"),
    );
    // Quita el aviso de carga cuando Streamlit pinta su primera vista.
    const obs = new MutationObserver(() => {{
      if (document.querySelector("#root [data-testid='stApp']")) {{
        document.getElementById("boot")?.remove();
        obs.disconnect();
      }}
    }});
    obs.observe(document.getElementById("root"), {{ childList: true, subtree: true }});
  </script>
</body>
</html>
"""


def collect_files() -> list[str]:
    files = ["apps/generator_app.py", "configs/generator.yaml"]
    files += sorted(p.relative_to(ROOT).as_posix() for p in (ROOT / "src" / "salbp_selector").rglob("*.py"))
    return files


def build() -> Path:
    if OUT.exists():
        shutil.rmtree(OUT)
    files = collect_files()
    for rel in files:
        dst = OUT / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / rel, dst)
    html = (HTML.replace("{{", "\x00").replace("}}", "\x01")
            .replace("__V__", STLITE_VERSION)
            .replace("__FILES__", json.dumps(files))
            .replace("__REQS__", json.dumps(REQUIREMENTS))
            .replace("__THEME__", json.dumps(THEME))
            .replace("\x00", "{").replace("\x01", "}"))
    (OUT / "index.html").write_text(html, encoding="utf-8")
    (OUT / ".nojekyll").write_text("", encoding="utf-8")  # sirve tal cual las carpetas con "_"
    print(f"Sitio listo en {OUT} ({len(files)} archivos de la app)")
    return OUT


if __name__ == "__main__":
    build()
