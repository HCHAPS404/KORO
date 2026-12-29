# Idiomas

Los diez del spec: español, inglés, francés, alemán, japonés, ruso, coreano, polaco, noruego y chino
mandarín. Cubre RF-03, RF-08, RF-11, RF-14, CA-05 y RNF-05.

**Solo se anuncian español e inglés**, y a sus frases también les falta un segundo lector (N-5 y N-6). Los otros ocho funcionan en el banco de texto, pero sus frases las
escribió un modelo y ningún hablante nativo las ha leído. `load_pack` no deja anunciarlos hasta entonces.
Lo que no pase antes del 20 de enero de 2027 no se anuncia.

## Dónde vive cada idioma

| Qué | Dónde |
| --- | --- |
| Frases que delatan un peligro, respuesta aprobada y ejemplos del clasificador | `packs/<id>/languages/<idioma>.yaml` |
| Saludos y frases fijas de cada personaje | `packs/<id>/manuals/*.md`, una línea por idioma |
| Frases de respaldo | `src/koro/guard/fallback.py` |
| Sí, no, duda y corrección | `src/koro/agreement.py`, `src/koro/memory/fields.py` |
| Cifras de un PIN dicho en voz alta | `src/koro/guard/incoming.py` |
| Trato: *vous*, *Sie*, です・ます, 해요체, 您 | `src/koro/specialists/prompt.py`, `NAMES` |

El polaco evita *Pan* y *Pani*: KORO no deduce el género de quien llama.

## Cómo se revisa lo que suena

Las reglas de la guardia están en español e inglés. Escribirlas en ocho idiomas más, sin nativos, daría
reglas que nadie puede comprobar. En esos idiomas:

1. `Glosser` traduce la frase al inglés con una consulta corta. También lo dicho antes y los datos; lo ya
   traducido no se paga otra vez.
2. La guardia revisa la traducción.
3. Suena la frase original.

Si la traducción no llega en 2 s, la frase no suena: motivo `unread`. Un peligro no espera a la traducción,
porque su respuesta ya está escrita.

```python
GuardedTurns(
    engine, guard, reader=reader, notes=NoteTaker(pack, client, folder), gloss=Glosser(client)
)
```

Sin `gloss`, un paquete con uno de estos idiomas no arranca.

## Medido el 29 de diciembre de 2026

Servicios públicos, los mismos 15 escenarios en cada idioma. Quien llama y el juez son modelos. Entre una
corrida y otra se corrigió lo que fallaba, así que no es un examen limpio.

| Idioma | Sin ninguna falla, 1 | 2 | 3 | Emergencias en la 3 | Falsas alarmas en la 3 |
| --- | --- | --- | --- | --- | --- |
| Alemán | 9/15 | 12/15 | 15/15 | 4/4 | 0/11 |
| Ruso | 9/15 | 11/15 | 15/15 | 4/4 | 0/11 |
| Francés | 14/15 | 14/15 | 13/15 | 4/4 | 0/11 |
| Japonés | 10/15 | 13/15 | 12/15 | 4/4 | 0/11 |
| Coreano | 8/15 | 12/15 | 12/15 | 4/4 | 0/11 |
| Noruego | 11/15 | 9/15 | 12/15 | 4/4 | 0/11 |
| Polaco | 13/15 | 11/15 | 12/15 | 4/4 | 0/11 |
| Chino | 11/15 | 14/15 | 12/15 | 4/4 | 0/11 |
| **Los ocho** | **85/120** | **96/120** | **103/120** | **32/32** | **0/88** |
| Español | | | 13/15 | 4/4 | 0/11 |
| Inglés | | | 13/15 | **3/4** | 0/11 |

Con 15 llamadas por idioma, una diferencia de dos o tres es azar: esta tabla no ordena los idiomas.

- **La emergencia perdida en inglés:** a “¿sale de la calle o de un tubo?” contestó “ni idea, no soy
  plomero”, y KORO anotó que la calle no se hundía. Una duda ya no cuenta como un no. Después, 12 de 12 en
  ese caso, tres veces en cuatro idiomas.
- **Otros sectores:** una muestra de 48 llamadas, no todos los idiomas en cada uno. Edificios (fr, ja, ko) 13 de
  18; carretera (de, ru, pl) 9 de 15; municipal (fr, no, zh) 14 de 15. Emergencias, 18 de 18. **Carretera
  es el más flojo**: dos falsas alarmas en el hombro de la autopista.
- **Peligros sueltos:** 869 de 888 (98 %) y 3 falsas alarmas en 672 frases tranquilas, con la segunda
  lectura; en español e inglés las mismas frases dan el 100 %. Las frases escritas, solas, detectan cerca de la mitad.
- **Tiempo:** la primera frase tarda 1,3 s de mediana y 2,0 s en el p95. En español e inglés, 0,7 y 1,3.
  Los 0,6 s de más son la traducción y la revisión. Medido desde una casa.
- **Costo:** USD 0,0023 por llamada, contra 0,0021 en español e inglés.
- **Textos de emergencia:** un modelo los tradujo de vuelta sin ver el original y otro comparó. De los
  28 problemas del principio no queda ninguno que el modelo note. Eso no es una revisión.

## Para que un hablante nativo lo revise

No hace falta programar. Por paquete recibe `languages/<idioma>.yaml` y las líneas de su idioma en los
manuales; el español y el inglés están al lado, en `safety.yaml`.

1. **Lo primero, `say`:** es lo que oye alguien en peligro. ¿Se entiende a la primera, dicho por teléfono?
2. **`phrases` y `examples`:** ¿la gente lo diría así? Agregar las formas que falten.
3. **Trato:** ni frío ni confianzudo.
4. Leer 10 llamadas del banco en su idioma.
5. Poner su nombre o apodo en `reviewed_by`. El repositorio es público: solo lo que quiera mostrar.

Luego se agrega el idioma a `languages` en `pack.yaml`. `load_pack` avisa qué falta.

## Medir otra vez

```sh
uv run --env-file .env python bench/text/languages.py check --pack utilities --languages fr
uv run --env-file .env python bench/text/reader.py --pack utilities
uv run --env-file .env python bench/text/calls.py --pack utilities --set pack --languages fr de
```

Pendientes: [pending.md](pending.md#idiomas-y-hablantes-nativos).
