# Especialistas

Un turno con Claude, frase por frase. El especialista propone; el director valida la cabecera, la
guardia revisa cada frase y la puerta ejecuta. Cubre RF-07, RNF-02 y RNF-04.

```python
engine = SpecialistEngine(pack, folder, AsyncAnthropic())  # uno por paquete, siempre abierto
await engine.warm("reception")  # al entrar la llamada

async with aclosing(engine.turn(turn_input)) as events:  # al interrumpir, se cierra
    async for event in events:
        ...
```

| Evento | Qué hace el director |
| --- | --- |
| `Waiting` | Suena una frase de espera. Llega a los 650 ms sin primer token |
| `Header` | Valida confianza, traspaso y acción. Siempre llega antes de la primera frase |
| `Sentence` | La guardia la revisa y suena |
| `Finished` | Guarda los datos y el paso siguiente |
| `Failed` | No guarda nada. Si no sonó nada, usa su frase de respaldo |

El último evento es siempre `Finished` o `Failed`.

## Qué lee el modelo

- **Parte fija, en caché:** reglas, manual, herramientas, traspasos y datos del paquete. No cambia
  entre turnos ni entre llamadas.
- **Turno, como JSON:** paso, expediente, resultados de la puerta, resumen, ejemplos, conversación y
  hora local. Lo que dice quien llama va como dato, no como instrucción.
- **Fuera:** identificadores internos, teléfono y `verificar_pin`. Si alguien dice su PIN en voz alta,
  sí va en la transcripción; taparlo le toca a la guardia.
- **Esquema por especialista:** solo puede nombrar sus herramientas, sus traspasos, los datos del
  paquete y los pasos de su manual. El motor lo vuelve a comprobar.

Seguridad no pasa por el modelo: dice la frase aprobada del paquete.

## Modelos y respaldo

| Nivel | Modelo | Arranca el otro modelo |
| --- | --- | --- |
| `fast` | `claude-haiku-5-5`, sin pensamiento previo | A los 1,2 s sin primer token |
| `capable` | `claude-opus-5-6`, esfuerzo `low` | A los 3 s, porque siempre piensa antes de escribir |

- La frase de espera sigue en 650 ms, pero el respaldo arranca a los 1,2 s, no a los 650 ms de
  RNF-02. A los 650 ms, Haiku no había empezado en 38 de 90 turnos y casi siempre terminaba antes
  que Opus, que cuesta unas 35 veces más.
- Si arrancan los dos, gana la primera cabecera válida y el otro se corta.
- Un error, un rechazo o una salida inválida pasan de inmediato al otro modelo, sin reintentos del SDK.
- Si falla después de sonar una frase, no se repite con otro modelo: termina en `Failed`.
- A los 8 s sin terminar, `Failed("timeout")`.
- `claude-opus-5-6` exige que la cuenta de Anthropic conserve los datos 30 días.

Modelos y plazos se cambian con `Settings`.

## Pruebas

`tests/specialists` usa el SDK real contra un servidor falso. Prueba el motor, no lo que decide Claude.

Con una llave en `.env` (copia de `.env.example`), esto mide decisiones, tiempos y costo con Claude:

```sh
uv run --env-file .env python bench/text/specialists.py fast
```

Medido el 23 de diciembre de 2026 desde un computador en casa, con 18 situaciones de edificios:

| Medida | Haiku 5.5 | Opus 5.6 |
| --- | --- | --- |
| Turnos correctos | 89 de 90 | 36 de 36 |
| Primer token, mediana y p95 | 625 y 861 ms | 593 y 645 ms |
| Primera frase, mediana y p95 | 859 y 1205 ms | 1336 y 1633 ms |
| Costo por turno, aproximado | USD 0,00015 | USD 0,005 |

- Las frases modelo de los manuales se ajustaron con estas mismas situaciones: la cifra no dice cómo
  le irá con frases nuevas. Eso lo mide el banco de texto (RF-21).
- De una corrida a otra, la mediana del primer token de Haiku fue de 625 a 750 ms, y la de Opus, de
  593 a 1625 ms.
- Haiku corría la hora al pasarla a 24 horas (“diez y cuarto” como 21:15). Ahora la repite como se
  dijo y la convierte el servidor.
- La cabecera coincidió con la salida completa en todos los turnos: el orden del contrato se cumple.

## Pendiente

- Medir los tiempos desde Render.
- Conectarlo al director y a la guardia.
- Los plazos de `capable` y de abandono son supuestos hasta medir.
