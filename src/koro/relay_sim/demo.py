"""La llamada de María, del README, con respuestas de guion."""

from .brain import Reply

LEAK = {"leak_source": "techo del baño", "still_flowing": True, "near_electricity": False}

REPLIES = [
    Reply("Estoy contigo. Entra agua por el techo del baño. Marca tu PIN en el teclado.", "verify"),
    Reply("Gracias. Te paso con Marco, de Despacho. Ya sabe lo de la fuga.",
          "handoff", handoff="dispatch"),
    Reply("Soy Marco. Ya sé que te está entrando agua por el techo. "
          "¿Hay agua cerca de enchufes o lámparas?", "protect"),
    Reply("Bien. ¿Das permiso para que entren a tu unidad?", "complete_fields", fields=LEAK),
    Reply("Voy a crear una orden por la fuga del techo, con permiso para entrar. ¿Está bien?",
          "confirm_order", fields={"entry_allowed": True}),
    Reply("Me encargo. Creo la orden.", "create_order", action="crear_orden",
          fields=LEAK | {"entry_allowed": True}, confirmed=True),
    Reply("La orden quedó creada. Ahora llamo al técnico de turno.", "call_technician",
          action="llamar_tecnico"),
    Reply("El técnico aceptó. Te mando la hora por mensaje.", "notify", action="enviar_sms"),
    Reply("Listo: la orden está creada, el técnico viene en camino y el mensaje llegó. "
          "¿Necesitas algo más?", "close"),
]  # fmt: skip

CALLER = [
    ("¿Qué está pasando?", "Hola, me está entrando agua por el techo del baño"),
    ("Marca tu PIN", "#2468"),
    ("cerca de enchufes", "No, no hay nada eléctrico cerca"),
    ("permiso para que entren", "Sí, pueden entrar"),
    ("¿Está bien?", "Sí, está bien"),
]
"""Cuando KORO diga lo primero, quien llama responde lo segundo. Con `#`, marca en el teclado."""

LAST_WORDS = "¿Necesitas algo más?"
