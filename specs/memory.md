# Memoria

Lo que KORO sabe en cada turno. Cubre RF-09, RF-17, RNF-07 y CA-13.

| Qué | Dónde | Cuándo se usa |
| --- | --- | --- |
| Expediente, paso, últimos turnos y resumen | Redis, 24 h | En cada turno |
| Idioma, voz, ritmo y casos anteriores | Postgres | Al contestar y al colgar |
| Ejemplos de buenas respuestas | Postgres, y en RAM desde el arranque | En cada turno, sin consultar Postgres |

```python
memory = CallMemory(RedisStore(redis), pack)

past = await history.recall(caller_id, pack_id)  # al contestar
await memory.open(case, history=past.for_the_model() if past else "")
state = await memory.heard(case_id, text, language)  # tapa el PIN
turn = turn_input(state, allowed_tools=tools, tool_results=await gate.outcomes(case_id))
...  # el turno, con la guardia
await memory.learned(case_id, finished.output)
await memory.spoke(case_id, role, finished.output.say)
await memory.interrupted(case_id, sounded)  # queda solo lo que alcanzó a sonar
await history.remember(case, order_numbers, at)  # al colgar
```

## Reglas

- **El modelo propone datos; la memoria decide.** Solo entran los de la plantilla de la situación y
  con su tipo. Lo que vino de una herramienta no se pisa.
- **Confirmar exige una pregunta:** `confirmed` solo vale si KORO acababa de preguntar y la persona no
  se negó. Un valor nuevo entra sin confirmar.
- **El sí lo decide el servidor:** si KORO leyó los datos, la persona dijo que sí y el modelo pide la
  orden o la visita, todo lo ya anotado queda confirmado (`src/koro/agreement.py`).
- **Nada se pierde al escribir a la vez:** cada cambio se aplica sobre lo último guardado.
- **Un redespliegue no corta el caso:** `open` sigue donde estaba.
- **Una duda no niega un peligro.** “Ni idea, no soy plomero” no anota que la calle no se hunde.
- **La historia espera al PIN.** Idioma y voz se usan desde el saludo.
- **El resumen no usa modelo:** guarda el comienzo y lo más reciente, hasta 900 letras.
- **`CallerHistory.forget`** borra lo que se recuerda de una persona.

`prepare(db)` crea las tablas de `schema.sql`.

## Pruebas

`tests/memory` prueba la llamada en memoria y con un Redis simulado. Las de Postgres necesitan una base
con pgvector que se pueda vaciar; en CI corren siempre:

```sh
KORO_TEST_DATABASE_URL=postgresql://postgres@localhost:5432/postgres uv run pytest tests/memory
```

## Pendiente

En [pending.md](pending.md#memoria).
