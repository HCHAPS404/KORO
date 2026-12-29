# Director

Lleva una llamada de principio a fin: decide quién habla, qué se ejecuta y cuándo entra el protocolo de
seguridad. El modelo propone y el director aprueba. Cubre RF-11, RF-13, RNF-02 y RNF-04.

La línea avisa (`heard`, `digit`, `interrupted`) y `run` es el único que habla con el modelo. Hablar
encima corta al modelo al instante, pero un efecto en curso nunca se cancela.

| Pasa esto | El director |
| --- | --- |
| Entra la llamada | Saluda con la frase del manual, sin modelo, y busca el número mientras suena |
| Una frase nombra un peligro, aun a medias | Calla todo, dice la respuesta aprobada en ese idioma y busca a una persona |
| El clasificador sospecha un peligro (0,5 o más) | Hace una pregunta fija. Todo lo que no sea un “no” claro activa el protocolo |
| El especialista pide un traspaso | Mira la tabla del paquete. A otro especialista, con el PIN correcto si el caso lo pide y a quien habla le toca verificarlo |
| Marcan el PIN | Lo manda a la puerta, sin modelo ni registros. Termina con `#` o tras 2 s; `*` borra |
| Fallan dos PIN | Pasa a una persona |
| Una herramienta termina | Da otro turno al especialista, con el resultado a la vista |
| Una herramienta queda `pending` | Espera sin bloquear la charla y acompaña cada 10 s de silencio |
| El modelo falla | Pide que repita; al segundo fallo seguido, pasa a una persona |
| Nadie contesta el traspaso | No cuelga: en peligro repite la frase aprobada; si no, sigue con el especialista |

- **“Listo”:** `verified_done` exige verificadas todas las `required_actions` de la hoja y nada pendiente.
- **Guardia:** cada frase sale de `GuardedTurns`. Un “listo” o “la orden quedó creada” sin comprobar no
  suena, y el modelo la escribe otra vez. En el evento queda el motivo, nunca el texto.
- **Confirmar:** cuenta lo que la persona contestó a la lectura de los datos (`koro.agreement`), no lo
  que diga el modelo.
- **Dato sin anotar:** si falta uno obligatorio, la puerta niega la orden y dice cuál; el especialista
  lo pregunta.
- **Segunda lectura:** corrige la situación, y si oye un peligro activa el protocolo. También lo activa
  un dato, como agua cerca de un enchufe.
- **Adelantar:** con cada transcripción parcial, `EarlyBrain` empieza el turno y la segunda lectura como
  si la frase ya hubiera terminado. Nada suena, se ejecuta ni se guarda hasta la frase final, y si esta
  cambia, el borrador se descarta. No adelanta si KORO está hablando o si toca la pregunta de seguridad.
- **Relleno:** si la respuesta tarda más de 1 s suena “un momento” o una frase parecida, por turnos. Tras
  un turno con relleno, el siguiente espera otro segundo antes de usarlo. A los 0,65 s que pide RNF-02
  sonaba en casi todos los turnos.
- **PIN según el caso:** lo dicen `needs_pin` en la hoja y las herramientas de cada especialista. Reportar un bache
  no lo pide; en servicios públicos lo verifica Julia, no recepción. La puerta lo exige igual antes de actuar.
- **Ubicación:** la que llega por el enlace reemplaza la que contó la persona, salvo que la orden ya esté creada.
- **Reintentos:** cada herramienta tiene una sola llave por llamada. Pedirla otra vez desde otro paso, o tras una
  reconexión, no crea una segunda orden.
- **Reconexión:** cada cambio se guarda aparte, sin frenar el turno. Si la conexión se cae, `resume` sigue con la
  misma voz, repite la pregunta que quedó abierta y espera lo que estaba en curso. En peligro, repite la frase
  aprobada. Lo que dice la persona se guarda sin PIN, tarjetas ni teléfonos.
- **Respuestas cortas:** con menos de 5 palabras no se clasifica. “Sí, está bien” parecía un peligro.
- **Modelo:** cada especialista usa `fast`, salvo los que se pongan en `Settings.tiers`.

Las frases fijas están en `src/koro/director/phrases.py`. Ningún hablante nativo las ha revisado.

## Topes, voz y memoria

- A los 6 minutos se pasa a una persona. Si el caso ya quedó resuelto, KORO se despide y cuelga; si nadie
  contesta, avisa y termina. Una emergencia no se corta.
- “Más despacio” y “otra voz” se atienden sin el modelo, y duran toda la llamada, también tras un traspaso.
- Saluda en inglés y pasa al idioma de quien llama con su primera frase, desde dos palabras. Después,
  hacen falta tres.
- El idioma y el ritmo de una llamada anterior se usan desde el saludo. Los casos anteriores, solo
  después del PIN.
- Si la puerta niega la misma acción dos veces, KORO lo reconoce y no sigue insistiendo.

## Falta

- La llamada saliente al técnico: hoy la contesta el servidor simulado.
