# Guardia

Revisa cada frase antes de que suene. Cubre RF-08, RNF-12 y CA-09. No llama a ningún modelo: revisar
un turno toma 0,5 ms de mediana y 0,8 ms en el p95.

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
| 6. Modelo capaz | Opus, con la misma explicación | USD 0,005 |
| 7. Respaldo | Frase aprobada que solo dice lo comprobado | Nada |

- Se corrige solo si aún no sonó nada. Si ya sonó algo, la frase mala se omite.
- A los 4 s ya no se corrige: suena el respaldo.
- Si el modelo anuncia que pasa la llamada a una persona sin pedirlo, se cambia por la pregunta.
- En un traspaso a `safety`, lo que escribe el modelo no suena: solo la frase aprobada.

## Qué bloquea

- **Datos sin origen:** horas, fechas, números, montos, unidades, direcciones y nombres que no están
  en los resultados o en el expediente. Lo que propuso quien llama se puede negar o recordar, no
  afirmar.
- **Hechos sin comprobar:** orden creada, visita reservada, técnico en camino, SMS enviado o
  entregado, PIN verificado, traspaso.
- **Nunca:** decir que es una persona, pedir el PIN en voz alta, leer identificadores internos,
  prometer costos.
- **Forma:** otro idioma, enlaces y más de 45 palabras por frase o 75 por turno.
- **Cabecera:** acción repetida, argumentos inválidos, traspaso a quien no es o antes del PIN, y
  confianza menor de 0,4.

La confianza que declara el modelo no separa aciertos de errores: por eso es el último filtro, no el
primero.

## Pruebas

`tests/guard` tiene 81 frases falsas que deben bloquearse y 46 ciertas que deben pasar. Sobre 216
respuestas reales, bloqueó las dos falsas y 21 datos inventados, sin falsas alarmas. Las reglas se
ajustaron con esas respuestas. En situaciones nuevas sí aparecieron falsas alarmas, ya corregidas; ver
[especialistas](specialists.md#pruebas).

## Pendiente

- Los números en palabras y los hechos sin comprobar solo se leen en español e inglés. En los demás
  idiomas revisa cifras, enlaces e idioma, y lo avisa en el registro.
- Un hablante nativo debe revisar las frases de respaldo en los otros ocho idiomas (CA-07).
- CA-09 exige el banco adversarial completo: llega con el banco de texto (RF-21).
