# Servidor, Twilio y simulador

El servidor vive en `src/koro/runtime`, la parte de Twilio en `src/koro/telephony` y el simulador en
`src/koro/relay_sim`. Cubre RNF-02 y RNF-08.

| Ruta | Qué hace |
| --- | --- |
| `POST /voice` | Entra una llamada: responde el TwiML que abre Conversation Relay |
| `WS /relay` | La conversación |
| `POST /voice/after` | Terminó la sesión: marca a `KORO_HUMAN_NUMBER` si hubo traspaso, o cuelga |
| `GET /health` | Para Render |

- **Firma:** con `TWILIO_AUTH_TOKEN`, todo exige la firma de Twilio. Sin él, solo escucha en la propia
  máquina.
- **Teléfono:** no entra al expediente ni a los registros. Queda un id que no se puede revertir y los últimos 4 dígitos.
- **Voz:** cada especialista cambia la voz con un mensaje `language`.

## Variables

| Variable | Para qué |
| --- | --- |
| `ANTHROPIC_API_KEY` | Claude |
| `TWILIO_AUTH_TOKEN` | Comprobar la firma |
| `PUBLIC_URL` | Dirección pública. En Render se usa `RENDER_EXTERNAL_URL` |
| `KORO_HUMAN_NUMBER` | A quién se pasa la llamada |
| `REDIS_URL` | Resultados de herramientas. Sin ella, en memoria |
| `KORO_EMBEDDER` | Carpeta de MiniLM. Sin ella se entrena la base, unos 7 s y solo en desarrollo |
| `KORO_MODEL_CAPABLE` | Cambiar Sonnet 5.6 por otro modelo |
| `KORO_EARLY` | Con `0`, KORO espera a que la persona termine antes de pensar |
| `KORO_CAPABLE_ROLES` | Especialistas que hablan con el modelo capaz: `reception,dispatch` |

## Simulador

Levanta el servidor real y le habla con el protocolo de Twilio, por texto.

```sh
uv run python -m koro.relay_sim --demo              # la llamada de María, sin llave ni costo
uv run --env-file .env python -m koro.relay_sim     # con Claude: tú escribes
```

Escribe para hablar, `#2468` para marcar el PIN y Ctrl+D para colgar. `--technician rejects` hace que
el técnico no acepte. Los milisegundos van desde que terminas de hablar hasta el primer texto: no
incluyen el reconocimiento ni la voz de Twilio. `--pause 0.6` imita lo que tarda Twilio en confirmar.

Con `--demo` las respuestas son un guion fijo. Prueba el servidor, el director y las herramientas, no lo
que decidiría Claude.

Cuánto se gana al adelantar el turno, con Claude y nunca más de 150 peticiones:

```sh
uv run --env-file .env python bench/voice/early.py
```

Medir Haiku contra Sonnet: `bench/text/specialists.py`, en [specialists.md](specialists.md).
Para conversar con cada uno, corre el simulador con y sin
`KORO_CAPABLE_ROLES=reception,dispatch,agenda`.

## Falta comprobar con una llamada real

Está escrito según la documentación de Twilio, sin haberlo probado contra Twilio:

- Si las transcripciones parciales traen toda la frase o solo lo nuevo. Si es lo segundo, ningún turno
  adelantado sirve y se paga de más. La documentación no lo dice.
- La firma del WebSocket, que se calcula sobre la dirección `wss://`.
- El idioma `multi` de Deepgram y el cambio de voz con `-v4`.
- Si `end` corta lo que está sonando. Por si acaso, el director espera un tiempo calculado.
