# Puerta de herramientas y servidores simulados

Ningún especialista toca un sistema externo. El modelo propone una herramienta, el director arma la
petición (contrato C5) y la puerta decide, completa los datos, ejecuta y comprueba. Cubre RF-11,
RF-13 y RNF-04.

```python
async with connect(world) as servers:  # o clientes MCP por HTTP
    gate = ToolGate(pack, servers, RedisLedger(redis), emit=emit)
    result = await gate.execute(request, case)  # primera respuesta, dentro del plazo
    done = await gate.check(case_id, operation_id)  # None si sigue en curso
    actions = await gate.actions(case_id)  # lo que va en case.actions
    results = await gate.outcomes(case_id)  # lo que va en tool_results del turno, en orden
```

`check` se llama al recibir el aviso de Twilio. En el simulador, `gate.wait` pregunta cada segundo.

## Qué decide la puerta

- **Permiso:** la herramienta debe estar en la lista del especialista en `pack.yaml`.
- **PIN:** para todo lo que toca datos o crea algo. No basta `case.verified`: `verificar_pin` tuvo que
  pasar por la puerta en ese caso. No lo piden `buscar_cliente`, `verificar_pin`, `traspasar_humano`
  ni `confirmar_asignacion`, que es de la llamada al técnico. Tampoco los reportes, su cuadrilla y su SMS
  cuando la hoja dice `needs_pin: false`.
- **Cuadrilla o técnico:** `llamar_tecnico` solo sale si la hoja lo pide en `required_actions`.
- **Confirmación:** `crear_orden`, `crear_reporte` y `reservar_visita` exigen los datos obligatorios de la plantilla con
  `confirmed`. Si faltan, dice cuáles.
- **Origen de los datos:** cliente, unidad o número de socio, número de orden, hora del técnico y contenido del SMS salen
  de resultados comprobados. El modelo no puede enviarlos.
- **Llave:** repetir la misma llave devuelve el mismo resultado. Con otros datos se niega
  (`key_reused`); para una segunda acción se usa `item`.
- **Plazo:** los dos intentos caben en `timeout_ms`. El primero usa hasta la mitad. `verificar_pin` no
  se reintenta, para no gastar un intento de quien llama.
- **Comprobación:** `verified` sale de preguntar al servidor qué quedó registrado. Una llamada al
  técnico solo vale si su respuesta está en la orden.

| Herramienta | Propone el modelo | Queda `pending` hasta |
| --- | --- | --- |
| `buscar_cliente` | | |
| `verificar_pin` | `pin`, que pone el teclado y no el modelo | |
| `crear_orden` | | |
| `crear_reporte` | | |
| `consultar_reporte` | `report_number`, que debe haber dicho la persona. Devuelve categoría y estado, nunca quién lo hizo ni dónde | |
| `consultar_cuenta` | Nada. Devuelve servicio, saldo, vencimiento, las dos últimas facturas, cuánto subió y si la lectura fue estimada | |
| `ver_horarios` | `part_of_day`: `morning` o `afternoon` | |
| `reservar_visita` | Nada: usa el `slot_id` guardado en `visit_slot` | |
| `consultar_estado` | `order_number`, opcional | |
| `confirmar_asignacion` | `accepted` y `eta_time` (`9:30 PM`; la puerta la pasa a 24 horas) | |
| `pedir_ubicacion` | | que la persona abra el enlace, máximo 2 minutos |
| `llamar_tecnico` | | que el técnico conteste, máximo 2 minutos |
| `enviar_sms` | | que se entregue, máximo 1 minuto |
| `estado_sms` | | |
| `traspasar_humano` | | que conteste una persona, máximo 1 minuto |

## Motivos

Si algo no sale, `data.reason` dice por qué:

| Estado | Motivos |
| --- | --- |
| `denied` | `not_allowed`, `not_for_this_case`, `pin_required`, `needs_confirmation`, `invalid_args`, `key_reused`, `no_order`, `nothing_to_notify`, `no_call`, `no_sms`, `other_case`, `bad_key` |
| `error` | `pin_incorrect`, `pin_locked`, `slot_taken`, `unknown_slot`, `not_found`, `rejected`, `no_answer`, `undelivered`, `unavailable` |
| `timeout` | `no_response`, `no_answer` |

## Privacidad

El PIN no se guarda ni aparece en eventos o registros. Los eventos llevan herramienta, estado, motivo y
milisegundos, sin argumentos ni resultados. Lo guardado en Redis se borra a las 24 horas. Una orden
ajena y una que no existe dan la misma respuesta.

## Servidores simulados

Son dos servidores MCP: `operations` (clientes, órdenes, visitas) y `telephony` (técnico, SMS, traspaso).
Comparten un `World`, cargado de `packs/<id>/seed.yaml` con datos inventados.

`Script` decide lo que pasa: si el técnico acepta, rechaza o no contesta, si el SMS llega, y los fallos
por herramienta: `error`, `timeout` (no hace nada) o `lost` (lo hace, pero la respuesta se pierde).
Con `technician="manual"`, la respuesta la da `confirmar_asignacion`.

Corren en el mismo proceso. También por HTTP, solo en la propia máquina porque no piden autenticación:

```sh
uv run python -m koro.mcp_mocks buildings   # http://127.0.0.1:8100/operations/mcp y /telephony/mcp
```

## Para conectar Twilio

Telefonía ofrece las mismas seis herramientas de `telephony_server`: `llamar_tecnico`,
`pedir_ubicacion`, `enviar_sms`, `estado_sms`, `traspasar_humano` y `comprobar`. Toda respuesta trae `state`: `done`, `pending` o
`failed`, con `reason`. Con la misma `idempotency_key` no debe repetir el efecto. El texto del SMS lo
escribe telefonía con los datos que recibe.

## Pendiente

En [pending.md](pending.md#herramientas).
