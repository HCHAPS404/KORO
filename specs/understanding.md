# Comprensión

`Classifier.read(frase)` ubica lo que dice quien llama en una hoja del árbol. Devuelve la rama con su
confianza, la urgencia y la probabilidad de peligro. Cubre RF-03 y ayuda a CA-05.

- **Entrenamiento:** `packs/<id>/examples.yaml` tiene frases por hoja e idioma, y `none` para lo que
  no encaja en ninguna. Se entrena en segundos al arrancar.
- **Modelo:** una regresión logística sobre embeddings. El embedding se puede cambiar.
- **Confianza:** se calibra con frases que cada modelo parcial no vio.
- **Peligro:** suma la probabilidad de todas las hojas de peligro.
- **Empates:** una hoja urgente gana si llega al 70 % de la mejor no urgente.
- **Sin sesgo:** solo recibe el texto. No recibe idioma, acento ni voz.

El spec proponía vecinos más cercanos y un clasificador por nivel. Aquí hay uno solo por hoja, y la
categoría sale de la hoja: es más simple y basta para 21 etiquetas.

## Medición

`uv run python bench/text/understanding.py`, con frases que no se usaron para entrenar. Las escribió
quien escribió los ejemplos, así que la cifra con llamadas reales puede ser más baja.

| Embedding | Hoja correcta | Peligros con umbral 0,5 | Falsas alarmas |
| --- | --- | --- | --- |
| Base: pedazos de palabra, sin modelo | 20/48 | 33/39 | 20/72 |

La base no usa ningún modelo y no sirve para producción: es el piso a superar.
