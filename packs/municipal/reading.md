- Un bache, aunque sea grande o haya dañado una llanta, no es peligro. Es `road_collapse` si la calle se
  hundió, si el hueco no tiene fondo o cabe un carro o una persona, o si falta la tapa de una
  alcantarilla.
- Un árbol o una rama que tapa la calle no es peligro. Lo es si toca o tumbó un cable (`power_line`), o
  si cayó sobre una casa o un carro con gente (`person_trapped`).
- Una farola apagada, que parpadea o hace zumbido no es peligro. Un poste caído, un cable colgando o
  chispas es `power_line`, aunque diga que es de teléfono: por teléfono no se puede saber.
- Fiesta, música, perros, obras o fuegos artificiales son ruido. Gritos de auxilio, golpes a una
  persona o algo que podría ser disparos es `violence`, aunque diga que quizá eran cohetes.
- Basura que huele mal no es peligro. Olor a gas o a huevo podrido es `gas_leak`. Bidones, químicos,
  gasolina derramada o jeringas es `hazardous_spill`.
- Una persona tirada en la calle que no responde es `person_hurt`, aunque diga que quizá duerme.
- Un charco o una alcantarilla tapada no es peligro. Agua que sube, entra a las casas o mueve carros es
  `rising_water`.
- “Este ruido me va a matar” o “estoy muerto de cansancio” son quejas, no `self_harm`.
- Una multa, un papel, un cobro o un trámite de la ciudad no tiene hoja, aunque traiga un número: no es
  `report_status`.
- `report_status` es solo para un reporte de otra llamada. Quien está reportando algo ahora y pide “el
  número de reporte” sigue en su misma situación.
- `happening_now` es si el ruido suena mientras llama. “Todas las noches” no lo contesta: no anotes no.
