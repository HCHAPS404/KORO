# Panel

Muestra cada llamada mientras ocurre: quién habla, qué decidió el servidor y qué trabajo quedó comprobado.
Vive en `apps/dashboard` (Next.js, exportado como archivos fijos) y recibe los datos de
`src/koro/runtime/panel.py`. Cubre RNF-08 y sirve como prueba visible de RF-13. Está en inglés, para los
jueces, y en español.

| Parte | Qué muestra |
| --- | --- |
| Titular | Qué pasa ahora: “Marco is calling the technician”, “Done, and checked” |
| Partitura | Una línea por voz y una por trabajo, en el tiempo de la llamada |
| Conversación | Lo que se dijo. Solo con la llave |
| Lo que KORO comprobó | Las `required_actions` de la hoja, con lo que devolvió el sistema: número de orden, hora, entrega |
| Cómo decidió KORO | Los eventos del motor en palabras: traspasos aprobados o negados, frases frenadas, peligros |

Sin llamadas en vivo, muestra dos ejemplos grabados en el simulador, marcados como tales.

## De dónde salen los datos

`GET /panel/calls` es SSE. Al conectar manda las llamadas recientes y después, cada vez que una cambia, la
manda entera (`CallView`). Si quien mira va lento, varios cambios le llegan como uno.

El panel no toca el director ni frena el turno: `_serve` le pasa al director un `CallStore` que, después de
guardar, avisa al panel (`Followed`), y le agrega los `KoroEvent`. Las llamadas quedan en la memoria del
servidor: las últimas 30, por 24 horas como mucho. Al reiniciar, la lista empieza vacía y las llamadas en
curso vuelven a salir con su primer cambio.

`CallView` está escrito dos veces, en `panel.py` y en `lib/types.ts`. Al cambiarlo se tocan los dos y se
graban otra vez los ejemplos; una prueba avisa si quedaron viejos.

## Qué ve cada quien

| | Sin llave | Con llave |
| --- | --- | --- |
| Voces, tiempos, traspasos, trabajo comprobado | Sí | Sí |
| Lo que se dijo y los datos del caso | No | Sí, sin PIN, tarjetas ni teléfonos |
| Números de orden | No | Sí |
| Cuál fue el peligro | No: solo que lo hubo | Sí |

La llave es `KORO_PANEL_KEY` y va en la dirección, después del `#`: `https://PANEL/#key=LLAVE`. El navegador
no manda esa parte a nadie. Sin `KORO_PANEL_KEY`, el servidor solo da la vista pública. Sin
`TWILIO_AUTH_TOKEN` escucha solo en la propia máquina y lo muestra todo.

El teléfono no aparece en ninguna de las dos vistas, ni enmascarado.

## En esta máquina

Con Node 22.18 o posterior:

```sh
uv run --env-file .env python -m koro.runtime                       # el servidor, en el puerto 8000
uv run python -m koro.relay_sim --url ws://127.0.0.1:8000/relay     # la llamada: tú escribes
cd apps/dashboard && npm ci && npm run dev                          # el panel, en localhost:3000
```

Grabar otra vez los ejemplos, sin llave ni costo:

```sh
uv run python -m koro.relay_sim.record
```

## En Render

`render.yaml` crea `koro-panel`, un sitio de archivos fijos. Las variables se leen al compilar: después de
cambiarlas hay que desplegar de nuevo.

1. Tras el primer despliegue del servidor, copiar su dirección en `NEXT_PUBLIC_KORO_URL` de `koro-panel`.
2. Poner en `NEXT_PUBLIC_KORO_NUMBER` el número de Twilio, para que salga en la cabecera.
3. Copiar `KORO_PANEL_KEY`, que Render inventa en el servicio `koro`, y armar el enlace para los jueces.

## Falta

- Verlo con una llamada real de Twilio: los tiempos de las barras se calculan por el largo de cada frase.
- Las llamadas de antes de un reinicio, cuando exista el historial en Postgres.
- La razón de cada voz está en español en `voices.yaml`. El panel la traduce en `lib/words.ts`; una razón
  nueva sale en español hasta agregarla allí.
