"""El servidor: uv run --env-file .env python -m koro.runtime"""

import logging
import os
import sys

import uvicorn

from .app import Config, create_app
from .services import open_services


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
    # httpx escribe cada petición; ensucia el registro de la llamada.
    logging.getLogger("httpx2").setLevel(logging.WARNING)
    port = int(os.environ.get("PORT", "8000"))
    token = os.environ.get("TWILIO_AUTH_TOKEN") or None  # Vacío en .env es como no tenerlo.
    # Render publica su dirección en RENDER_EXTERNAL_URL.
    url = os.environ.get("PUBLIC_URL") or os.environ.get("RENDER_EXTERNAL_URL")
    if token and not url:
        sys.exit("Falta PUBLIC_URL: sin ella no se puede comprobar la firma de Twilio.")
    config = Config(
        public_url=url or f"http://127.0.0.1:{port}",
        auth_token=token,
        human_number=os.environ.get("KORO_HUMAN_NUMBER") or None,
        calls_per_day=int(os.environ.get("KORO_CALLS_PER_DAY") or 5),
        calls_total=int(os.environ.get("KORO_CALLS_TOTAL") or 100),
        off=os.environ.get("KORO_OFF") == "1",
        panel_key=os.environ.get("KORO_PANEL_KEY") or None,
    )
    # Sin la llave de Twilio no se puede saber quién llama: solo se atiende en esta máquina.
    host = "0.0.0.0" if token else "127.0.0.1"
    uvicorn.run(
        create_app(config, open_services),
        host=host,
        port=port,
        # Un panel abierto no termina nunca: sin plazo, el servidor no podría apagarse.
        timeout_graceful_shutdown=5,
    )


if __name__ == "__main__":
    main()
