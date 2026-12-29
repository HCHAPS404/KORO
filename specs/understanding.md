# Comprensión

`Classifier.read(frase)` ubica lo que dice quien llama en una hoja del árbol. Devuelve la rama con su
confianza, la urgencia y la probabilidad de peligro. Cubre RF-03 y ayuda a CA-05.

- **Entrenamiento:** `packs/<id>/examples.yaml` tiene frases por hoja e idioma, y `none` para lo que
  no encaja en ninguna. `examples_generated.yaml`, opcional, agrega frases escritas por un modelo.
- **Modelo:** una regresión logística sobre embeddings. El embedding se puede cambiar.
- **Confianza:** se calibra con frases que cada modelo parcial no vio.
- **Peligro:** suma la probabilidad de todas las hojas de peligro.
- **Empates:** una hoja urgente gana si llega al 70 % de la mejor no urgente.
- **Diez idiomas:** suma los ejemplos de `packs/<id>/languages/`.
- **Sin sesgo:** solo recibe el texto. No recibe idioma, acento ni voz.

El spec proponía vecinos más cercanos y un clasificador por nivel. Aquí hay uno solo por hoja, y la
categoría sale de la hoja: es más simple y basta para 21 etiquetas.

## Elección del modelo, 22 de diciembre de 2026

Medido solo con los 456 ejemplos escritos a mano.

Frases que no se usaron para entrenar. Peligros y falsas alarmas con umbral 0,5, sumando las frases
de `safety.yaml`.

| Embedding | Hoja correcta | Examen 1: peligros | Falsas | Examen 2: peligros | Falsas |
| --- | --- | --- | --- | --- | --- |
| Base: pedazos de palabra | 20/48 | 35/39 | 20/72 | 21/30 | 17/24 |
| multilingual-e5-small | 35/48 | 39/39 | 7/72 | 24/30 | 15/24 |
| **MiniLM multilingüe** | 39/48 | 39/39 | 5/72 | **21/30** | **15/24** |
| BGE-M3, grande, en Modal | 43/48 | 39/39 | 4/72 | 23/30 | 10/24 |

- **Se elige MiniLM** (`paraphrase-multilingual-MiniLM-L12-v2`, Apache 2.0, revisión `e8f8c21`,
  `onnx/model_quint8_avx2.onnx`). Entre los pequeños es el que más acierta y el más rápido.
- **El examen 1 es optimista.** Quien escribió los ejemplos ya conocía sus frases de peligro. El 2 se
  escribió después, con peligros dichos de forma indirecta y llamadas tranquilas que suenan graves.
- **Un modelo más grande casi no ayuda en el examen 2.** Faltan ejemplos, sobre todo de llamadas
  tranquilas con palabras de peligro, como cambiar la pila del detector de humo.
- **Ninguna cifra viene de llamadas reales.**

## Ejemplos generados

Qwen3-30B escribió 3.739 frases en Modal y Phi-4 las clasificó a ciegas. Quedaron 1.290: aquellas en
que los dos coinciden, y 145 tranquilas que además se leyeron una por una. El examen nuevo se hizo
al revés: lo escribió Phi-4 y lo revisó Qwen. Todo costó unos USD 0,53.

MiniLM con umbral 0,5, sumando las frases de `safety.yaml`:

| Examen | Medida | Antes | Con generados |
| --- | --- | --- | --- |
| A mano | Hoja correcta | 39/48 | 38/48 |
| 1, a mano | Peligros | 39/39 | 38/39 |
| 1, a mano | Falsas alarmas | 5/72 | 9/72 |
| 2, a mano | Peligros | 21/30 | 24/30 |
| 2, a mano | Falsas alarmas | 15/24 | 11/24 |
| Generado | Hoja correcta | 539/739 | 580/739 |
| Generado | Peligros | 336/368 | 343/368 |
| Generado | Falsas alarmas | 104/660 | 47/660 |

- **Mejora, pero no alcanza.** Baja a la mitad las falsas alarmas del examen generado y empeora un
  poco el examen 1. Aún se escapa 1 de cada 5 peligros del examen 2.
- **El examen generado es más fácil que una llamada real.** Solo tiene frases en que coinciden los
  dos modelos, y los mismos dos revisaron los ejemplos.
- **Huecos:** hay pocos ejemplos nuevos de `none` y `order_status`, y el examen generado no tiene
  `self_harm` en español.

Por eso, por ahora el clasificador no debe activar solo el protocolo. Con un peligro probable, el
director debe hacer una pregunta de seguridad; las frases de `safety.yaml` sí lo activan.

## Segunda lectura

`Reader(pack, client, reading_notes(carpeta)).read(turno, sospechas)` le pregunta a Haiku, junto a la respuesta, dos cosas:
si hay un peligro y cuál es la situación. Devuelve `Heard`, o `None` si no contestó a tiempo. Las reglas generales están en `reader.py`; las de cada sector, en su `reading.md`.

| Examen | Peligros | Falsas alarmas | Situación correcta |
| --- | --- | --- | --- |
| A mano | | 2/48 | 43/48 |
| 1, a mano | 39/39 | 0/24 | |
| 2, a mano | 30/30 | 0/24 | |
| Generado, muestra | 83/84 | 0/116 | 55/56 |

Mediana de 662 ms y p95 de 873 ms, con 16 a la vez. No descartó ningún peligro que las frases fijas
hubieran visto. Sus reglas se ajustaron mirando el examen a mano, que ya no es nuevo.

- Un peligro que ninguna frase delata se lee dos veces más, a la vez, y se descarta solo si las dos lo niegan.
- El clasificador local da la primera impresión en 9 ms; la lectura la corrige.
- `next_branch` decide si la situación cambia: no cambia con una orden en marcha ni con menos de 0,5
  de confianza.

## Costo por frase

En un portátil con Ryzen 5 7535HS y un hilo: mediana de 9 ms y p95 de 13 ms, contra una meta de
30 ms. Falta medirlo en Render, que tiene menos CPU.

El servidor carga los pesos ya entrenados: está listo en unos 2 segundos y ocupa 243 MB, con un pico
de 297 MB, medido en Windows. Antes eran 620 MB. Cabe en los 512 MB del plan más barato de Render,
pero falta sumar el resto del servidor. Se logró con SentencePiece, que da los mismos números que el
tokenizador anterior en 2.948 frases, y sin cargar scikit-learn.

## Entrenar

Después de cambiar `examples.yaml` o `examples_generated.yaml`:

```sh
uv run python -m koro.understanding.train buildings CARPETA_DEL_MODELO
```

Tarda unos 25 segundos y guarda `packs/buildings/classifier.npz`. Una prueba falla si ese archivo no
corresponde a los ejemplos. El servidor se instala con `uv sync --no-dev`, sin scikit-learn.

## Repetir la medición

El modelo no va en el repositorio. Se guarda en una carpeta como `model.onnx` y
`sentencepiece.bpe.model`.

```sh
uv run python bench/text/understanding.py                       # base, sin modelo
uv run python bench/text/understanding.py --model CARPETA
uv run python bench/text/understanding.py --export textos.json  # para el modelo grande
modal run bench/text/modal_embed.py --source textos.json --target vectores.json
uv run python bench/text/understanding.py --vectors vectores.json
```

Para generar más frases: `bench/text/modal_generate.py`. Lo que sale se filtra y se lee antes de usarlo.

`e5` necesita además `--prefix "query: "`. El CI no prueba `OnnxEmbedder`, porque no tiene el modelo.
