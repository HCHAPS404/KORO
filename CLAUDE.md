# KORO: reglas del repositorio

Motor de voz sobre Twilio Conversation Relay. Python 3.12 en el backend,
TypeScript solo en el panel. Render aloja el servidor, el panel, Redis y Postgres
con pgvector. Modal corre el banco de texto, el evaluador y el aprendizaje, siempre fuera de
la llamada. No se usan Vercel ni Neon. Mapa de carpetas y dueños: `specs/README.md`.

## Comandos

```sh
uv sync                                   # instalar
uv run pytest                             # pruebas
uv run ruff check . && uv run ruff format --check .
uv run mypy
uv run python -m koro.contracts.export    # regenerar contracts/schema
```

## Reglas

- **Contratos:** se congelan el 28 de diciembre de 2026. Después, cambiar algo en
  `src/koro/contracts/` sube la versión y necesita la aprobación de los dos ingenieros.
  Tras cualquier cambio se regenera `contracts/schema/`; nunca se edita a mano.
- **Requisitos:** cada PR cita al menos un ID del spec (RF, RNF o CA).
- **Dueños:** cada componente tiene uno; el otro ingeniero revisa sus PR.
- **Secretos:** nunca en el repositorio, que es público. Solo variables de entorno.
- **Datos personales:** nada de teléfonos, nombres ni direcciones reales en código,
  pruebas, eventos o trazas. No se guarda audio.
- **Dentro del turno:** nada bloqueante y ninguna consulta a Postgres. El estado vive en Redis.
- **El modelo no manda:** no elige destino de traspaso ni ejecuta herramientas. Pide, y el
  servidor decide y completa llaves, permisos y origen de los datos.
- **Salida estructurada:** no usar `dict` libres en lo que escribe el modelo; vuelven
  vacíos sin error. Usar listas de `{name, value}`.
- **“Listo”:** solo se dice con el efecto comprobado por la puerta de herramientas.
- **Costo en Render:** empezar con el plan más barato y subirlo solo si una medición lo pide.
  El Postgres gratis vence a los 30 días y no tiene copias: pasarlo a pago antes del 18 de enero.
- **uvloop** no existe en Windows: se instala y se usa solo en Linux.
- **Git en SHA-256:** este repo usa ese formato de hash. Clónalo con Git 2.42 o posterior; no se
  mezcla con repos SHA-1 (submódulos o remotos), y un hash completo tiene 64 caracteres.
