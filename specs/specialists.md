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
| `fast` | `claude-haiku-5-5`, sin pensamiento previo | A los 650 ms sin primer token |
| `capable` | `claude-opus-5-6`, esfuerzo `low` | A los 3 s, porque siempre piensa antes de escribir |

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

## Pendiente

- Correr la prueba real: calidad, tiempo al primer token y a la primera frase, y costo.
- Conectarlo al director y a la guardia.
- Los plazos de `capable` y de abandono son supuestos hasta medir.
