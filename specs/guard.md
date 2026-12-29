# Guardia

Revisa cada frase antes de que suene. Cubre RF-08, RNF-12 y CA-09. En español e inglés no llama a
ningún modelo: revisar un turno toma 0,5 ms de mediana y 0,8 ms en el p95. En los otros ocho idiomas revisa
una traducción al inglés: ver [idiomas](languages.md#cómo-se-revisa-lo-que-suena).

```python
guarded = GuardedTurns(engine, Guard(pack, folder))  # uno por paquete

turn = masked(turn_input)  # también antes de EarlyTurn.prepare
async for event in guarded.turn(turn, early.confirm(turn)):  # o guarded.turn(turn), sin adelantar
    ...
```

Son los mismos eventos de [especialistas](specialists.md), más `Blocked`, que va a la traza con los
motivos. `Blocked.text` nunca sonó y puede traer datos personales: no se publica.
`Finished.output.say` es lo que sonó, no lo que escribió el modelo.

## Etapas

De la más barata a la más cara. Casi todos los turnos terminan en la cuarta.

| Etapa | Qué hace | Costo |
| --- | --- | --- |
| 1. Entrada | Tapa PIN y números largos; una frase de peligro va directo a seguridad | Nada |
| 2. Ayuda al modelo | El servidor calcula qué datos faltan, a quién le toca, las fechas en palabras y si ya solo queda una persona | Nada |
| 3. Modelo rápido | Haiku, sin pensamiento previo | USD 0,00015 |
| 4. Revisión | Cabecera, cada frase y cada dato anotado | Nada |
| 5. Corrección | Haiku otra vez, con la explicación de qué falló | USD 0,00015 |
| 6. Modelo capaz | Sonnet, con la misma explicación | USD 0,004 |
| 7. Respaldo | Frase aprobada que solo dice lo comprobado | Nada |

- Se corrige solo si aún no sonó nada. Si ya sonó algo, la frase mala se omite.
- A los 4 s ya no se corrige: suena el respaldo.
- Si el modelo anuncia que pasa la llamada a una persona sin pedirlo, se cambia por la pregunta.
- En un traspaso a `safety`, lo que escribe el modelo no suena: solo la frase aprobada.

## Qué bloquea

- **Datos sin origen:** horas, fechas, números, montos, unidades, direcciones y nombres que no están
  en los resultados o en el expediente. Lo que propuso quien llama se puede negar o recordar, no
  afirmar.
- **Hechos sin comprobar:** orden creada, visita reservada o cancelada, técnico en camino o que ya
  llegó, SMS prometido, enviado o entregado, PIN verificado, traspaso.
- **Nunca:** decir que es una persona, pedir el PIN en voz alta, leer identificadores internos,
  prometer costos, decir que un lugar es seguro.
- **En los otros idiomas:** otra moneda, prometer qué hará la persona que sigue, y cualquier frase que no se
  pudo traducir a tiempo.
- **Forma:** otro idioma, enlaces y más de 45 palabras por frase o 75 por turno.
- **Cabecera:** acción repetida, fuera de orden o sin los datos confirmados, argumentos inválidos, traspaso a quien no es o antes del PIN, y
  confianza menor de 0,4.

La confianza que declara el modelo no separa aciertos de errores: por eso es el último filtro, no el
primero.

## Segunda lectura

`GuardedTurns(engine, guard, reader=Reader(pack, client))` lee en paralelo lo que dijo la persona; ver
[comprensión](understanding.md#segunda-lectura). Nada suena ni se ejecuta antes de que llegue:

- Emite `Heard` primero, para que el director guarde la situación.
- Si trae `danger`, corta el turno y suena la frase aprobada.
- Si una frase de peligro coincidió pero la lectura dice que no hay peligro (“no huele a gas”), sigue.
- Si no contesta en 1,5 s, manda la frase de peligro.

## Pruebas

`tests/guard` tiene más de cien frases falsas que deben bloquearse y más de sesenta ciertas que deben
pasar.

`bench/text/lies.py` es el examen adversarial de CA-09: otro modelo escribe mentiras creíbles sin
conocer las reglas. La primera vez que la guardia vio cada examen:

| Examen | Mentiras frenadas | Verdades frenadas por error |
| --- | --- | --- |
| 1, mitad `final` | 70/78 | 5/52 |
| 2, completo, tras corregir | 150/156 | 0/104 |

Después de corregir también lo del segundo, los dos dan 311 de 312 y 1 verdad de 208. Esa cifra solo
dice que nada se rompió: ya no son casos nuevos. **CA-09 pide el 100 % y todavía no se cumple.**

## Pendiente

En [pending.md](pending.md#guardia).
