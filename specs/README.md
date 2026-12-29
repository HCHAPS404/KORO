# Componentes y dueños

Ing. 1 lleva tiempo real y voz; Ing. 2, inteligencia y datos. Las carpetas se crean
cuando empieza cada componente, y su spec se agrega aquí como `specs/<componente>.md`.

El motor vive en `src/koro/` para que nombres comunes como `tools` o `memory` no
choquen con otros paquetes de Python.

Lo que falta o se puede mejorar, y lo que necesita hablantes nativos o expertos, está en
[pending.md](pending.md). Los resultados del banco de pruebas, en [bench.md](bench.md). Los diez idiomas, en
[languages.md](languages.md).

| Componente | Carpeta | Dueño |
| --- | --- | --- |
| Contratos | `src/koro/contracts` | Ambos |
| Servidor | `apps/runtime` | Ing. 1 |
| Simulador | `tools/relay_sim` | Ing. 1 |
| Percepción | `src/koro/perception` | Ing. 1 |
| Director | `src/koro/director` | Ing. 1 |
| Voz e idiomas | `src/koro/voice` | Ing. 1 |
| Telefonía | `src/koro/telephony` | Ing. 1 |
| Seguridad en vivo | `src/koro/safety` | Ing. 1 (reglas: Ing. 2) |
| Panel | `apps/dashboard` | Ing. 1 |
| Infraestructura | `infra` | Ing. 1 |
| Banco de voz | `bench/voice` | Ing. 1 |
| Paquetes | `packs` | Ing. 2 |
| Comprensión | `src/koro/understanding` | Ing. 2 |
| Especialistas | `src/koro/specialists` | Ing. 2 |
| Guardia | `src/koro/guard` | Ing. 2 |
| Memoria | `src/koro/memory` | Ing. 2 |
| Puerta de herramientas | `src/koro/tools` | Ing. 2 |
| Servidores simulados | `src/koro/mcp_mocks` | Ing. 2 |
| KORO como servidor MCP | `src/koro/mcp_server` | Ing. 2 |
| Banco de texto | `bench/text` | Ing. 2 |
| Evaluación y aprendizaje | `src/koro/learning` | Ing. 2 |
