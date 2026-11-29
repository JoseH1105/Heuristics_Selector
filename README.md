# Generador de instancias SALBP-1

Genera instancias del problema de equilibrado de líneas de ensamble SALBP-1, las dibuja y las resuelve
con 12 reglas de prioridad. Sigue el método de SALBPGen (Otto, Otto y Scholl, 2013), el generador de
referencia para este problema.

**Probar en el navegador, sin instalar nada:** https://joseh1105.github.io/Heuristics_Selector/

La primera carga tarda entre 20 y 40 segundos porque el navegador descarga Python. Después todo corre en
tu equipo y no se envía ningún dato a un servidor.

## El problema

Una línea de ensamble tiene n tareas. Cada tarea tiene un tiempo t_i y algunas deben hacerse antes que
otras (precedencias). Las tareas se reparten entre estaciones de trabajo, y la suma de tiempos de cada
estación no puede pasar del tiempo de ciclo c. En SALBP-1 el ciclo está fijo y el objetivo es usar el
menor número de estaciones K.

Una instancia queda descrita por cuatro datos: n, c, los tiempos y la lista de precedencias directas.
La cota inferior más simple es LB1 = ⌈Σ t_i / c⌉.

## Cómo genera una instancia

El generador construye primero el grafo de precedencias y después sortea los tiempos.

### 1. El grafo, por etapas

Las tareas se reparten en etapas (columnas) y las precedencias siempre van de una etapa anterior a una
posterior, así que el grafo nunca tiene ciclos. El proceso tiene cuatro pasos:

1. **Estructuras.** Si la instancia las pide, se colocan primero las cadenas (secuencias de tareas con
   una sola predecesora y una sola sucesora) y los cuellos de botella (tareas que reciben varias ramas
   y abren otras tantas).
2. **Reparto.** El resto de tareas se reparte entre las etapas al azar, con el mismo tamaño esperado
   en cada una.
3. **Anclaje.** Cada tarea se une a una tarea al azar de la etapa anterior. Así ninguna queda suelta.
4. **Arcos hasta el order strength pedido.** Se añaden precedencias al azar, sin duplicar relaciones que
   ya existen por transitividad, hasta que el order strength llega al valor pedido sin pasarse del
   margen permitido.

El **order strength (OS)** mide cuántos pares de tareas tienen un orden obligado:
OS = 2·|E*| / (n·(n − 1)), donde E* son todas las precedencias directas e indirectas. Con OS cerca de 0
casi cualquier orden es válido; con OS cerca de 1 las tareas forman casi una sola fila.

Al final se quitan los arcos redundantes y las tareas se numeran por etapas, de modo que toda
precedencia (i, j) cumple i < j. Si la instancia no cumple lo pedido, se descarta y se reintenta con la
semilla siguiente.

### 2. Los tiempos

Los tiempos son enteros entre 0,02·c y c (con c = 1000, entre 20 y 1000). Hay tres distribuciones:

| Código | Distribución | Cómo se sortea |
|---|---|---|
| PB | Pico inferior | Normal de media 0,1c y desviación 0,15c: casi todas las tareas son cortas |
| BM | Bimodal | 85 % de una normal (0,1c; 0,15c) y 15 % de una normal (0,5c; 0,05c) |
| PM | Pico central | Normal de media 0,5c y desviación 0,05c; suele dar instancias difíciles |

Los valores fuera del intervalo se vuelven a sortear.

### 3. Qué instancias puede pedir

Cada combinación de parámetros es una **celda**. Hay dos capas:

**Núcleo.** Las 63 celdas del conjunto de referencia de SALBPGen:

| Factor | Valores |
|---|---|
| Tareas n | 20, 50, 100 |
| Estructura y OS | MIXED con OS 0,2, 0,6 o 0,9; CH con OS 0,2 o 0,6; BN con OS 0,2 o 0,6 |
| Tiempos | PB, BM, PM |
| Ciclo c | 1000 |

- MIXED: sin requisito de estructura.
- CH: al menos el 40 % de las tareas en cadenas.
- BN: al menos un cuello de botella de grado 8 o más (4 o más si n = 20).

**Ampliada.** Los mismos factores con valores intermedios: OS continuo entre 0,2 y 0,9 (0,6 para CH y
BN), entre 40 % y 60 % de tareas en cadenas, y entre el 1 % y el 6 % de las tareas como cuellos de
botella, de grado 8 a 14 (4 a 8 si n = 20). Sirve para tener más variedad sin salir de los rangos del conjunto de
referencia.

La tolerancia del OS depende del tamaño: ±0,1 para n = 20, ±0,05 entre 21 y 49 tareas y ±0,005 desde
50 tareas.

### 4. Reproducibilidad

La misma celda con la misma semilla produce siempre la misma instancia, en cualquier equipo. Cada
instancia guarda en `meta` la semilla usada, los parámetros pedidos, el OS medido, la fracción de
tareas en cadena, los cuellos de botella y el número de intentos. Los parámetros por defecto están en
[`configs/generator.yaml`](configs/generator.yaml), cada uno con su fuente en el artículo.

## Cómo resuelve una instancia

Todas las reglas usan el mismo algoritmo voraz: abre una estación, asigna la tarea disponible de mejor
prioridad que quepa, y cuando no cabe ninguna, cierra la estación y abre otra. Solo cambia la regla de
prioridad.

| Regla | Prioriza la tarea con | Regla | Prioriza la tarea con |
|---|---|---|---|
| R1 | mayor peso posicional (t_i más todas sus sucesoras) | R7 | menor holgura |
| R2 | mayor tiempo | R8 | menor número de tarea |
| R3 | más sucesoras inmediatas | R9 | menor cota superior entre sucesoras |
| R4 | más sucesoras en total | R10 | mayor tiempo entre cota superior |
| R5 | menor cota inferior de estación | R11 | más sucesoras entre holgura |
| R6 | menor cota superior de estación | R12 | mayor peso posicional medio |

Además de las reglas, calcula dos referencias:

- **Cóctel**: ejecuta las 12 reglas y se queda con el menor K.
- **Rollout**: en cada asignación prueba las 12 reglas hasta el final y aplica la que da menos
  estaciones. Nunca da más estaciones que el cóctel.

Cuando dos tareas empatan en prioridad, gana la de menor número.

## La app

Abre la [versión web](https://joseh1105.github.io/Heuristics_Selector/) o ejecútala en local (ver
*Instalación*).

### Generar

El panel izquierdo tiene tres pasos:

1. **Origen.** *Generar* una instancia nueva o *Cargar archivo* (`.json`, `.alb` o `.IN2`).
2. **Celda.** Capa (núcleo o ampliada), tamaño, estructura, order strength y distribución de tiempos.
   En la capa ampliada puedes sortear la celda o fijar cada parámetro con deslizadores.
3. **Semilla.** Escribe una o pulsa *Al azar*. Luego pulsa *Generar instancia*.

Si quieres ver la app sin elegir nada, usa *Probar con un ejemplo*.

### Leer el resultado

Arriba aparece el identificador de la instancia y unas etiquetas verdes o rojas que dicen si cumple su
celda: OS dentro de la tolerancia, estructura pedida, tiempos en rango y grafo válido. Debajo, ocho
tarjetas resumen la instancia: tareas, order strength (con una barra que marca la tolerancia), estaciones
del cóctel frente a LB1, etapas, tareas en cadena, cuellos de botella, grado medio y tiempo medio.

### Pestañas

| Pestaña | Para qué sirve |
|---|---|
| Grafo | Ver el grafo por etapas. Colorea los nodos por estructura, por tiempo o por la estación que les asigna una regla. Con *Resaltar una tarea* se marcan sus predecesoras en azul y sus sucesoras en ámbar |
| Tareas | Tabla con tiempo, etapa, predecesoras, sucesoras y los atributos que usan las reglas (NS, NSI, PP, CI, CS, holgura). Se puede filtrar y descargar en CSV |
| Tiempos | Histograma de t_i/c y los datos básicos: suma, mínimo, máximo, tareas mayores que c/2 y LB1 |
| Heurísticas | K de cada regla frente a LB1, botón para ejecutar el rollout y la asignación por estación de la regla que elijas, con la carga de cada estación |
| Lote | Genera varias instancias de la misma celda para ver cuánto varían el OS y LB1, y cuántos intentos se rechazan |
| Exportar | Descarga la instancia en JSON o `.alb`. En local también puede guardarla en una carpeta del proyecto |

## Instalación local

Requiere Python 3.11 o posterior.

```powershell
git clone https://github.com/JoseH1105/Heuristics_Selector.git
cd Heuristics_Selector
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
pip install -e . --no-deps
```

En Windows también puedes usar `powershell -ExecutionPolicy Bypass -File setup_env.ps1`, que hace lo
mismo y ejecuta las pruebas.

Abrir la app (desde la carpeta del repositorio, para que cargue el tema de colores):

```powershell
streamlit run apps/generator_app.py
```

## Uso desde la línea de comandos

Generar muchas instancias de una vez:

```powershell
python -m salbp_selector.gen --core-per-cell 50 --extended 3150 --out data/raw/instances/
```

| Opción | Qué hace |
|---|---|
| `--core-per-cell` | Instancias por cada una de las 63 celdas del núcleo |
| `--extended` | Instancias de la capa ampliada |
| `--sizes 20 50` | Limita los tamaños |
| `--master-seed` | Semilla maestra; la misma semilla repite el lote completo |
| `--format json` | Un archivo `.json` por instancia (por defecto, un `.jsonl.gz` por tamaño y capa) |

Además de las instancias, escribe `generation_log.json` con la configuración usada, la tasa de rechazo de
cada celda y la huella SHA-256 de cada archivo.

Para comprobar el generador (cumplimiento de celdas, tasa de rechazo, cobertura de la capa ampliada y
reproducibilidad) y obtener un informe en `reports/F2B_validacion_generador.md`:

```powershell
python -m salbp_selector.gen.validate --per-cell 100 --extended 2000
```

## Uso desde Python

```python
from salbp_selector.gen import CellSpec, generate
from salbp_selector.core import run_rule, run_cocktail, run_rollout, save_instance

cell = CellSpec(n=50, os_target=0.6, structure="mixed", time_dist="bm")
inst = generate(cell, seed=1)

run_rule(inst, 1).K             # estaciones con R1
run_cocktail(inst)["K_min"]     # mejor de las 12 reglas
run_rollout(inst).K             # rollout
save_instance(inst, "mi_instancia.json")
```

## Formato de archivo

Las instancias se guardan en JSON:

```json
{
  "instance_id": "gen-v1-core-n50-os06-mix-bm-000000",
  "n": 50,
  "cycle_time": 1000,
  "times": [312, 87, 455],
  "precedences": [[1, 2], [1, 3]],
  "meta": {"layer": "core", "seed": 918273, "os_target": 0.6, "os": 0.601}
}
```

`times[i-1]` es el tiempo de la tarea i y cada par `[i, j]` indica que i va antes que j. La app y la
línea de comandos también leen y escriben el formato `.alb` de assembly-line-balancing.de.

## Referencias

- A. Otto, C. Otto y A. Scholl, "Systematic data generation and test design for solution algorithms on
  the example of SALBPGen for assembly line balancing", *European Journal of Operational Research*,
  vol. 228, n.º 1, pp. 33-45, 2013.
- A. Corominas, A. García-Villoria y R. Pastor, "Cóctel de heurísticas para resolver problemas
  difíciles", *Dyna*, vol. 87, n.º 3, 2012.
