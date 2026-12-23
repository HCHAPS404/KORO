# KORO

**Knowledge Orchestrator for Routed Operators.** Especialistas de voz con IA que
se pasan la llamada y cierran trabajo verificado, sobre Twilio Conversation Relay.

Proyecto en construcción para el Twilio Voice AI Hackathon. Hoy el repositorio
contiene los contratos entre componentes, en borrador; todavía no atiende llamadas.

## Empezar

Requiere [uv](https://docs.astral.sh/uv/).

```sh
uv sync
uv run pytest
```

## Dónde está cada cosa

- `src/koro/contracts/`: los cinco contratos, en Pydantic v2.
- `contracts/schema/`: los mismos contratos en JSON Schema, generados.
- `specs/`: diseño por componente y [cambios propuestos a los contratos](specs/contracts.md).
- `CLAUDE.md`: reglas del repositorio.

## Licencia

[MIT](LICENSE)
