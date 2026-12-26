# Contratos: borrador para congelar el 28 de diciembre

Parten del spec del proyecto. Estos son los cambios propuestos; los dos ingenieros
deben aprobarlos antes de congelar.

| Contrato | Cambio | Por qué |
| --- | --- | --- |
| C1 | `call_sid` pasa a una lista `contacts` (voz, SMS, MCP) | Un caso puede abrirse por MCP o seguir en otra llamada (RF-17, RF-20, RF-27) |
| C1 | `safety_flag` se separa de `urgency`; manda seguridad | `urgency` tenía dos capas escribiendo |
| C1 | `verified_done` exige una acción verificada y ninguna pendiente | Hace cumplir RF-13 en el dato |
| C1 | Se definen `Branch`, `CallerRef`, `VoiceChoice`, `ActionRecord` y `Handoff` | El spec los usa sin definirlos |
| C2 | `confidence`, `handoff_request` y `action` van antes de `say` | El director valida antes de que suene la frase |
| C2 | `fields_filled` y los argumentos son listas de `{name, value}` | La salida estructurada de Claude devuelve vacíos los `dict` libres, sin error |
| C2 | El modelo propone la acción; no escribe llave, plazo, rol ni origen del dato | No puede falsear permisos ni decir que un dato vino de una herramienta |
| C3 | Se agregan la capa `runtime` y `contact_id`; se rechazan teléfonos en claro | Red de seguridad para RNF-08 |
| C4 | El nombre del personaje es del paquete, no del rol | “Marco” tenía voz masculina en edificios y femenina en carretera (RF-29) |
| C4 | Cada hoja declara `required_actions` | Define qué hay que comprobar para decir “listo” |
| C4 | `SafetyTrigger` incluye `say`: la respuesta aprobada en cada idioma del paquete | El protocolo dice una frase fija; el motor no debe sacarla de un manual |
| C2 | `tool_results` trae lo que devolvió la puerta | El especialista no tenía cómo ver los horarios que debe ofrecer ni la hora del técnico |
| C4 | `timezone` del negocio | Sin ella no se puede decir “mañana” ni fijar una hora |
| C4 | `TemplateField.danger`: qué peligro es si la respuesta es sí | Un “sí” a “¿hay agua cerca de un enchufe?” es una emergencia que ninguna frase de peligro nombra |
| C4 | `identity_field`: con qué dato, además del PIN, se identifica quien llama | Era siempre `unit`, y en carretera es el número de socio |
| C4 | `Leaf.needs_pin`: si el caso exige PIN. Verdadero si se omite | Reportar un bache no lo pide, y la puerta lo exigía para crear algo |
| C5 | Estado `pending` y mensaje `ToolCompletion` | Llamar al técnico tarda más que los 4 s de plazo (RF-12) |

## Por decidir o comprobar

- **Orden de la salida.** Comprobado con Claude real el 23 de diciembre: la cabecera llega antes que
  `say`. Resultados en `specs/specialists.md`.
- **Llamar al técnico.** ¿Qué hace KORO mientras espera: acompaña en la línea o cuelga y
  confirma por SMS? Cuenta contra el tope de 6 minutos por llamada.
- **`required_actions`.** El director debe exigirlas al cerrar; el expediente solo no conoce
  el paquete.
- **Carretera.** `pedir_ubicacion` manda el enlace y recibe la ubicación. Falta la real en telefonía:
  una página que pida el permiso de ubicación y la devuelva al servidor.
