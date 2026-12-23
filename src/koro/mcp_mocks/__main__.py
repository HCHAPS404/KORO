"""Los dos servidores por HTTP, solo en esta máquina: no piden autenticación.

uv run python -m koro.mcp_mocks buildings [puerto]
"""

import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import uvicorn
from starlette.applications import Starlette
from starlette.routing import Mount

from koro.packs import PACKS_DIR

from .servers import operations_server, telephony_server
from .world import World, load_seed


def app(pack_id: str) -> Starlette:
    world = World(load_seed(PACKS_DIR / pack_id))
    operations, telephony = operations_server(world), telephony_server(world)
    routes = [
        Mount("/operations", app=operations.streamable_http_app()),
        Mount("/telephony", app=telephony.streamable_http_app()),
    ]

    @asynccontextmanager
    async def lifespan(_: Starlette) -> AsyncIterator[None]:
        async with operations.session_manager.run(), telephony.session_manager.run():
            yield

    return Starlette(routes=routes, lifespan=lifespan)


if __name__ == "__main__":
    port = int(sys.argv[2]) if len(sys.argv) > 2 else 8100
    uvicorn.run(app(sys.argv[1]), host="127.0.0.1", port=port)
