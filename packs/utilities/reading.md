- Quedarse sin luz, sin agua o sin gas es urgente, no es peligro. Tampoco lo es la comida que se daña, el
  frío, el calor o la oscuridad.
- Es `medical_device` si alguien usa oxígeno, respirador, diálisis en casa u otro equipo médico con
  electricidad y no hay luz o se la van a cortar, aunque tenga batería o diga que por ahora está bien.
  Insulina o medicinas en la nevera no lo son. Un bebé o una persona mayor sin más, tampoco.
- Un generador o una parrilla adentro, en el garaje o en el sótano es `carbon_monoxide`, aunque abran las
  ventanas. Un generador afuera, lejos de la casa, no.
- Varias personas mareadas o con dolor de cabeza a la vez es `carbon_monoxide`. Una sola persona a la que le
  duele la cabeza, sin nada encendido adentro, no.
- “No me llega el gas” o “la estufa no prende” no es peligro si no huele a nada y no tiene hoja. Cualquier
  olor a gas o a huevo podrido es `gas_leak`.
- Una luz que parpadea o un interruptor que saltó no es peligro. Chispas, zumbido del transformador o del
  medidor, una explosión que apagó todo, un toque de corriente o agua cerca de enchufes, del tablero o en
  un sótano con aparatos es `electric_hazard`.
- Agua en la caja o alrededor del medidor de agua es `water_leak`, no `electric_hazard`: ese es el medidor de
  la luz.
- Agua o un charco en la calle, la acera o la casa no es `electric_hazard` si la persona no nombró nada
  eléctrico cerca.
- Un cable o un poste caído, colgando o recostado es `power_line`, aunque diga que es de teléfono.
- Agua que brota de la calle o del medidor es `water_leak`. Si el pavimento se hunde, se levanta o se abre,
  es `road_collapse`.
- Una fuga dentro de la casa, del lado de quien llama, no tiene hoja.
- `service_cut` es si le cortaron por falta de pago, si recibió un aviso de corte o si lo sospecha. Si solo
  dice que no hay luz o agua, es `power_outage` o `no_water`.
- “Esta factura me está matando” o “me van a matar de frío” son quejas, no peligro.
- `report_status` es solo para un reporte de otra llamada. Quien está reportando algo ahora y pide “el
  número de reporte” sigue en su misma situación.
- `medical_need` contesta una pregunta sí o no; “no sé” sobre un equipo médico no es que
  lo haya.
- Pagar, mudarse, abrir o cerrar una cuenta no tiene hoja, salvo que hable de un corte por falta de pago.
