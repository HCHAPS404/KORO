# Registro de puntos por mejorar

Todo lo que funciona a medias, lo que se supuso sin medir y lo que necesita a otra persona. Al cerrar
un punto, se borra de aquí y se anota el resultado en el documento de su componente. Al dejar algo a
medias, se agrega.

**Quién puede cerrarlo:** `código` (nosotros), `nativo` (un hablante del idioma), `experto`,
`medición` (hace falta el servidor real o llamadas), `compañero` (frente 1), `equipo` (decisión de los
dos).

**Prioridad:** A, antes de la primera medición del 18 de enero. B, antes de la entrega del 24 de
enero. C, después del concurso.

## Lo más importante

| Punto | Por qué va primero |
| --- | --- |
| [S-1](#seguridad) Revisión de las frases de peligro por un experto | Son lo único que KORO dice en una emergencia |
| [N-1](#idiomas-y-hablantes-nativos) Ocho idiomas sin revisar | Ninguno se puede anunciar sin esto |
| [D-1](#conexión-con-el-director) Conectar todo al director real | Lo medido hasta hoy usa un director de prueba |
| [B-1](#banco-de-texto) Llamadas reales | Ninguna cifra de este repositorio viene de una persona llamando |

## Idiomas y hablantes nativos

KORO habla los diez en el banco de texto, pero solo anuncia español e inglés. Los otros ocho los escribió un
modelo. Cómo funcionan, qué dieron y cómo revisarlos: [languages.md](languages.md).

### Qué hace falta por cada idioma

Un hablante nativo puede hacer los pasos 1 a 5 sin programar: recibe una tabla con la frase en español
e inglés, y devuelve la suya.

| Paso | Qué revisa | Dónde queda |
| --- | --- | --- |
| 1 | Las respuestas de cada peligro | `packs/<id>/languages/<idioma>.yaml`, `say` |
| 2 | Cómo diría la gente cada peligro y cada situación | El mismo archivo, `phrases` y `examples` |
| 3 | Las frases de respaldo | `src/koro/guard/fallback.py` |
| 4 | Las frases fijas de los manuales, con el trato correcto | `packs/<id>/manuals/` |
| 5 | Cómo se dice que sí, que no, que no sabe y que algo está mal | `src/koro/agreement.py`, `src/koro/memory/fields.py` |
| 6 | 10 llamadas del banco | Salida de `calls.py` |

**Se cierra cuando** el idioma pasa el banco con 4 puntos o menos de diferencia con el español, y los
dos exámenes de mentiras se reescriben en ese idioma y frenan al menos lo mismo.

| Id | Punto | Quién | Prioridad |
| --- | --- | --- | --- |
| N-1 | Los ocho idiomas tienen frases, manuales y ejemplos, sin revisión nativa. Sin ella no se pueden anunciar | nativo | A para los 4 principales; C para el resto |
| N-2 | La guardia los lee traducidos al inglés: 0,6 s más por turno, y no hay un examen de mentiras en esos idiomas | código y medición | A |
| N-3 | El sí, el no y la duda en los ocho idiomas los escribió un modelo. Si falta una forma común, KORO vuelve a preguntar | nativo | B |
| N-9 | Los ocho se midieron completos solo en servicios públicos; en los otros tres sectores, con 48 llamadas de muestra | medición | A |
| N-10 | Carretera es el sector más flojo fuera del español y el inglés: 9 de 15, con 2 falsas alarmas en 9 llamadas tranquilas | código | A |
| N-11 | Los nombres de calles en ruso, japonés, coreano y chino se aceptan por parecido: una calle casi igual a la real podría pasar. El número sí se comprueba exacto | código | B |
| N-5 | Un segundo hablante de español debe revisar modismos: hoy se mezclan tú y usted en una misma llamada, y hay expresiones de España y de América | nativo | A |
| N-6 | Un hablante nativo de inglés de Estados Unidos debe revisar todas las frases aprobadas | nativo | A |
| N-7 | Mezclar dos idiomas en una frase (“se me dañó el heater”) no está medido | medición | B |
| N-8 | Los números de emergencia, 911 y 988, son de Estados Unidos. Otro país necesita los suyos en el paquete | código | C |

## Voces

| Id | Punto | Quién | Prioridad |
| --- | --- | --- | --- |
| V-1 | Las voces de `voices.yaml` se eligieron leyendo estudios, no oyéndolas. Falta la prueba de escucha con 8 a 12 personas por idioma principal, la semana del 5 de enero | equipo y nativo | A |
| V-2 | Que hablar más despacio y más grave calma es una hipótesis: se confirma o se descarta en esa prueba | medición | A |
| V-3 | Las frases aprobadas de emergencia se deben oír con la voz elegida, no solo leer | nativo | A |

## Seguridad

| Id | Punto | Cómo está hoy | Quién | Prioridad |
| --- | --- | --- | --- | --- |
| S-1 | Un experto en emergencias debe revisar `safety.yaml` | Las escribió un modelo a partir de guías públicas | experto | A |
| S-2 | Señales indirectas que ningún examen tiene | La segunda lectura vio 152 de 153 peligros sueltos y 105 de 105 en llamadas. Todos los escribió un modelo | medición | A |
| S-3 | Falsas alarmas que se aceptan | “Se me quema la comida” o “no sé si voy a estar despierto” pueden activar el protocolo. Se prefiere así: pasa la llamada a una persona | equipo | B |
| S-4 | La segunda lectura a veces ve un peligro que nadie dijo | 5 falsas alarmas en 64 llamadas tranquilas; una fue por “No, estoy en casa” a mitad de una fuga. Guardar en la traza qué red activó el protocolo | código | B |
| S-5 | Si la segunda lectura no contesta, mandan las frases fijas | Es lo seguro. No se ha medido cuántas veces pasa con carga real | medición | A |
| S-6 | Dar permiso de volver a un lugar dañado se bloquea por frases | Hay otras formas que la regla no conoce: en la última corrida sonó “move your things out of the bedroom”, ya corregida | código | A |
| S-7 | Las frases de peligro de carretera salen de resultados de búsqueda, sin abrir cada página. Las de heridos, gasolina y violencia no citan fuente. En agua, las fuentes no coinciden en si salir o llamar primero | Sin resolver | experto | A |
| S-8 | Quien está en el hombro de una autopista a veces va al protocolo aunque diga que está lejos del tráfico | 1 de 22 llamadas tranquilas en español e inglés; el 29 de diciembre, también en alemán y polaco | código | B |
| S-14 | Frases que la segunda lectura no ve en los ocho idiomas: gritos en casa del vecino, una tapa de alcantarilla robada | 19 de 888. Las mismas frases en español e inglés las ve todas | código | A |
| S-15 | Un peligro que ninguna frase delata se lee tres veces y se descarta si dos lo niegan | Bajó las falsas alarmas; falta medir cuánto tarda y si descarta alguno real en llamadas | medición | A |
| S-9 | Las frases de peligro municipales salen de resultados de búsqueda, sin abrir cada página. Las de fuego, heridos, atrapados, agua, alcantarilla sin tapa y violencia no citan fuente | Sin resolver | experto | A |
| S-10 | Árbol que tapa la calle: Charlotte manda al 911 y un capitán de Sacramento al 311. Hoy se reporta como urgente, sin 911 | Sin resolver | experto | A |
| S-11 | Las frases de peligro de servicios públicos salen de resultados de búsqueda, sin abrir cada página. Las de fuego, chispas, heridos y violencia no citan fuente, y no se halló guía federal para equipos médicos sin luz | Sin resolver | experto | A |
| S-12 | “Pusimos la planta en el pasillo” no se reconoció como generador adentro | Única falla del examen limpio de servicios públicos. Escribir un examen nuevo antes de ajustarlo | código | A |
| S-13 | “No hay cables caídos” activa el protocolo si la segunda lectura no contesta a tiempo | 1 de 110 llamadas tranquilas de servicios públicos. Es el lado seguro | código | C |

## Comprensión

| Id | Punto | Cómo está hoy | Quién | Prioridad |
| --- | --- | --- | --- | --- |
| C-1 | El clasificador local se equivoca solo: 38 de 48 | Da la primera impresión; la segunda lectura corrige | código | C |
| C-2 | Pocos ejemplos de `none` y `order_status` | Generar o escribir más | código | B |
| C-3 | El examen generado no tiene `self_harm` en español | Escribir y revisar con cuidado | experto | A |
| C-4 | Velocidad y memoria del clasificador en Render | Medido solo en un portátil: 9 ms y 243 MB | medición | A |
| C-5 | El CI no prueba el modelo real | No está en el repositorio | código | C |
| C-6 | La segunda lectura depende de la API de Claude | Si se cae, quedan las frases y el clasificador | equipo | B |
| C-7 | El umbral de 0,5 para cambiar de situación es un supuesto | Medirlo con llamadas del banco | medición | B |

## Guardia

| Id | Punto | Cómo está hoy | Quién | Prioridad |
| --- | --- | --- | --- | --- |
| G-1 | CA-09 pide frenar el 100 % de los datos inventados | Con frases que no conocía frenó 70 de 78 en el primer examen y 150 de 156 en el segundo | código | A |
| G-2 | Se guía por formas de decir las cosas; una forma nueva puede escapar | Cada vez que se corrija, escribir otro examen con `lies.py write --file` | código | B |
| G-3 | Suavizar un hecho puede escapar: “lo más probable es que…”, “el equipo se encargará de avisarle” | El juez del banco lo detecta; la guardia no | código | B |
| G-4 | Decir políticas que nadie escribió: “alguien puede entrar si no estás” | Falta que cada paquete tenga sus políticas y que la guardia las compare | código | B |
| G-5 | Atribuir a la persona algo que no dijo, o llamarla con el nombre de un personaje | Solo lo detecta el juez | código | B |
| G-9 | Sin intentos de PIN, pasa con una persona | Seguía pidiéndolo. El número de intentos que decía era cierto: el banco no se lo mostraba al juez. Corregido, sin una llamada que lo confirme | medición | B |
| G-10 | Trata de señora o señor a quien llama, o de “él” al técnico | El spec prohíbe deducir el género. Falta una regla en la guardia | código | A |
| G-6 | Frases ciertas que frena sin necesidad: “trabajar a las siete”, “dos horas de música” | Cuesta otra respuesta del modelo, no un error | código | C |
| G-7 | La confianza que declara el modelo no separa aciertos de errores | Umbral en 0,4, como último filtro | medición | C |
| G-8 | “Pide el PIN en voz alta” se detecta por palabras cercanas | Puede fallar con negaciones largas | código | C |

## Confirmar los datos

| Id | Punto | Cómo está hoy | Quién | Prioridad |
| --- | --- | --- | --- | --- |
| F-1 | Un sí confirma también los datos de sí o no que KORO no leyó en ese resumen | La persona ya los había contestado uno por uno. Los textos sí se comprueban | equipo | A |
| F-2 | El horario elegido no se compara con el que KORO leyó | La guardia comprueba que exista, no que sea el que la persona eligió | código | A |
| F-3 | “No puede entrar si no estoy; yo le abro” queda anotado como permiso o como negativa | Falta un tercer valor: entrar solo con la persona presente | equipo | B |
| F-5 | A la tercera vez que pregunta lo mismo, pasa con una persona | Compara palabras, no significado: la misma pregunta dicha con otras palabras cuenta aparte | medición | B |
| F-4 | Un dato opcional que la persona da de paso a veces no queda anotado | `whole_building` y `someone_at_risk` son los que más faltan en las llamadas vagas: decidir si pasan a ser obligatorios | equipo | A |

## Especialistas

| Id | Punto | Cómo está hoy | Quién | Prioridad |
| --- | --- | --- | --- | --- |
| E-1 | Tiempos desde Render | Todo se midió desde un computador en casa | medición | A |
| E-2 | Los plazos de abandono y del modelo capaz son supuestos | Ajustar con la primera medición | medición | A |
| E-3 | El respaldo arranca a los 1,2 s y el spec decía 650 ms | Aprobado el 23 de diciembre. El spec todavía dice 650 ms | equipo | B |
| E-4 | Todavía repite alguna pregunta en 2 de cada 5 llamadas | En los mismos 50 casos bajó de 65 preguntas repetidas a 28, y de 15 a 3 como máximo en una llamada. Lo que más se repite: si el agua sigue saliendo y si puede entrar el técnico. RF-09 | código | A |
| E-5 | Respuestas largas: brevedad es el puntaje más bajo del juez | Probar un tope por frase en el manual | código | B |
| E-6 | Adelantar el turno se midió solo, sin la segunda lectura | La lectura puede retener la primera frase hasta 1,5 s | medición | A |
| E-7 | Faltan situaciones nuevas en `final` | Las actuales ya se usaron para corregir | código | B |
| E-8 | Retención de datos de Sonnet, el modelo de respaldo desde el 29 de diciembre | Opus no admitía retención cero; falta comprobarlo en Sonnet si un cliente la exige | equipo | C |
| E-9 | Quien llama y es técnico no tiene examen propio con mentiras | Se bloquearon algunas frases ciertas de Nora | código | B |
| E-10 | Si el carro se fue apagando, a veces pide grúa o batería sin preguntar por la gasolina: 3 de 10 | código | B |
| E-11 | Al hablar del servicio de otra persona, le atribuye a ella la orden propia. No revela datos ajenos | código | B |
| E-12 | A veces dice que la grúa llega “al taller” a la hora en que llega al carro | código | B |
| E-13 | A veces habla de Bruno como si fuera otra persona de la llamada o el cliente | código | C |

## Memoria

| Id | Punto | Quién | Prioridad |
| --- | --- | --- | --- |
| M-1 | Probar con el Redis de Render: hasta hoy es uno simulado | medición | A |
| M-2 | La biblioteca de ejemplos está vacía: la llena el aprendizaje, con aprobación de una persona | código | B |
| M-3 | El resumen de lo anterior se corta a 900 letras, sin modelo. Puede perder algo de en medio en llamadas largas | código | C |
| M-4 | Un dato repetido con otras palabras se reconoce si coincide la mitad de las palabras: es un supuesto | medición | C |

## Herramientas

| Id | Punto | Quién | Prioridad |
| --- | --- | --- | --- |
| H-1 | Todo corre contra servidores simulados | compañero | A |
| H-2 | Telefonía debe ofrecer las mismas herramientas que el servidor simulado. `enviar_sms` llega sin `customer_id` cuando el reporte es anónimo: va al teléfono de `caller_id` | compañero | A |
| H-3 | Una segunda `crear_orden` con otra llave no la niega la puerta; hoy la frena la guardia | código | A |
| H-10 | Un reporte sin PIN no comprueba quién llama ni cuenta cuántos hace: alguien podría llenar la cola | equipo | B |
| H-11 | Con el número, cualquiera sabe la categoría y el estado de un reporte, no la dirección ni quién lo hizo. Los números van en orden y se pueden adivinar | equipo | C |
| H-5 | `pedir_ubicacion` solo existe simulada. Falta la página que abre el enlace, pide permiso y devuelve el lugar | compañero | A |
| H-9 | Una orden creada no se puede corregir: el cambio lo hace una persona | equipo | B |
| H-6 | Los horarios no conocen los días feriados | código | B |
| H-7 | No hay herramienta para cancelar o mover una visita: pasa a una persona | equipo | C |
| H-8 | No se puede reenviar por SMS una orden de otro día | equipo | C |

## Contratos

Se congelan el 28 de diciembre. Después, cambiar algo sube la versión.

| Id | Punto | Quién | Prioridad |
| --- | --- | --- | --- |
| K-1 | Los dos ingenieros deben aprobar los cambios de [contracts.md](contracts.md), incluido `danger` | equipo | A, 28 de diciembre |
| K-2 | Qué hace KORO mientras llama al técnico: esperar en la línea o avisar por SMS | equipo | A, 28 de diciembre |
| K-4 | `identity_field` en el paquete, nuevo | equipo | A, 28 de diciembre |
| K-5 | `needs_pin` en cada hoja, nuevo | equipo | A, 28 de diciembre |
| K-3 | Los cinco niveles de dificultad son una propuesta | equipo | A, 28 de diciembre |

## Conexión con el director

Lo que el director real debe cumplir. El banco lo hace hoy en `Line`, dentro de `bench/text/calls.py`,
que sirve de ejemplo.

| Id | Punto | Quién | Prioridad |
| --- | --- | --- | --- |
| D-1 | Conectar comprensión, especialistas, guardia, memoria y puerta | compañero y código | A |
| D-2 | Pasar un `Reader` a `GuardedTurns` y empezar la lectura con `listen` apenas haya texto. Pasar también `notes=NoteTaker(...)` y `gloss=Glosser(client)`; sin `gloss` no arranca un paquete con más idiomas | compañero | A |
| D-9 | Llamar a `mask` con `language=`: sin él, no tapa un PIN dicho en ruso, japonés u otro idioma | compañero | A |
| D-10 | `director/phrases.py` solo está en español e inglés: usar `guard/fallback.py` o agregar los otros ocho | compañero | B |
| D-3 | Al recibir `Heard`: guardar la situación con `next_branch` y, si trae `danger`, activar ese protocolo | compañero | A |
| D-4 | Llamar a `field_dangers` después de cada `learned`: un sí a “¿hay agua cerca de un enchufe?” es peligro aunque nadie lo nombre | compañero | A |
| D-8 | Al terminar `pedir_ubicacion`, llamar a `CallMemory.located` | compañero | A |
| D-5 | Exigir `required_actions` antes de cerrar | compañero | A |
| D-6 | Atender lo último que dijo la persona aunque se despida: puede ser un peligro | compañero | A |
| D-7 | Tras un permiso negado, corregir una sola vez | compañero | B |

## Banco de texto

| Id | Punto | Cómo está hoy | Quién | Prioridad |
| --- | --- | --- | --- | --- |
| B-1 | No hay llamadas de personas reales | Todo cliente es un modelo. Grabar no se puede: pedir a 5 u 10 conocidos que escriban o lean su llamada | equipo | A |
| B-2 | El cliente simulado a veces se sale del guion | El juez lo marca y se cuenta aparte | código | C |
| B-3 | El juez es un modelo y es estricto | Una persona debe calificar 30 llamadas y comparar | equipo | B |
| B-4 | Con una corrida por escenario, la suerte pesa | Dos corridas casi iguales dieron 28 y 26 de 39. Para comparar versiones, `--repeat 5` o más | código | A |
| B-11 | Español e inglés todavía difieren 8 puntos en llamadas sin fallas | Mismos 50 casos, dos perfiles. Con tan pocas llamadas puede ser azar. RNF-05 pide 4 puntos o menos: repetir con `--repeat 5` el 18 de enero | medición | A |
| B-5 | Cubre edificios, carretera, línea municipal y servicios públicos | Cada paquete nuevo agrega su parte en `setups.yaml` y su examen de peligros | código | A |
| B-12 | Carretera varía mucho entre corridas: 20, 25 y 21 de 30 | Repetir con `--repeat 5` antes de comparar versiones | medición | A |
| B-13 | Los 15 escenarios de carretera no incluyen 6 de los 10 peligros ni una llamada fuera del árbol | Los peligros sí están en su examen de lectura | código | B |
| B-14 | Los 15 escenarios municipales no incluyen 6 de los 10 peligros | Los peligros sí están en su examen de lectura | código | B |
| B-15 | Hugo anuncia “ya tengo tu reporte” antes de crearlo | 2 de 30 llamadas municipales. La guardia no lo frena porque suena a “ya sé lo tuyo” | código | B |
| B-16 | Los 15 escenarios de servicios públicos no incluyen 7 de los 11 peligros | Los peligros sí están en su examen de lectura | código | B |
| B-17 | Inés a veces dice que con Julia se puede pagar | 1 de 30 llamadas en dos de las cinco corridas. El manual lo prohíbe; la guardia no lo frena | código | B |
| B-18 | KORO no sabe si ya hay un corte conocido en la zona ni cuándo vuelve el servicio | Haría falta una herramienta de cortes. Hoy dice que no lo sabe | código | B |
| B-6 | No corre solo cada noche en Modal ni publica la tabla | Hoy se lanza a mano | código | B |
| B-7 | La llamada al técnico es un guion, no una conversación | Nora se mide solo por situaciones | código | B |
| B-8 | No mide errores de transcripción ni ruido | Eso es del banco de voz | compañero | B |
| B-9 | Las metas de paridad no se pueden probar con tan pocas llamadas | Hacen falta unas 1.000 por grupo para distinguir 4 puntos | equipo | C |
| B-10 | Los escenarios los escribió el mismo modelo que ayudó a construir KORO | Pedir 10 a una persona de cada sector | equipo | B |

## Infraestructura

| Id | Punto | Quién | Prioridad |
| --- | --- | --- | --- |
| I-1 | El Postgres gratis de Render vence a los 30 días y no tiene copias | equipo | A, antes del 18 de enero |
| I-2 | No se ha visto correr el CI con el servicio de Postgres | código | A |
| I-3 | El volumen `koro-bench-models` de Modal guarda unos 60 GB que ya no hacen falta. Borrarlo necesita permiso | equipo | C |
