# Servidor, Twilio y simulador

El servidor vive en `src/koro/runtime`, la parte de Twilio en `src/koro/telephony` y el simulador en
`src/koro/relay_sim`. Cubre RNF-02 y RNF-08.

| Ruta | Qué hace |
| --- | --- |
| `POST /voice` | Entra una llamada: responde el TwiML que abre Conversation Relay |
| `WS /relay` | La conversación |
| `POST /voice/after` | Terminó la sesión: marca a `KORO_HUMAN_NUMBER` si hubo traspaso, reabre la sesión si falló (2 veces, y luego una persona), o cuelga |
| `GET /panel/calls` | Las llamadas en vivo, para el [panel](dashboard.md) |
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
| `KORO_PACK` | Sector que atiende: `buildings` si se omite, `roadside`, `municipal` o `utilities`. Es el que contesta si el número marcado no es de otro |
| `TWILIO_NUMBER_…` | El número de cada sector, con el nombre que da su `number_env`. Un solo servidor los atiende todos |
| `KORO_CALLS_PER_DAY` | Llamadas al día por número: 5 si se omite; con `0`, sin tope, como en `render.yaml` |
| `KORO_CALLS_TOTAL` | Llamadas al día entre todos los números, el freno al gasto: 100 si se omite; con `0`, sin tope |
| `KORO_OFF` | Con `1` no se abre ninguna llamada nueva: se avisa y se pasa a `KORO_HUMAN_NUMBER` |
| `DATABASE_URL` | Postgres con lo que se recuerda de cada persona. Sin ella, KORO atiende igual y no recuerda |
| `REDIS_URL` | La llamada en curso y los resultados de herramientas, 24 h. Sin ella, en memoria: un reinicio los pierde |
| `KORO_EMBEDDER` | Carpeta de MiniLM. Sin ella se entrena la base, unos 7 s y solo en desarrollo |
| `KORO_MODEL_CAPABLE` | Cambiar Sonnet 5.6 por otro modelo |
| `KORO_PANEL_KEY` | Abre en el panel lo que se dijo. Sin ella, solo la vista pública |
| `KORO_EARLY` | Con `0`, KORO espera a que la persona termine antes de pensar |
| `KORO_CAPABLE_ROLES` | Especialistas que hablan con el modelo capaz: `reception,dispatch` |

## Simulador

Levanta el servidor real y le habla con el protocolo de Twilio, por texto.

```sh
uv run python -m koro.relay_sim --demo              # la llamada de María, sin llave ni costo
uv run --env-file .env python -m koro.relay_sim     # con Claude: tú escribes
uv run --env-file .env python -m koro.relay_sim --pack roadside   # otro sector
```

Escribe para hablar, `#2468` para marcar el PIN y Ctrl+D para colgar. `--technician rejects` hace que
el técnico no acepte. Los milisegundos van desde que terminas de hablar hasta el primer texto: no
incluyen el reconocimiento ni la voz de Twilio. `--pause 0.6` imita lo que tarda Twilio en confirmar.

Con `--demo` las respuestas son un guion fijo. Prueba el servidor, el director y las herramientas, no lo
que decidiría Claude.

Cuánto se gana al adelantar el turno, con Claude y nunca más de 150 peticiones:

```sh
uv run --env-file .env python bench/voice/early.py
uv run python bench/voice/load.py --calls 20   # nuestro código con muchas llamadas, sin Claude
```

Medir Haiku contra Sonnet: `bench/text/specialists.py`, en [specialists.md](specialists.md).
Para conversar con cada uno, corre el simulador con y sin
`KORO_CAPABLE_ROLES=reception,dispatch,agenda`.

## Primera llamada real

`render.yaml` describe el servidor: USD 7 al mes, en Virginia, junto a Twilio. Al construirlo descarga
MiniLM, porque sin él el servidor no arranca en Render.

1. Render: abrir `https://render.com/deploy?repo=https://github.com/HCHAPS404/KORO/tree/RAMA` y poner
   `ANTHROPIC_API_KEY` y `TWILIO_AUTH_TOKEN`. Queda listo cuando `/health` responde.
   Sin cuenta de Twilio todavía, en `TWILIO_AUTH_TOKEN` va un texto largo inventado: el servidor arranca y
   rechaza las llamadas hasta poner el verdadero.
2. Twilio: aceptar los términos de IA en Voice > Settings > Privacy & Security.
3. Twilio: en el número, “A call comes in” con `https://DIRECCIÓN/voice` y método POST.
4. Llamar, y leer los tiempos en los registros de Render.

Los tiempos salen por turno y, al colgar, en mediana:

| Parte | Desde | Hasta |
| --- | --- | --- |
| Twilio confirma | La persona calla | Llega la frase final |
| KORO piensa | Llega la frase final | Sale el primer texto |
| La voz arranca | Sale el primer texto | Empieza a sonar |

No incluyen el tramo entre Twilio y el teléfono, ni guardan nada de lo que se dijo.

## Falta comprobar con una llamada real

Está escrito según la documentación de Twilio, sin haberlo probado contra Twilio:

- Si las transcripciones parciales traen toda la frase o solo lo nuevo. Si es lo segundo, ningún turno
  adelantado sirve y se paga de más. La documentación no lo dice.
- La firma del WebSocket, que se calcula sobre la dirección `wss://`.
- Los avisos de `speaker-events`: Twilio nombra la opción, pero no publica el formato. Se usa el de Telnyx,
  que imita el protocolo. Si es otro, los tiempos salen vacíos y la llamada sigue igual.
- `turnDetection` con el idioma `multi`.
- El idioma `multi` de Deepgram y el cambio de voz con `-v4`.
- `applicationReconnect`: que al reiniciar el servidor Twilio vuelva a conectar con el mismo `callSid`.
- Si `end` corta lo que está sonando. Por si acaso, el director espera un tiempo calculado.
