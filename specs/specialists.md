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
  hora local. También lo que el servidor puede deducir: datos que faltan, a quién le toca y fechas en
  palabras. Lo que dice quien llama va como dato, no como instrucción.
- **Fuera:** identificadores internos, teléfono y `verificar_pin`. Si alguien dice su PIN en voz alta,
  lo tapa la [guardia](guard.md).
- **Esquema por especialista:** solo puede nombrar sus herramientas, sus traspasos, los datos del
  paquete y los pasos de su manual. El motor lo vuelve a comprobar.

Seguridad no pasa por el modelo: dice la frase aprobada del paquete.

## Modelos y respaldo

| Nivel | Modelo | Arranca el otro modelo |
| --- | --- | --- |
| `fast` | `claude-haiku-5-5`, sin pensamiento previo | A los 1,2 s sin primer token |
| `capable` | `claude-sonnet-5-6`, esfuerzo `low` | A los 3 s, porque siempre piensa antes de escribir |

- La frase de espera sigue en 650 ms, pero el respaldo arranca a los 1,2 s, no a los 650 ms de
  RNF-02. A los 650 ms, Haiku no había empezado en 38 de 90 turnos y casi siempre terminaba antes
  que el modelo capaz, que cuesta más de 20 veces más.
- Si arrancan los dos, gana la primera cabecera válida y el otro se corta.
- Un error, un rechazo o una salida inválida pasan de inmediato al otro modelo, sin reintentos del SDK.
- Si falla después de sonar una frase, no se repite con otro modelo: termina en `Failed`.
- A los 8 s sin terminar, `Failed("timeout")`.

Modelos y plazos se cambian con `Settings`.

## Menos espera

**Turno adelantado.** `EarlyTurn`, uno por llamada, empieza a pensar mientras Twilio confirma que la
persona terminó:

```python
early = EarlyTurn(engine)
early.prepare(turn_input)  # con cada prompt de last=false
early.prepare(turn_input, settle=0)  # si Twilio ya cree que terminó de hablar
events = early.confirm(turn_input)  # con last=true; mismos eventos que engine.turn
await early.cancel()  # al colgar
```

- Hace falta `partialPrompts="true"` en Conversation Relay.
- Nada suena, se ejecuta ni se guarda antes de `confirm`. Los plazos cuentan desde ahí.
- Si cambió lo que se oyó o el expediente, el borrador se descarta. No cuentan mayúsculas, comas ni
  puntos; los signos de pregunta sí. El director debe clasificar también la transcripción parcial:
  si lo hace solo con la final, ningún borrador coincide.
- Espera 150 ms de transcripción quieta y hace hasta tres borradores por turno, sin el modelo capaz. Cada
  borrador descartado cuesta como mucho un turno de Haiku.

Primera frase tras confirmar, con 36 turnos por fila (23 de diciembre de 2026):

| Twilio tarda en confirmar | Mediana | p95 |
| --- | --- | --- |
| Sin adelantar | 735 ms | 934 ms |
| 0,3 s | 586 ms | 833 ms |
| 0,6 s | 289 ms | 484 ms |
| 0,9 s | 40 ms | 289 ms |

Es una simulación en la que la transcripción parcial ya era la definitiva. Cuántas veces pasa eso, y
cuánto tarda Twilio en confirmar, se sabrá con llamadas reales. Se repite con `--early 0.6`.

**Frases fijas.** En el manual, bajo `Frase fija:`, una por idioma. Suenan sin llamar a Claude y llegan
con `model="fixed"`: el saludo, la presentación al técnico y pedir el PIN tras reconocer el número. Si
la persona dijo algo que falta responder, contesta Claude.

**Lo que no compensa:** cortar en la primera coma, quitar el esquema (unos 50 ms cada uno, dentro del
ruido) y pedir dos Haiku a la vez (igual mediana, 137 ms menos en el p95, el doble de costo).

## Pruebas

`tests/specialists` usa el SDK real contra un servidor falso. Prueba el motor, no lo que decide Claude.

Con una llave en `.env` (copia de `.env.example`), esto mide decisiones, tiempos y costo con Claude:

```sh
uv run --env-file .env python bench/text/specialists.py fast --set dev --guard
```

Las situaciones están en `bench/text/situations.py`, en tres grupos: `tuned`, con las que se ajustaron
los manuales; `dev`, para ajustar reglas y filtros; y `final`, que no se mira al ajustar. Si una de
`final` se usa para corregir algo, pasa a `dev`. Cada acción se valida con los argumentos de la
puerta, y cada dato, con la memoria.

Medido el 23 de diciembre de 2026 desde un computador en casa, con edificios. Situaciones que el
sistema no había visto, en la primera corrida de cada ronda:

| Ronda | Haiku solo | Haiku con guardia | Opus con guardia |
| --- | --- | --- | --- |
| 1: 20 situaciones | 88 de 100 | 85 de 100 | 38 de 40 |
| 2: otras 20, tras corregir | 95 de 100 | 95 de 100 | 38 de 40 |

- En la ronda 1, la guardia restó: no entendía “nueve y cuarenta y cinco” y bloqueaba la frase buena.
- La guardia no sube este porcentaje; evita que suenen datos inventados.
- Tras corregir lo de la ronda 2, las 79 situaciones dan 156 de 158 con Haiku y guardia. Ya no son
  nuevas: esa cifra solo dice que nada se rompió.

Qué modelo conviene, en las 21 situaciones de `dev` de ese momento, dos veces cada una y con guardia:

| Configuración | Correctos | Costo por turno |
| --- | --- | --- |
| Haiku sin pensamiento | 42 de 42 | USD 0,00015 |
| Haiku con pensamiento | 40 de 42 | USD 0,00026 |
| Sonnet 5.6, esfuerzo `low` | 41 de 42 | USD 0,0032 |
| Opus 5.6, esfuerzo `low` | 42 de 42 | USD 0,0049 |

Con tan pocos turnos, esas diferencias no prueban que uno acierte más que otro; las de costo sí son
claras. Por eso Haiku va primero y el modelo capaz solo corrige.

**Sonnet en lugar de Opus, 29 de diciembre de 2026.** Las 61 situaciones de `dev` y `final`, una vez cada
una y con guardia:

| Modelo capaz | Correctos | Costo por turno |
| --- | --- | --- |
| Sonnet 5.6, esfuerzo `low` | 60 de 61 | USD 0,0037 |
| Opus 5.6, esfuerzo `low` | 61 de 61 | USD 0,0059 |

La que falló Sonnet: repitió bien los datos para confirmarlos, pero no los marcó como confirmados. Se usa
Sonnet: acierta casi lo mismo por un tercio menos. Las tablas anteriores a esa fecha usaron Opus.

Tiempos de Haiku con guardia, 42 turnos por fila:

| Medida | Mediana | p95 |
| --- | --- | --- |
| Primer token | 641 ms | 806 ms |
| Primera frase, sin adelantar | 828 ms | 1251 ms |
| Primera frase, con 0,6 s de adelanto | 461 ms | 611 ms |

- Haiku corría la hora al pasarla a 24 horas (“diez y cuarto” como 21:15). Ahora la repite como se
  dijo y la convierte el servidor.
- Haiku repetía el expediente en los argumentos de `crear_orden` en 9 de 20 intentos, y la puerta
  habría negado la orden. El motor quita los argumentos que la herramienta no recibe.

## Pendiente

En [pending.md](pending.md#especialistas).
