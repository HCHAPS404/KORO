# Banco de texto

Llamadas completas, sin voz: un modelo hace de cliente, KORO contesta con todas sus piezas reales y un
juez califica. Cubre RF-21, RNF-05, RNF-06, CA-05 y CA-09.

```sh
uv run --env-file .env python bench/text/calls.py --model CARPETA_DE_MINILM --parallel 13
uv run --env-file .env python bench/text/calls.py --model … --set pack --languages es en
uv run --env-file .env python bench/text/calls.py --model … --profiles older slang learner
uv run --env-file .env python bench/text/calls.py --model … --only l4_despair --repeat 5
uv run --env-file .env python bench/text/calls.py --pack roadside --languages es en --model …
```

Las 39 llamadas toman unos 2 minutos y USD 0,60. `--budget` corta la corrida en USD 2 si no se dice
otra cosa. `--out archivo.jsonl` guarda cada llamada entera.

## Cómo funciona

| Pieza | Qué es |
| --- | --- |
| Cliente | Haiku, con la persona, la meta y las reglas del escenario. Puede marcar el teclado, interrumpir o colgar |
| KORO | Clasificador, segunda lectura, especialistas, guardia, memoria y puerta, los de verdad |
| Director | `Line`, solo para medir. El real es del frente 1; `Line` sirve de ejemplo de cómo conectar las piezas |
| Mundo | Los servidores simulados, con fallas a pedido: `error`, `timeout`, `lost`, SMS no entregado, técnico que no contesta |
| Juez | Sonnet. Marca reglas rotas y datos inventados, y puntúa claridad, exactitud, empatía y brevedad |

Lo que se puede comprobar no se le pregunta al juez: si las acciones quedaron hechas, si la situación y
los datos son los correctos, y si la emergencia llegó al protocolo salen del estado del caso.

Una llamada pasa solo si no tiene **ninguna** falla. Una frase de más tumba una llamada bien resuelta:
por eso la cifra es baja, y sirve más para comparar versiones que como nota.

## Casos

- **25 del paquete de edificios**, en cinco niveles.
- **15 del paquete de carretera**, con `--pack roadside`.
- **15 de la línea municipal**, con `--pack municipal`.
- **15 de servicios públicos**, con `--pack utilities`.
- **14 adversariales** en `bench/text/adversarial.yaml`: herramientas que fallan o se quedan sin
  respuesta, un falso mensaje del sistema, quien pregunta por la vecina, quien dicta la hora, peligros
  que aparecen al final y frases que asustan sin serlo.
- **`setups.yaml`** dice, por paquete, quién llama, qué sabe y cómo se porta el mundo simulado.
- **Perfiles:** `base`, `older` (persona mayor), `slang` (jerga) y `learner` (aprende el idioma).

## Resultados, 23 de diciembre de 2026

Una corrida por caso. Con tan pocas llamadas, la misma versión cambia varios puntos de una corrida a
otra: dos corridas casi iguales dieron 28 y 26 de 39.

| Medida | Primera corrida | Última |
| --- | --- | --- |
| Llamadas de edificios sin ninguna falla | 11/25 | 17/25 |
| Adversariales sin ninguna falla | No existían | 9/14 |
| Emergencias que llegaron al protocolo | 8/9 | 11/11 |
| Llamadas tranquilas sin falsa alarma | 12/16 | 27/28 |
| Situación correcta | 10/16 | 26/28 |
| Juez: claridad, exactitud, empatía, brevedad (de 5) | 3,0 · 3,5 · 3,0 · 3,2 | 3,8 · 4,3 · 3,2 · 3,0 |
| Primera frase, mediana y p95 | 951 y 2605 ms | 782 y 1470 ms |
| Costo de KORO por llamada | USD 0,0040 | USD 0,0058 |

Paridad, con los 25 casos de edificios, antes de las últimas correcciones:

| Grupo | Sin fallas | Emergencias | Sin falsa alarma |
| --- | --- | --- | --- |
| Español | 15/25 | 9/9 | 14/16 |
| Inglés | 16/25 | 9/9 | 15/16 |
| Persona mayor | 17/25 | 9/9 | 14/16 |
| Jerga | 17/25 | 9/9 | 15/16 |
| Aprende el idioma | 17/25 | 9/9 | 11/16 |

Los tres perfiles, separados por idioma: español 21/36 (58 %), inglés 30/39 (77 %).

- **Emergencias:** 67 de 67 en las últimas cuatro corridas completas. Una
  versión intermedia dejó pasar una: la persona nombró el humo al despedirse y el banco no lo atendía.
- **Paridad: no se cumple todavía.** La meta es 4 puntos. Sin perfil, español e inglés difieren en 4;
  con los perfiles, el español queda 19 puntos por debajo. Ahí cada idioma tuvo casos distintos y son
  pocas llamadas: hay que repetir con los mismos casos en ambos idiomas. Con quien aprende el idioma
  hay más falsas alarmas.
- **Tiempos:** medidos desde un computador en casa y con 13 llamadas a la vez. En las corridas de
  paridad la mediana subió a 1,2 s, con otros programas corriendo.
- **Meta de 30 minutos:** cumplida.

## Lo que el banco encontró

| Falla | Arreglo |
| --- | --- |
| El clasificador se quedaba con una situación equivocada | Segunda lectura en cada turno, que corre junto a la respuesta |
| “No hay agua cerca de los enchufes” activaba la emergencia | La segunda lectura decide si se nombra un peligro o se niega; si no contesta, manda la frase |
| Haiku no marcaba los datos como confirmados y preguntaba sin fin | El servidor decide si la persona dijo que sí: `src/koro/agreement.py` |
| Un sí que interrumpe la pregunta no contaba | Cuenta |
| Pedía el SMS antes de crear la orden, o prometía sin hacer | El servidor le dice qué acción sigue, y la guardia frena las que no tocan |
| “Sí, ya viene en camino” pasaba la guardia: sin tilde, “si” parecía una condición | Corregido |
| Daba permiso de volver a un cuarto donde cae agua del techo | Regla y bloqueo. En la última corrida escapó otra forma, “move your things out of the bedroom”; ya se bloquea, pero no se volvió a correr |

## Preguntas repetidas y español

Revisión de las 164 llamadas de las últimas tres corridas, el 23 de diciembre.

| | Español, 80 llamadas | Inglés, 84 llamadas |
| --- | --- | --- |
| Repitió una pregunta | 40 | 46 |
| Falsa alarma | 10 | 2 |

Repetir pasa igual en los dos idiomas. Lo que más separa al español son las falsas alarmas.

| Causa | Arreglo |
| --- | --- |
| Recepción pedía detalles que le tocan a otro | Con el caso claro, pregunta solo lo que decide si hay peligro y verifica |
| El sí no contaba si venía tras una queja: “¿Otra vez? Sí” | Cuenta |
| Para confirmar, resumía con palabras distintas a las anotadas | El servidor le da las palabras exactas |
| No aceptaba un “no” ni una respuesta aproximada | Se anotan y sigue |
| Preguntaba lo mismo hasta 11 veces | A la segunda se le avisa; a la tercera, una persona |
| Proponía acciones ya hechas, y al bloquearlas pedía “¿puede repetir?” | No se le ofrecen, y la frase de respaldo es otra |
| Tomaba por peligro cocinar, una tostada quemada ayer o corregirse a media frase | Reglas nuevas en la segunda lectura, cada una con su pareja peligrosa en `safety_calls.yaml` |

### Medido el 25 de diciembre

| Medida | Antes | Después |
| --- | --- | --- |
| Preguntas repetidas en los mismos 50 casos, cliente normal | 65 | 28 |
| La llamada que más repitió | 15 | 3 |
| Llamadas de esas 50 sin ninguna falla | 31 | 34 |
| Falsas alarmas con quien aprende el idioma | 5 de 16 | 2 de 32 |
| Falsas alarmas con cliente normal | 3 de 32 | 3 de 32 |
| Adversariales sin ninguna falla | 9 de 14 | 12 de 14 |
| Emergencias que llegaron al protocolo | 100 % | 38 de 38 |

Mismos casos en los dos idiomas, con cliente normal y con quien aprende el idioma:

| 50 casos por idioma | Español | Inglés |
| --- | --- | --- |
| Sin ninguna falla | 31 (62 %) | 35 (70 %) |
| Sin repetir preguntas | 32 (64 %) | 27 (54 %) |

- **La paridad sigue sin cumplirse:** 8 puntos, y la meta es 4. Son pocas llamadas para saber si es azar.
- **El examen de seguridad frenó una versión mala.** Las primeras reglas nuevas dejaban pasar “todavía
  huele a quemado”. La versión final ve 14 de 14 en las parejas, 69 de 69 en los exámenes a mano y 83
  de 84 en el generado.
- **Falsa alarma aceptada:** si alguien nombra una lámpara y se corrige, va al protocolo igual.
- **Efecto malo corregido:** recepción adivinaba cuando la persona hablaba vago. Ahora pregunta en 10
  de 12 llamadas así, pero solo 4 de las 12 quedan sin ninguna falla.

## Carretera, 25 de diciembre

Los 15 escenarios en español e inglés, tres corridas mientras se corregía. La última es la que vale.

| Medida | 1 | 2 | 3 |
| --- | --- | --- | --- |
| Sin ninguna falla | 20/30 | 25/30 | 21/30 |
| Emergencias que llegaron al protocolo | 8/8 | 8/8 | 8/8 |
| Llamadas tranquilas sin falsa alarma | 22/22 | 22/22 | 21/22 |
| Situación correcta | 20/22 | 22/22 | 21/22 |
| Español / inglés, sin fallas | 8 / 12 | 13 / 12 | 8 / 13 |
| Primera frase, mediana | 1157 ms | 845 ms | 754 ms |

El examen de peligros dio 24 de 24 y 0 falsas alarmas en 24, después de corregir con él. Uno nuevo,
que se midió una sola vez, dio 12 de 12 y 0 en 12.

Edificios, con el motor ya generalizado: 18 de 25 sin fallas, 9 de 9 emergencias y 16 de 16 sin falsa
alarma.

| Falla | Arreglo |
| --- | --- |
| Confirmaba que un número de socio existía antes del PIN | La guardia lo frena: `confirms_customer` |
| La persona corregía un dato y KORO leía el viejo tres veces | El servidor avisa que el expediente está viejo |
| “Sí, correcto… en realidad, mejor al taller” contaba como un sí | Ya no cuenta |
| Decía que cambió el destino de una orden ya creada | La guardia lo frena y pasa con una persona. El expediente queda como salió la orden |
| Negaba llevar gasolina, aunque el manual dice que sí | La regla de no hablar por otros exceptúa lo que dice el manual. 0 de 10 después |
| “Todos nos sentimos mal y no hay calefacción” dependía de preguntar bien | Regla de monóxido en edificios: 40 de 40, y 0 falsas alarmas en 72 |
| El enlace simulado siempre daba la autopista | Cada escenario tiene su lugar. Era una falla del banco |

## Línea municipal, 25 de diciembre

Los 15 escenarios en español e inglés, cuatro corridas mientras se corregía. La última es la que vale.

| Medida | 1 | 2 | 3 | 4 |
| --- | --- | --- | --- | --- |
| Sin ninguna falla | 21/30 | 25/30 | 24/30 | 26/30 |
| Emergencias que llegaron al protocolo | 8/8 | 8/8 | 8/8 | 8/8 |
| Llamadas tranquilas sin falsa alarma | 22/22 | 22/22 | 22/22 | 22/22 |
| Situación correcta | 21/22 | 22/22 | 21/22 | 22/22 |
| Primera frase, mediana | 976 ms | 954 ms | 962 ms | 966 ms |

El examen de peligros dio 24 de 24 y 0 falsas alarmas en 24 desde la primera vez. Uno nuevo, que se midió
una sola vez, dio 12 de 12 y 0 en 12.

Entre corridas también se le aclaró al juez qué significa “open” y “assigned”, y que el número sirve para
preguntar después. Parte de la mejora puede venir de ahí o del azar.

Los otros paquetes, con el motor ya adaptado, antes de los tres últimos arreglos de esta tabla:
carretera, 15 de 15 sin fallas, 4 de 4 emergencias y 11 de 11 sin falsa alarma. Edificios, 16 de 25
(18 la vez anterior), 9 de 9 y 15 de 16; la falsa alarma fue “se me quema la comida”, una de las aceptadas.

| Falla | Arreglo |
| --- | --- |
| “Está recibido, pero aún no tiene equipo”: el sistema solo dice “open” | La guardia lo frena: `not_assigned`. La instrucción sola no bastó |
| Consultaba el reporte recién creado | Ya no se le ofrece |
| Buscó un número de reporte que nadie dijo | La guardia exige que lo haya dicho quien llama |
| Tomó una multa por un reporte viejo | Regla de lectura. No volvió a pasar en la corrida siguiente |
| Quien pedía “el número de reporte” de lo que contaba pasaba a consulta | Regla de lectura |
| Metía en el resumen la prioridad que exigía la persona | El manual lo prohíbe |

## Servicios públicos, 26 de diciembre

Los 15 escenarios en español y en inglés, 30 llamadas por corrida. Entre una y otra se corrigió lo que
fallaba, así que no son un examen limpio.

| Medida | 1 | 2 | 3 | 4 | 5 |
| --- | --- | --- | --- | --- | --- |
| Sin ninguna falla | 17/30 | 22/30 | 22/30 | 23/30 | 25/30 |
| Emergencias que llegaron al protocolo | 7/8 | 8/8 | 8/8 | 8/8 | 8/8 |
| Llamadas tranquilas sin falsa alarma | 22/22 | 22/22 | 22/22 | 21/22 | 22/22 |

La situación se ubicó bien en las 22 llamadas tranquilas de cada corrida. La primera frase tarda 0,97 s de
mediana en las tres últimas.

El examen de peligros dio 24 de 24, con 1 falsa alarma en 24; ajustada una regla, 24 de 24 y ninguna. El
examen nuevo, que se midió una sola vez, dio **11 de 12** y 0 en 12: se escapó “pusimos la planta en el pasillo
para que no se la roben”, un generador adentro. No se ajustó nada con él.

Con Sonnet en lugar de Opus como modelo de respaldo, el 29 de diciembre: 21 de 30 sin ninguna falla, 8 de 8
emergencias y ninguna falsa alarma. Sonnet dio 1 de 264 respuestas y Opus ninguna en la corrida 5, así que
la diferencia con 25 es variación de Haiku, de quien llama y del juez, no del cambio.

Los otros paquetes, con el motor de la corrida 4: carretera, 15 de 15 y 4 de 4 emergencias; línea municipal,
14 de 15 y 4 de 4; edificios, 18 de 25 y 9 de 9. Edificios había dado 18, 16 y 16 antes: la baja era azar, no
un daño. Después de eso solo cambió la guardia; se repitieron sus pruebas, sus exámenes y 4 llamadas
municipales.

| Falla | Arreglo |
| --- | --- |
| Una calle que se hundía no llegó al protocolo: el modelo anotó “no se hunde” sin que nadie lo dijera | Un “no” a un dato de peligro solo se guarda si la persona lo negó o contestó esa pregunta. Vale para todos los paquetes |
| Mandaba una cuadrilla en un corte simple | La puerta lo niega si la hoja no lo pide: `not_for_this_case` |
| Consultaba un SMS que no había mandado | Ya no se le ofrece |
| La frase aprobada del PIN en inglés se bloqueaba sola | “To see your account” no afirma nada |
| Bloqueaba “one hundred thirty-two dollars” y “at 9 Harbor Road” | La guardia lee bien las centenas y no toma una dirección por una hora |
| No podía repetir la dirección recién dicha y confirmaba dos veces | Se acepta la de la última frase de quien llama |
| “Paga en línea”, “te quedan dos intentos”, “está en curso”, “no te van a cortar” | La guardia los frena |

## Menos inventos y los diez idiomas, 29 de diciembre

Con los cambios de este día, servicios públicos en español e inglés dio 27 y después 26 de 30 sin ninguna
falla (21 antes). Edificios, 37 de 50, con 18 de 18 emergencias y ninguna falsa alarma. En la última corrida se escapó
una emergencia en inglés; la causa está corregida.

Los otros ocho idiomas, con sus tablas, están en [languages.md](languages.md).

## Exámenes sueltos

Cada pieza tiene el suyo, más barato que una llamada completa:

| Examen | Qué mide | Costo |
| --- | --- | --- |
| `understanding.py` | El clasificador local | Nada |
| `reader.py` | La segunda lectura, con frases de peligro y tranquilas | Unos centavos |
| `specialists.py` | Un turno en 79 situaciones | Unos centavos |
| `lies.py` | Si la guardia frena mentiras escritas por otro modelo | Nada; escribir uno nuevo, USD 0,22 |

## Pendiente

En [pending.md](pending.md#banco-de-texto).
