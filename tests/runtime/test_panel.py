"""Lo que ve el panel, con el servidor real y el teléfono simulado."""

import asyncio
import json

import httpx2
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from starlette.requests import Request
from test_runtime import services

from koro.relay_sim.demo import CALLER, LAST_WORDS
from koro.relay_sim.phone import call
from koro.relay_sim.server import local_server
from koro.runtime import Config, create_app
from koro.runtime.panel import CallView, Panel


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


async def leak_call(panels: list[Panel]) -> str:
    """La llamada de la fuga. Devuelve lo primero que llega por la dirección del panel."""
    async with local_server(services, panels.append) as url:
        async with call(url) as phone:
            for cue, answer in CALLER:
                await phone.wait_for(cue)
                await (phone.press(answer[1:]) if answer.startswith("#") else phone.say(answer))
            await phone.wait_for(LAST_WORDS)
        address = url.replace("ws://", "http://").replace("/relay", "/panel/calls")
        async with asyncio.timeout(5):
            while not panels[0].views(private=True)[0].ended_at:
                await asyncio.sleep(0.01)
            async with httpx2.AsyncClient() as http, http.stream("GET", address) as reply:
                async for line in reply.aiter_lines():
                    if line.startswith("data: "):
                        return line.removeprefix("data: ")
    raise AssertionError("no llegó ninguna llamada")


@pytest.mark.anyio
async def test_the_panel_sees_the_call_and_the_public_does_not_see_what_was_said() -> None:
    panels: list[Panel] = []
    sent = CallView.model_validate_json(await leak_call(panels))
    assert sent.status == "verified_done"
    assert sent.ended_at
    assert sent.simulated
    assert any("techo del baño" in (turn.text or "") for turn in sent.turns)
    assert next(a for a in sent.actions if a.tool == "crear_orden").data["order_number"] == "E-1042"

    [public] = panels[0].views(private=False)
    text = public.model_dump_json()
    for secret in ("baño", "4B", "E-1042", "2468", "resident_4b", "caller_4b"):
        assert secret not in text
    assert [turn.speaker for turn in public.turns] == [turn.speaker for turn in sent.turns]
    assert public.situation
    assert public.situation.id == "ceiling_leak"
    assert "2468" not in sent.model_dump_json()


@pytest.mark.anyio
async def test_the_public_sees_an_emergency_but_not_which_one() -> None:
    panels: list[Panel] = []
    async with local_server(services, panels.append) as url, call(url, language="en") as phone:
        await phone.wait_for("asistente virtual")
        await phone.say("there is a gas smell in my kitchen")
        while await phone.heard.get():
            pass
    [public], [private] = panels[0].views(private=False), panels[0].views(private=True)
    assert public.emergency
    assert "gas" not in public.model_dump_json()
    assert private.danger == "gas_smell"


def asks(key: str | None) -> Request:
    headers = [(b"authorization", f"Bearer {key}".encode())] if key else []
    return Request({"type": "http", "headers": headers})


def test_only_the_key_opens_what_was_said() -> None:
    panel = Panel("llave")
    assert not panel._private(asks(None))
    assert panel._private(asks("llave"))
    with pytest.raises(HTTPException):
        panel._private(asks("otra"))
    with pytest.raises(HTTPException):
        Panel(None)._private(asks("otra"))
    assert Panel(None, trusted=True)._private(asks(None))


def test_a_browser_on_another_address_may_read_but_not_write() -> None:
    app = create_app(Config("https://koro.example", "12345", panel_key="llave"), services)
    with TestClient(app) as http:
        assert http.get("/panel/calls", headers={"Authorization": "Bearer otra"}).status_code == 401
        asked = {
            "Origin": "https://panel.example",
            "Access-Control-Request-Headers": "authorization",
        }
        get = http.options("/panel/calls", headers=asked | {"Access-Control-Request-Method": "GET"})
        post = http.options("/voice", headers=asked | {"Access-Control-Request-Method": "POST"})
        assert (get.status_code, post.status_code) == (200, 400)


def test_the_recorded_examples_still_match_what_the_server_sends() -> None:
    from koro.relay_sim.record import EXAMPLES, FOLDER

    for name in EXAMPLES:
        last: dict[str, object] = {}
        for frame in json.loads((FOLDER / f"{name}.json").read_text("utf-8")):
            last |= frame["change"]
        assert CallView.model_validate(last).model_fields_set == CallView.model_fields.keys()
