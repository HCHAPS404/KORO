"""El servidor de verdad, en esta máquina y en un puerto libre."""

import asyncio
import socket
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import uvicorn

from koro.runtime import Config, create_app
from koro.runtime.app import Open


@asynccontextmanager
async def local_server(open_services: Open) -> AsyncIterator[str]:
    """Entrega la dirección del WebSocket."""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    app = create_app(Config(f"http://127.0.0.1:{port}", auth_token=None), open_services)
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    running = asyncio.create_task(server.serve())
    try:
        while not server.started:
            if running.done():
                raise RuntimeError("el servidor no arrancó")
            await asyncio.sleep(0.02)
        yield f"ws://127.0.0.1:{port}/relay"
    finally:
        server.should_exit = True
        await running
