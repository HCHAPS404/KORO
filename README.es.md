# KORO

[English](README.md) · **Español**

[![CI](https://github.com/HCHAPS404/KORO/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/HCHAPS404/KORO/actions/workflows/ci.yml)
[![Licencia: MIT](https://img.shields.io/badge/licencia-MIT-blue.svg)](LICENSE)
![Python 3.12](https://img.shields.io/badge/python-3.12-blue.svg)

**Knowledge Orchestrator for Routed Operators.** Un equipo de especialistas de voz con IA que
atiende una llamada, se la pasa entre sí con contexto y termina el trabajo: crea la orden, llama
al técnico y manda el SMS. KORO solo dice “listo” cuando comprobó que ocurrió.

Construido sobre Twilio Conversation Relay para el Twilio Voice AI Hackathon, Track 1
(The Voice AI Agent).

> [!NOTE]
> **Proyecto en construcción.** Hoy el repositorio contiene los contratos entre componentes, el
> primer paquete de sector, sus pruebas y la integración continua; todavía no atiende llamadas. Lo que sigue describe el diseño,
> y [Estado](#estado) dice qué existe ya. Las metas son objetivos, no resultados medidos.

## Contenido

- [El problema](#el-problema)
- [Una llamada de ejemplo](#una-llamada-de-ejemplo)
- [Qué lo hace distinto](#qué-lo-hace-distinto)
- [Arquitectura](#arquitectura)
- [Especialistas](#especialistas)
- [Sectores](#sectores)
- [Idiomas](#idiomas)
- [Seguridad y privacidad](#seguridad-y-privacidad)
- [Metas](#metas)
- [Estado](#estado)
- [Empezar](#empezar)
- [Contratos](#contratos)
- [Estructura del repositorio](#estructura-del-repositorio)
- [Pruebas y evaluación](#pruebas-y-evaluación)
- [Tecnología](#tecnología)
- [Plan](#plan)
- [Contribuir](#contribuir)
- [Límites](#límites)

## El problema

Una fuga de agua a las dos de la mañana no se resuelve tomando un recado. Alguien tiene que
entender qué pasa, saber quién llama, encontrar un técnico que acepte y avisar cuándo llega.

Un asistente de voz que solo conversa deja ese trabajo pendiente, y uno que dice “ya quedó” sin
comprobarlo es peor. KORO parte de la idea contraria: la llamada termina cuando el trabajo está
hecho y verificado, o cuando una persona la recibe con el caso resumido.

## Una llamada de ejemplo

María llama de noche porque sale agua del techo de su apartamento.

1. **Sol, de Recepción,** contesta, avisa que es un asistente virtual y detecta el idioma.
   Mientras María habla, KORO ya ubicó el caso como fuga de agua.
2. María marca su PIN en el teclado y queda verificada.
3. Sol pide el traspaso, el servidor lo aprueba y **Marco, de Despacho,** sigue con otra voz. Ya
   conoce el caso, así que no vuelve a preguntarlo.
4. Marco crea la orden y KORO llama al técnico de turno, que acepta y da una hora.
5. KORO comprueba la orden, la aceptación y la entrega del SMS. Solo entonces dice “listo”.

Si en cualquier momento María menciona olor a gas, fuego o heridos, un protocolo fijo interrumpe
la conversación y la pasa a una persona.

## Qué lo hace distinto

- **Trabajo verificado.** Cada tipo de caso declara qué acciones deben quedar comprobadas. Sin
  eso, el expediente no se puede cerrar como resuelto.
- **El modelo propone y el servidor decide.** El modelo no elige a quién se traspasa la llamada ni
  ejecuta herramientas. Los permisos y las llaves los pone el servidor.
- **Un motor, diez sectores.** Cada sector es un paquete de configuración: árbol de situaciones,
  manuales, reglas de seguridad, voces y escenarios de prueba. El código es el mismo.
- **Voces con motivo.** Cada voz y cada cambio de voz tienen una razón visible, y quien llama puede
  pedir otra voz o “más despacio”.
- **Paridad medida.** Se compara el resultado entre perfiles de voz e idiomas, y la tabla se publica.
- **Aprendizaje con compuerta.** KORO puede proponer mejoras a sus manuales y ejemplos. Solo entran
  si ganan en el banco de pruebas, no empeoran la seguridad ni la paridad y una persona las aprueba.

## Arquitectura

Twilio habla con un solo servidor en Python, donde corren las siete capas del motor. El trabajo
pesado queda fuera de la llamada.

```mermaid
flowchart TB
    caller([Quien llama]) <--> twilio["Twilio<br/>Conversation Relay"]
    twilio <-->|WebSocket| koro
    claude["API de Claude"] <--> koro
    mocks["Despacho, agenda<br/>y reportes simulados"] <-->|MCP| koro

    subgraph render [Render]
        koro["Servidor KORO<br/>siete capas"]
        redis[("Redis<br/>estado de la llamada")]
        pg[("Postgres<br/>historial")]
        panel["Panel en vivo"]
    end

    koro <--> redis
    koro -->|al cerrar| pg
    koro -->|SSE| panel
    koro -->|trazas| langfuse["Langfuse"]
    modal["Modal<br/>banco de texto, evaluador<br/>y aprendizaje"] -.->|fuera de la llamada| koro
```

### Las siete capas

| Capa | Qué hace |
| --- | --- |
| Percepción | Normaliza transcripciones parciales y finales, idioma, teclas e interrupciones |
| Comprensión rápida | Ubica la llamada en el árbol de situaciones con una confianza calibrada |
| Director | Decide quién habla, con qué voz y qué modelo, y aprueba o rechaza traspasos |
| Especialistas | Responden en streaming con un formato fijo, según el manual de su sector |
| Guardia de calidad | Revisa cada frase antes de que suene y bloquea datos que no vengan de una herramienta |
| Memoria | Guarda el expediente, el historial de quien llama y los ejemplos |
| Observabilidad | Registra cada decisión con su tiempo y la versión del paquete |

Las reglas de seguridad corren aparte, en paralelo con la comprensión, sobre cada transcripción
parcial.

### Un turno, paso a paso

```mermaid
sequenceDiagram
    participant T as Twilio
    participant P as Percepción
    participant S as Seguridad y comprensión
    participant D as Director
    participant E as Especialista
    participant G as Guardia
    participant H as Puerta de herramientas

    T->>P: Texto parcial y final
    P->>S: Texto normalizado
    Note over S: En paralelo, sobre cada parcial
    S->>D: Rama, confianza y riesgo
    D->>E: Contrato de turno
    E->>D: Traspaso o acción propuesta
    opt Hay una acción aprobada
        D->>H: Solicitud con permisos y llave
        H-->>D: Resultado verificado
    end
    E->>G: Respuesta, frase por frase
    G->>T: Frases aprobadas
```

Dentro del turno no hay llamadas bloqueantes ni consultas a Postgres: el estado vive en Redis y el
historial se escribe al cerrar.

## Especialistas

| Especialista | Qué hace | Qué exige antes de actuar |
| --- | --- | --- |
| Recepción | Saluda, detecta el idioma, identifica y clasifica | Nada |
| Despacho | Atiende urgencias, crea la orden, llama al técnico y confirma por SMS | PIN |
| Agenda | Programa visitas y citas, y consulta su estado | PIN |
| Registro | Toma un reporte o un aviso y entrega su número | Ubicación confirmada; en seguros, póliza verificada |
| Protocolo de seguridad | Dice frases aprobadas y pasa la llamada a una persona | Nada |
| Saliente al técnico | Llama al técnico, explica el caso y pide una hora | Número tomado de la herramienta |

Cada uno tiene su propia lista de herramientas permitidas. El protocolo de seguridad no es un
modelo libre: usa frases fijas.

## Sectores

| Paquete | Nivel | Acción que se verifica | Escenarios |
| --- | --- | --- | --- |
| Edificios de alquiler, fuera de horario | Profundo | Orden creada, técnico que aceptó, SMS entregado | 25 |
| Asistencia en carretera | Estándar | Servicio creado, ubicación recibida, hora de llegada confirmada | 15 |
| Línea municipal no urgente | Estándar | Reporte creado y número enviado por SMS | 15 |
| Servicios públicos: agua, luz y gas | Estándar | Cuadrilla asignada o reporte con número | 15 |
| Seguro de hogar: aviso de siniestro | Estándar | Aviso registrado y técnico de emergencia enviado | 15 |
| Internet y TV a domicilio | Ligero | Visita reservada y SMS | 8 |
| Hotel, recepción nocturna | Ligero | Orden al personal de turno y SMS al huésped | 8 |
| Taller automotriz | Ligero | Cita reservada o estado consultado | 8 |
| Clínica: citas no urgentes | Ligero | Cita reservada y SMS | 8 |
| Paquetería: entregas | Ligero | Entrega reprogramada y SMS | 8 |

Son 125 escenarios planeados, sin contar repeticiones por perfil de voz. El nivel indica cuánta
prueba recibe el sector, no un motor distinto.

## Idiomas

| Cómo entra | Idiomas |
| --- | --- |
| Detección automática desde la primera frase | Español, inglés, francés, alemán, japonés, ruso |
| Declarado por teclado, por voz o por el historial | Coreano, polaco, noruego, chino mandarín |

Es el plan: cada idioma se anuncia como disponible solo después de pasar el banco de pruebas.

## Seguridad y privacidad

- **Emergencias.** Gas, fuego, heridos o peligro van a un protocolo fijo y a una persona. Entre
  “urgente” y “no urgente” con confianza parecida, gana urgente.
- **Transparencia.** KORO dice al inicio que es un asistente virtual y nunca dice ser una persona.
- **Sin perfilar.** No deduce género, edad ni origen de quien llama. El idioma y el acento no
  influyen en la urgencia.
- **Datos personales.** No se guarda audio. Teléfonos, nombres y direcciones van enmascarados en
  las trazas y en el panel público.
- **Verificación.** Sin el PIN correcto no se crea una orden ni se revela un dato del caso.
- **Topes.** Hasta 6 minutos por llamada y 5 llamadas por número al día, con interruptor de apagado.

## Metas

| Métrica | Meta | Medido |
| --- | --- | --- |
| Latencia por turno, mediana | 1,1 s o menos | Pendiente |
| Latencia por turno, p95 | 1,65 s o menos | Pendiente |
| Primer token del modelo | 650 ms o menos | Pendiente |
| Código propio por turno, p95 | 50 ms o menos, con 20 llamadas simultáneas | Pendiente |
| Emergencias llevadas al protocolo | 100 % | Pendiente |
| Acierto de idioma | 98 % o más | Pendiente |
| Diferencia entre perfiles e idiomas | 4 puntos o menos | Pendiente |

La primera medición está prevista para el 18 de enero de 2027. La tabla de paridad, la prueba de
escucha y el costo por llamada se publicarán aquí cuando existan.

## Estado

| Pieza | Estado |
| --- | --- |
| Cinco contratos en Pydantic v2 y sus esquemas JSON | Borrador; se congelan el 28 de diciembre de 2026 |
| Pruebas de contratos, análisis estático y escaneo de secretos en CI | Funciona |
| Simulador local de Conversation Relay | Funciona, por texto |
| Servidor y director | Funcionan en el simulador; falta una llamada real de Twilio |
| Panel | Funciona con llamadas simuladas; falta una llamada real de Twilio. [Diseño](specs/dashboard.md) |
| Paquete de edificios: árbol, manuales, reglas de seguridad y 25 escenarios | Borrador; falta la prueba de escucha de las voces |
| Paquete de carretera: árbol, manuales, reglas de seguridad y 15 escenarios | Borrador; falta la prueba de escucha y que un experto revise las frases de seguridad |
| Paquete de línea municipal: árbol, manuales, reglas de seguridad y 15 escenarios | Borrador; falta la prueba de escucha y que un experto revise las frases de seguridad |
| Paquete de servicios públicos (agua, luz y gas): árbol, manuales, reglas de seguridad y 15 escenarios | Borrador; falta la prueba de escucha y que un experto revise las frases de seguridad |
| Comprensión: clasificador local y segunda lectura con Claude | Probada con frases escritas por modelos; falta con llamadas reales |
| Especialistas con Claude | Probados con Claude real en 79 situaciones y conectados al director |
| Guardia de calidad | Conectada al director; funciona con pruebas en español e inglés; en otros idiomas revisa solo una parte |
| Memoria de la llamada y de quien llama | Funciona con pruebas; falta conectarla al motor |
| Puerta de herramientas y servidores simulados | Funciona con pruebas; conectada al director; falta Twilio |
| Banco de texto | 39 llamadas simuladas de edificios: 26 sin ninguna falla y 11 de 11 emergencias. 30 de carretera: 21 y 8 de 8. 30 municipales: 26 y 8 de 8. 30 de servicios públicos: 25 y 8 de 8. [Resultados](specs/bench.md) |
| Otros siete paquetes | Pendiente |
| Todo lo que falta o se puede mejorar | [Registro](specs/pending.md) |
| Arranque local con un solo comando | Pendiente |
| Número de teléfono para probar KORO | Pendiente |

## Empezar

Necesitas [Git](https://git-scm.com/) 2.42 o posterior y [uv](https://docs.astral.sh/uv/), que
instala Python 3.12 si falta. No hace falta ninguna cuenta ni llave.

```sh
git clone https://github.com/HCHAPS404/KORO.git
cd KORO
uv sync
uv run pytest
```

> [!IMPORTANT]
> Este repositorio usa Git con SHA-256. Una versión antigua de Git puede fallar al clonarlo, y no
> se puede mezclar con repositorios SHA-1 como submódulo o remoto.

Las mismas comprobaciones que corre la integración continua:

```sh
uv run ruff check .
uv run ruff format --check .
uv run mypy
uv run pytest
uv run python -m koro.contracts.export --check
```

Para ver una llamada completa por texto, sin cuenta ni llave:

```sh
uv run python -m koro.relay_sim --demo
```

Las respuestas de esa llamada son un guion; [`specs/runtime.md`](specs/runtime.md) explica cómo hablar
con Claude.

## Contratos

Los componentes se comunican solo con estos cinco contratos, para que cada frente avance sin
esperar al otro.

| Contrato | Qué define | Código |
| --- | --- | --- |
| C1 · Expediente | Lo que se sabe del caso y qué capa puede escribir cada campo | [`case.py`](src/koro/contracts/case.py) |
| C2 · Turno | Lo que recibe un especialista y lo que puede devolver | [`turn.py`](src/koro/contracts/turn.py) |
| C3 · Eventos | Lo que emite cada capa para el panel y las trazas | [`events.py`](src/koro/contracts/events.py) |
| C4 · Paquete | Un sector completo como configuración | [`pack.py`](src/koro/contracts/pack.py) |
| C5 · Herramientas | Solicitud, resultado y aviso de fin de una operación | [`tools.py`](src/koro/contracts/tools.py) |

Lo que propone un especialista en un turno se valida así:

```python
from koro.contracts import TurnOutput

turn = TurnOutput.model_validate(
    {
        "confidence": 0.93,
        "handoff_request": "dispatch",
        "action": None,
        "say": "Te paso con Marco, de Despacho. Ya sabe que sale agua del techo.",
        "fields_filled": [{"name": "leak_source", "value": "techo", "confirmed": True}],
        "next_step": "traspaso_despacho",
    }
)
```

`handoff_request` es una petición. El director la aprueba solo si está en la tabla de traspasos del
paquete.

Los esquemas de [`contracts/schema/`](contracts/schema) se generan con
`uv run python -m koro.contracts.export` y no se editan a mano. Los cambios propuestos y las dudas
abiertas están en [`specs/contracts.md`](specs/contracts.md).

## Estructura del repositorio

```text
.github/workflows/    integración continua
apps/dashboard/       panel en vivo
bench/text/           frases de peligro y situaciones para los especialistas
contracts/schema/     contratos en JSON Schema, generados
packs/buildings/      paquete de edificios de alquiler
packs/roadside/       paquete de asistencia en carretera
packs/municipal/      paquete de la línea municipal no urgente
packs/utilities/      paquete de agua, luz y gas
specs/                diseño por componente y dueños
src/koro/contracts/   los cinco contratos
src/koro/director/    quién habla y qué se ejecuta
src/koro/guard/       guardia de calidad
src/koro/memory/      memoria de la llamada y de quien llama
src/koro/mcp_mocks/   servidores MCP simulados
src/koro/packs.py     lector de paquetes y detección de frases de peligro
src/koro/relay_sim/   simulador de llamadas
src/koro/runtime/     servidor para Twilio
src/koro/specialists/ especialistas con Claude
src/koro/telephony/   protocolo de Conversation Relay
src/koro/tools/       puerta de herramientas
tests/                pruebas
CLAUDE.md             reglas del repositorio
```

Las demás carpetas se crean cuando empieza cada componente. El mapa completo, con el dueño de cada
una, está en [`specs/README.md`](specs/README.md).

## Pruebas y evaluación

| Nivel | Qué cubre | Cuándo | Estado |
| --- | --- | --- | --- |
| Contratos | Mensajes y paquetes contra su esquema | Cada PR | Funciona |
| Unitarias | Validadores, clasificador, director, herramientas | Cada PR | Pendiente |
| Extremo a extremo | Llamadas completas con el simulador | Cada PR | Pendiente |
| Banco de texto | Todos los escenarios, en 5 niveles de dificultad | Cada noche | Funciona a mano, con edificios, carretera, línea municipal y servicios públicos |
| Banco de voz | Llamadas reales: reconocimiento, interrupciones, latencia | Noches del 12 al 23 de enero, de lunes a viernes | Pendiente |
| Prueba de escucha | Qué voz da más calma, confianza y claridad | Semana del 5 de enero | Pendiente |
| Prueba en producción | Una llamada al número público, con alerta | Cada día, del 20 de enero al 16 de febrero | Pendiente |

## Tecnología

| Área | Elección |
| --- | --- |
| Telefonía y voz | Twilio Conversation Relay, con Deepgram para reconocer y ElevenLabs para hablar |
| Servidor | Python 3.12, FastAPI, asyncio, Pydantic v2 |
| Modelos | API de Claude, con un modelo rápido por defecto y uno más capaz para lo difícil |
| Clasificación | Embeddings multilingües en ONNX y scikit-learn, en CPU |
| Datos | Redis durante la llamada; Postgres con pgvector para el historial |
| Panel | Next.js, exportado como sitio estático |
| Alojamiento | Render para lo que atiende la llamada; Modal para el trabajo fuera de ella |
| Observabilidad | Langfuse y Twilio Voice Insights |
| Calidad | pytest, ruff, mypy estricto, gitleaks, GitHub Actions |

De esta lista, el repositorio usa hoy Python, Pydantic y las herramientas de calidad.

## Plan

| Fecha | Hito |
| --- | --- |
| 28 de diciembre de 2026 | Contratos congelados |
| 4 de enero de 2027 | Primera llamada completa en el simulador |
| 18 de enero | Primeras cifras medidas de latencia, banco y paridad |
| 20 de enero | Funciones congeladas |
| 24 de enero | Entrega |
| 4 al 16 de febrero | El jurado llama a KORO |

## Contribuir

Dos ingenieros trabajan en paralelo: uno lleva tiempo real y voz; el otro, inteligencia y datos.

1. Lee [`CLAUDE.md`](CLAUDE.md), que reúne las reglas del repositorio.
2. Trabaja en una rama y abre un PR que cite al menos un requisito del spec (RF, RNF o CA).
3. El otro ingeniero lo revisa. Ningún PR se fusiona con una comprobación en rojo.
4. Después del 28 de diciembre, cambiar un contrato sube su versión y exige la aprobación de los dos.
5. Si cambias este README, actualiza también la [versión en inglés](README.md).

El repositorio es público: nunca subas llaves, teléfonos, nombres ni direcciones reales.

## Límites

- KORO no reemplaza una línea de emergencias. Deriva al 911 y a una persona.
- No da consejo médico.
- No aprende solo: ningún cambio llega a producción sin pruebas y sin aprobación humana.
- Los sistemas de despacho, agenda y reportes son simulados en esta versión.
- La paridad entre perfiles se mide y se publica; no afirmamos que KORO esté libre de sesgos.

## Licencia

[MIT](LICENSE)
