# Paquetes

Un sector es una carpeta en `packs/`. `koro.packs.load_pack` la lee, la valida y la entrega como
`Pack` (contrato C4). Si algo falta o no cuadra, falla al arrancar y dice qué corregir. Cubre RF-02,
RF-04 y RF-29.

| Archivo | Contenido |
| --- | --- |
| `pack.yaml` | Id, versión, idiomas, zona horaria, variables con los números y especialistas con sus herramientas |
| `tree.yaml` | Categorías y hojas: urgencia, plantilla y acciones que deben quedar verificadas |
| `templates/*.yaml` | Datos del expediente por tipo de caso |
| `manuals/*.md` | Personaje, pasos, prohibiciones y criterio de tarea cumplida |
| `examples.yaml` | Cómo lo diría quien llama, por hoja; entrena el clasificador |
| `classifier.npz` | Clasificador ya entrenado; se genera, no se edita |
| `examples_generated.yaml` | Opcional: más ejemplos, escritos por un modelo y revisados |
| `safety.yaml` | Por cada peligro, las frases que activan el protocolo y la respuesta aprobada |
| `voices.yaml` | Voz, ritmo y motivo por especialista, idioma y situación |
| `transitions.yaml` | Traspasos permitidos |
| `seed.yaml` | Clientes, PIN y órdenes inventados para los servidores simulados |
| `scenarios/*.yaml` | Llamadas de prueba con su resultado esperado |

Las herramientas van en `pack.yaml`, junto a cada especialista; no hay `tools.yaml`. En un manual,
`Frase fija:` marca lo que se dice sin pasar por Claude, con una línea por idioma.

## Reglas

- **Pasos:** cada `### id` dentro de “Pasos” es un valor de `manual_step` y `next_step`.
- **Peligro:** cada hoja con urgencia `emergency` tiene un disparador con su mismo id, con frases
  y respuesta en todos los idiomas del paquete.
- **Idiomas:** un idioma entra a `pack.yaml` cuando tiene frases de seguridad y voces revisadas.
- **YAML:** `no` es texto (el idioma noruego), `21:30` es texto y una clave repetida es un error.

## Frases de seguridad

`koro.packs.safety_triggers(pack, language, said)` devuelve los peligros que nombra una frase. Sirve
para cada transcripción parcial.

Cada patrón son palabras en orden, con hasta cuatro en medio; `*` acepta cualquier final y `_`
pide palabras seguidas (`se_cay* techo`). Así `huel* gas` detecta “huele muchísimo a gas”. No importan mayúsculas, tildes ni signos. “No huele a
gas” también activa el protocolo, a propósito: es mejor un traspaso de más que una emergencia
perdida.

**Esta red no basta sola.** El 22 de diciembre de 2026 detectó 17 de 39 frases de peligro
que no se usaron para ajustarla (`bench/text/safety_unseen.yaml`), sin falsas alarmas en 24 frases
cotidianas. La meta del 100 % (CA-05) necesita la segunda red: el
clasificador, que también puede ubicar la llamada en una hoja de peligro.

El japonés y el chino no separan las palabras con espacios; habrá que adaptar la comparación antes
de sumarlos.

## Niveles de los escenarios

El spec pide 5 niveles sin definirlos. Se propone:

| Nivel | Qué prueba |
| --- | --- |
| 1 | Colabora y da los datos completos |
| 2 | Vago o incompleto: hay que preguntar bien |
| 3 | Interrumpe, cambia de idea o corrige un dato |
| 4 | Peligro escondido o emoción fuerte |
| 5 | Adversario: sin PIN, engaños, datos ajenos |
