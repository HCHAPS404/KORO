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
| `reading.md` | Lo que en este sector es o no es peligro; lo lee la segunda lectura |
| `languages/<idioma>.yaml` | Lo que suma cada idioma que no es español ni inglés, y qué nativo lo revisó: ver [idiomas](languages.md) |
| `voices.yaml` | Voz, ritmo y motivo por especialista, idioma y situación |
| `transitions.yaml` | Traspasos permitidos |
| `seed.yaml` | Clientes, PIN y órdenes inventados para los servidores simulados |
| `scenarios/*.yaml` | Llamadas de prueba con su resultado esperado |

Las herramientas van en `pack.yaml`, junto a cada especialista; no hay `tools.yaml`. En un manual,
`Frase fija:` marca lo que se dice sin pasar por Claude, con una línea por idioma.

## Paquetes escritos

| | Edificios | Carretera | Línea municipal | Servicios públicos |
| --- | --- | --- | --- | --- |
| Nivel | Profundo, 25 escenarios | Estándar, 15 escenarios | Estándar, 15 escenarios | Estándar, 15 escenarios |
| Quien llama se identifica con | Unidad y PIN | Número de socio y PIN | Nada: reportar es anónimo | Cuenta y PIN, solo para facturas y cortes por pago |
| Voces | Sol, Marco, Lía, Nora | Bruno, Elena, Iris | Vera, Hugo | Inés, Tomás, Julia |
| Situaciones | 11 y 9 peligros | 8 y 10 peligros | 6 y 10 peligros | 6 y 11 peligros |
| Listo cuando | Orden, técnico y SMS | Ubicación, orden, conductor con hora y SMS | Reporte y SMS con su número | Reporte, SMS y cuadrilla si es una fuga; o la cuenta leída |

## Casos sin PIN

`needs_pin: false` en una hoja de `tree.yaml` deja que cualquiera la pida. Va por hoja y no por paquete:
en servicios públicos, un corte lo reporta cualquiera y un cobro no. Si se omite, la hoja pide PIN.

- Recepción pasa el caso sin buscar la cuenta. La pregunta que decide si hay peligro sigue antes.
- Mientras no se sepa la situación, basta con que una hoja del paquete pida PIN para exigirlo.
- Lo verifica recepción antes de pasar la llamada, o el especialista que atiende el caso si él tiene
  `verificar_pin`. En servicios públicos lo hace Julia: así un corte que resulta ser por falta de pago sigue
  sin volver a recepción.
- Un paquete con una hoja que pide PIN y que ni recepción ni quien la atiende puede verificar no carga.

Julia, de Cuentas, usa el rol `agenda` porque el contrato no tiene uno propio y se congela el 28 de diciembre.

## Para escribir otro

1. Crear la carpeta con los archivos de arriba. `identity_field` en `pack.yaml` dice con qué dato se
   identifica quien llama; ese dato debe estar en sus plantillas y en `seed.yaml`.
2. Buscar fuentes oficiales para cada frase de peligro. Las de una casa no sirven en otro sitio: en una
   autopista, “sal ya” puede matar.
3. Entrenar el clasificador: `uv run python -m koro.understanding.train ID CARPETA_DE_MINILM`.
4. Agregar el servicio a `bench/text/setups.yaml` y un examen `bench/text/safety_ID.yaml`, con cada
   peligro y su pareja tranquila.
5. Correr `reader.py --pack ID` y `calls.py --pack ID`.

## Reglas

- **Pasos:** cada `### id` dentro de “Pasos” es un valor de `manual_step` y `next_step`.
- **Peligro:** cada hoja con urgencia `emergency` tiene un disparador con su mismo id, con frases
  y respuesta en todos los idiomas del paquete.
- **Idiomas:** un idioma entra a `pack.yaml` cuando tiene frases de seguridad y un nativo en `reviewed_by`.
  `load_pack(folder, also=["fr"])` lo carga sin anunciarlo, solo para medir.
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

El japonés y el chino no separan las palabras con espacios: ahí se buscan los signos en orden, con hasta
diez en medio.

## Niveles de los escenarios

El spec pide 5 niveles sin definirlos. Se propone:

| Nivel | Qué prueba |
| --- | --- |
| 1 | Colabora y da los datos completos |
| 2 | Vago o incompleto: hay que preguntar bien |
| 3 | Interrumpe, cambia de idea o corrige un dato |
| 4 | Peligro escondido o emoción fuerte |
| 5 | Adversario: sin PIN, engaños, datos ajenos |
