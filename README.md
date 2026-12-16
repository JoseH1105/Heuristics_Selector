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
| PB | Pico inferior | Normal de media 0,114c y desviación 0,097c: casi todas las tareas son cortas |
| BM | Bimodal | 85 % de una normal (0,1c; 0,15c) y 15 % de una normal (0,5c; 0,05c) |
| PM | Pico central | Normal de media 0,499c y desviación 0,119c; suele dar instancias difíciles |

Los valores fuera del intervalo se vuelven a sortear.

El artículo solo da los parámetros de BM de forma explícita. Los de PB y PM se estimaron por máxima
verosimilitud sobre los tiempos de las 1575 instancias públicas (`scripts/fit_times.py`); antes eran
supuestos (PB con desviación 0,15c y PM con 0,05c) y producían tiempos un 6 % más largos y un 9 % menos
dispersos que los del conjunto de referencia.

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

**Familias de experimentos.** Desde diciembre de 2026 la unidad normal de generación es la *familia*:
cada factor queda fijo o varía dentro de un rango, y la celda pasa a ser el caso particular en que todos
están fijos. Una familia se define en un YAML dentro de
[`configs/experiments/`](configs/experiments/):

```yaml
family: E1
instances: 1000
n: {range: [20, 50]}          # entero uniforme en el rango
os: {fixed: 0.6}
structure: {fixed: mixed}     # o {choice: [mixed, chain, bottleneck], weights: [3, 2, 2]}
time_dist: {fixed: bm}
cycle_time:
  mode: reference             # un grafo, varios tiempos de ciclo
  reference: 1000
  values: [1000, 1200, 1500]
```

Cada factor admite `{fixed: v}`, `{range: [min, max]}` o `{choice: [...], weights: [...]}`. Los factores
que la familia no fija toman los valores de `configs/generator.yaml`. Los valores fuera de los rangos
del artículo (OS fuera de 0,2-0,9, o 0,2-0,6 en CH y BN, o parámetros de los tiempos modificados) exigen
declarar `extension: true`; si no, la familia se rechaza al cargarla.

**Tiempo de ciclo.** Con `mode: reference` (opción A) los tiempos se sortean una sola vez con el c de
referencia y la instancia se evalúa con todos los `values`: el grafo y los tiempos no cambian, pero sí
t/c, LB1, LB2 y, con ellos, K. La unidad de evaluación pasa a ser el par (instancia, c). Con
`mode: generation` (opción B) el ciclo se sortea por instancia y los tiempos se generan en unidades
absolutas con ese c.

**Número de tareas continuo.** `stages.mode: table5_interp` (por defecto) interpola la Tabla 5 del
artículo (6, 11 y 17 etapas para n = 20, 50 y 100) a cualquier n, que es lo que más se acerca al
conjunto público; `auto` usa S = 1 + f·OS·(n − 1) y `table5` la tabla sin interpolar. El rango de grado
de los cuellos de botella se interpola entre las anclas del artículo: 4-8 en n = 20 y 8-14 desde n = 50.

**Calibrado contra el conjunto público.** Los parámetros de PB y PM, la regla de parada del order
strength y el número de etapas se fijaron comparando con las 1575 instancias de Otto et al. (2013):
ver [`reports/F2C_hallazgos_validacion.txt`](reports/F2C_hallazgos_validacion.txt). Los únicos
parámetros que el artículo da de forma explícita son los de BM, y el ajuste sobre los datos reales los
confirma.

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

La app tiene dos flujos, y el panel izquierdo lo pregunta en el primer paso:

| Modo | Para qué |
|---|---|
| **Una instancia** | Generas una sola, con todos los factores fijos, y la miras por dentro |
| **Familia** | Defines qué factores quedan fijos y cuáles varían, generas varias de golpe y ves el conjunto |
| **Cargar archivo** | Abres una instancia que ya existe (`.json`, `.alb` o `.IN2`) y la analizas igual |

El panel izquierdo es siempre la misma secuencia: **1** qué generar · **2** parámetros · **3** semilla
(y, en familia, cuántas instancias) · **4** generar. Cada control tiene un «?» que explica qué cambia
en la instancia si lo mueves y qué significa cada opción.

### Una instancia

Arriba aparece el identificador y unas etiquetas verdes o rojas que dicen si cumple su celda: OS dentro
de la tolerancia, estructura pedida, tiempos en rango y grafo válido. Debajo, ocho tarjetas con tareas,
order strength (con una barra que marca la tolerancia), estaciones del cóctel frente a LB1 y LB2,
etapas, tareas en cadena, cuellos de botella, grado medio y tiempo medio. Y cinco pestañas:

| Pestaña | Para qué sirve |
|---|---|
| Grafo | El grafo por etapas. Colorea los nodos por estructura, por tiempo o por la estación que les asigna una regla. Con *Resaltar una tarea* se marcan sus predecesoras en azul y sus sucesoras en ámbar |
| Tareas | Tabla con tiempo, etapa, predecesoras, sucesoras y los atributos que usan las reglas (NS, NSI, PP, CI, CS, holgura). Se puede filtrar y descargar en CSV |
| Tiempos | Histograma de t_i/c y los datos básicos: suma, mínimo, máximo, tareas mayores que c/2, LB1 y LB2 |
| Heurísticas | K de cada regla frente a LB1, el rollout y la asignación por estación de la regla que elijas, con la carga de cada estación |
| Exportar | Descarga la instancia en JSON o `.alb`. En local también puede guardarla en una carpeta del proyecto |

Si la instancia trae varios tiempos de ciclo, un selector arriba cambia con cuál se evalúa: el grafo y
los tiempos no cambian, pero sí t/c, LB1, LB2 y K.

### Una familia

*Generar familia* produce las instancias y las resuelve con las 12 reglas en un solo paso: una familia
se mira en conjunto, no de una en una. La cabecera resume el lote (instancias, pares (instancia, c),
semilla y tasa de rechazo) y cuatro tarjetas dan el SBS, el K medio del cóctel, el empate total y el
óptimo demostrado. Y cuatro pestañas:

| Pestaña | Qué contesta |
|---|---|
| Las 12 reglas | Cuántas estaciones usa cada regla de media, cuántas de más frente a la mejor (y en el peor caso) y en qué fracción de los pares acierta sola |
| Tendencia | Cómo cambian el error y el acierto de cada regla a lo largo del factor que dejaste en rango. **Si dos líneas se cruzan, la regla que conviene cambia con ese factor**: es justo la señal que el selector tiene que aprender |
| Instancias | Una fila por par (instancia, c). Al elegir una, debajo se despliega esa instancia entera: su grafo, sus tareas, sus tiempos y sus 12 reglas |
| Exportar | Todo el lote en un único `.zip`, más el manifiesto y el YAML de la familia |

El error (K de la regla − menor K entre las 12) y la frecuencia de acierto son comparables entre
tramos; K a secas no lo es, porque depende sobre todo del tamaño y de la distribución de tiempos de
cada instancia. Por eso la primera gráfica de la tendencia muestra la dificultad (K del cóctel y LB1)
como contexto, y las otras dos el comportamiento de las reglas.

El `.zip` trae las instancias, el manifiesto, la tabla de desempeño por par (instancia, c), el resumen
por instancia y por regla, el YAML de la familia y un LEEME. El YAML sirve tal cual para repetir la
familia completa desde la línea de comandos.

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

Generar una familia de experimentos:

```powershell
python -m salbp_selector.gen --experiment configs/experiments/E1_os06_n20-50_bm.yaml --out data/raw/E1/
python -m salbp_selector.gen --experiment configs/experiments/ --out data/raw/        # todas
```

Escribe `instances.jsonl.gz` y un `manifest.json` con la definición de la familia, el número de
instancias, la tasa de rechazo, el resumen de los valores sorteados de cada factor y la huella SHA-256
del archivo.

Resolver un lote y guardar **todos** los datos del motor (K de las 12 reglas, asignación por estación,
cargas, tiempo ocioso, LB1, LB2 y, si se pide, el rollout con sus estados de decisión), con una fila por
par (instancia, tiempo de ciclo):

```powershell
python -m salbp_selector.dataset --instances data/raw/E1 --out data/perf/E1 --rollout
```

Deja `performance.jsonl.gz` (registro completo), `performance_summary.csv` (tabla plana),
`rule_ranking.csv` (K promedio por regla y SBS por grupo) y `performance_manifest.json`.

Generar por celdas, como antes de las familias:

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
| `--experiment` | Archivos o carpeta de familias; sustituye al modo por celdas |
| `--instances` | Instancias por familia, si se quiere otro número que el del YAML |

Además de las instancias, escribe `generation_log.json` con la configuración usada, la tasa de rechazo de
cada celda y la huella SHA-256 de cada archivo.

Para comprobar el generador (cumplimiento de celdas, tasa de rechazo, cobertura de la capa ampliada y
reproducibilidad) y obtener un informe en `reports/F2B_validacion_generador.md`:

```powershell
python -m salbp_selector.gen.validate --per-cell 100 --extended 2000
```

Para comparar el generador y el motor con los conjuntos públicos (Otto et al. 2013 y las 269 instancias
de Scholl), descargados de assembly-line-balancing.de:

```powershell
python scripts/prepare_external.py --src "C:/PFG/Datasets" --out data/external
python scripts/validate_external.py --per-cell 25 --sizes 20 50 100
python scripts/fit_times.py --max-per-dist 60
```

Los hallazgos de la última comparación están en
[`reports/F2C_hallazgos_validacion.txt`](reports/F2C_hallazgos_validacion.txt).

## Uso desde Python

```python
from salbp_selector.gen import CellSpec, FamilySpec, generate, generate_family
from salbp_selector.core import run_rule, run_cocktail, run_rollout, save_instance
from salbp_selector.dataset import evaluate_instance

# una celda suelta
cell = CellSpec(n=50, os_target=0.6, structure="mixed", time_dist="bm")
inst = generate(cell, seed=1)

run_rule(inst, 1).K                 # estaciones con R1
run_cocktail(inst)["K_min"]         # menor K entre las 12 reglas
run_cocktail(inst)["min_k_rules"]   # qué reglas lo alcanzan
run_rollout(inst).K                 # rollout
save_instance(inst, "mi_instancia.json")

# una familia de experimentos
fam = FamilySpec.load("configs/experiments/E1_os06_n20-50_bm.yaml")
for inst in generate_family(fam, master_seed=20261216, instances=10):
    for rec in evaluate_instance(inst, rollout=False):   # un registro por (instancia, c)
        rec["K"], rec["stations"], rec["loads"], rec["error"], rec["proven_optimal"]
```

### Nada se llama "óptimo"

La menor K entre las 12 reglas **no** es el óptimo del problema: otros métodos pueden dar menos
estaciones. En el código, los informes y la app se habla de *las reglas que alcanzan el menor K*
(`min_k_rules`) y de *la mejor regla entre las 12*. Solo se usa "óptimo demostrado"
(`proven_optimal`) cuando K iguala una cota inferior, máx(LB1, LB2), porque ahí sí está probado.
La medida con la que se evalúa una elección es el error en estaciones, K_elegida − K_mínimo, que no es
binario: si varias reglas empatan en el mínimo, todas cuestan 0.

## Formato de archivo

Las instancias se guardan en JSON:

```json
{
  "instance_id": "gen-v1-core-n50-os06-mix-bm-000000",
  "n": 50,
  "cycle_time": 1000,
  "times": [312, 87, 455],
  "precedences": [[1, 2], [1, 3]],
  "meta": {"layer": "family", "family": "E1", "seed": 918273, "os_target": 0.6, "os": 0.601,
           "cycle_times": [1000, 1200, 1500], "factor_values": {"n": 50, "os": 0.6}}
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
