"""El servidor real por WebSocket, con el teléfono simulado. Sin Twilio ni Claude."""

import asyncio
import json
import os
from collections.abc import AsyncIterator, Sequence
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import replace
from typing import Any
from xml.etree import ElementTree as ET

import pytest
from fakeredis import FakeAsyncRedis
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from koro.contracts import Branch
from koro.director import Settings
from koro.mcp_mocks import Script, World, connect, load_seed
from koro.memory import LocalStore
from koro.packs import PACKS_DIR, load_pack
from koro.relay_sim import ScriptedBrain
from koro.relay_sim.demo import CALLER, LAST_WORDS, REPLIES
from koro.relay_sim.phone import Phone, call
from koro.relay_sim.server import local_server
from koro.runtime import Config, Services, create_app
from koro.runtime.limits import RedisCounter
from koro.runtime.services import dialed_packs, models, open_services, tiers
from koro.runtime.session import caller
from koro.telephony import relay
from koro.telephony.timing import Stopwatch, Wait
from koro.tools import MemoryLedger
from koro.understanding import Reading

BUILDINGS = PACKS_DIR / "buildings"
PACK = load_pack(BUILDINGS)
URL = "https://koro.example"
TOKEN = "12345"


class AlwaysALeak:
    def read(self, text: str) -> Reading:
        branch = Branch(category="water", subtype="ceiling_leak", confidence=0.9)
        return Reading(branch, "urgent", 0.0)

    def probabilities(self, texts: Sequence[str]) -> list[dict[str, float]]:
        return [{"ceiling_leak": 1.0}]


@asynccontextmanager
async def services() -> AsyncIterator[Services]:
    script = Script(technician_seconds=0.05, sms_seconds=0.02, human_seconds=0.02)
    async with connect(World(load_seed(BUILDINGS), script)) as servers:
        yield Services(
            pack=PACK,
            folder=BUILDINGS,
            new_brain=lambda: ScriptedBrain(REPLIES),
            understanding=AlwaysALeak(),
            servers=servers,
            ledger=MemoryLedger(),
            calls=LocalStore(),
            settings=Settings(chars_per_second=1e6, check_every=0.02),
        )


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.mark.anyio
async def test_whole_call_over_the_wire() -> None:
    async with local_server(services) as url, call(url) as phone:
        for cue, answer in CALLER:
            await phone.wait_for(cue)
            await (phone.press(answer[1:]) if answer.startswith("#") else phone.say(answer))
        last = await phone.wait_for(LAST_WORDS)
    greeting, dispatch = phone.said[0], next(h for h in phone.said if "Soy Marco" in h.text)
    assert greeting.voice is None  # La primera voz va en el TwiML.
    assert dispatch.voice
    assert dispatch.voice.endswith("-v4")
    assert last.text.startswith("Listo")


@pytest.mark.anyio
async def test_emergency_ends_with_the_reason_for_the_person() -> None:
    async with local_server(services) as url, call(url, "+15005550006", "en") as phone:
        await phone.wait_for("virtual assistant")
        await phone.say("there is a gas smell in my kitchen")
        await phone.wait_for("Leave the building")
        while await phone.heard.get():
            pass
    assert phone.handoff
    assert phone.handoff["reason"] == "gas_smell"


@pytest.mark.anyio
async def test_a_call_survives_a_new_server() -> None:
    """Un redespliegue en mitad de la llamada: otro proceso, el mismo Redis."""
    calls, ledger = LocalStore(), MemoryLedger()
    brain = ScriptedBrain(REPLIES)

    @asynccontextmanager
    async def shared() -> AsyncIterator[Services]:
        async with services() as found:
            yield replace(found, calls=calls, ledger=ledger, new_brain=lambda: brain)

    async def talk(phone: Phone, lines: list[tuple[str, str]]) -> None:
        for cue, answer in lines:
            await phone.wait_for(cue)
            await (phone.press(answer[1:]) if answer.startswith("#") else phone.say(answer))

    async with local_server(shared) as url, call(url, sid="CA1") as phone:
        await talk(phone, CALLER[:3])
        await phone.wait_for("permiso para que entren")
    async with local_server(shared) as url, call(url, sid="CA1") as phone:
        back = await phone.wait_for("se cortó un momento")
        assert "¿Das permiso para que entren a tu unidad?" in back.text
        assert back.voice  # Sigue la voz de Marco.
        await phone.say(CALLER[3][1])
        await talk(phone, CALLER[4:])
        await phone.wait_for(LAST_WORDS)
    assert not any("asistente virtual" in heard.text for heard in phone.said)
    assert not any("virtual assistant" in heard.text for heard in phone.said)


@pytest.mark.anyio
async def test_a_second_connection_replaces_the_first() -> None:
    async with local_server(services) as url, call(url, sid="CA1") as first:
        await first.wait_for("virtual assistant")
        async with call(url, sid="CA1") as second:
            await second.wait_for("cut off for a moment")
            async with asyncio.timeout(5):
                while await first.heard.get():
                    pass


def client(token: str | None = TOKEN, human: str | None = None, **more: Any) -> TestClient:
    return TestClient(create_app(Config(URL, token, human, **more), services))


def test_voice_answers_only_to_twilio() -> None:
    with client() as http:
        form = {"CallSid": "CA1", "From": "+15005550006"}
        assert http.post("/voice", data=form).status_code == 403
        assert http.post("/voice", data=form, headers=signed("/voice", form)).status_code == 200
        changed = form | {"From": "+15005550001"}
        assert http.post("/voice", data=changed, headers=signed("/voice", form)).status_code == 403


def test_socket_answers_only_to_twilio() -> None:
    with client() as http:
        with pytest.raises(WebSocketDisconnect), http.websocket_connect("/relay"):
            pass
        headers = {"x-twilio-signature": _sign("wss://koro.example/relay", {})}
        with http.websocket_connect("/relay", headers=headers) as socket:
            socket.send_text("esto no es json")
            with pytest.raises(WebSocketDisconnect):
                socket.receive_text()


def test_unknown_messages_do_not_end_the_call() -> None:
    with client(None) as http, http.websocket_connect("/relay") as socket:
        socket.send_json({"type": "setup", "callSid": "CA1", "from": "caller_4b", "new": 1})
        assert "Sol" in socket.receive_json()["token"]
        socket.send_text("{")
        socket.send_json({"type": "algo_nuevo"})
        socket.send_json({"type": "prompt", "voicePrompt": "huele a gas", "lang": "es-MX"})
        assert socket.receive_json()["ttsLanguage"] == "es-US"
        assert socket.receive_json()["interruptible"] == "none"


def test_twiml_declares_a_voice_per_language() -> None:
    root = ET.fromstring(relay.twiml(PACK, "wss://x/relay", "https://x/voice/after", "en"))
    found = root.find("./Connect/ConversationRelay")
    assert found is not None
    assert found.attrib["url"] == "wss://x/relay"
    assert [item.attrib["code"] for item in found] == ["multi", "es-US", "en-US"]
    assert found.attrib["ttsLanguage"] == "en-US"


def test_waits_are_measured_from_the_moment_the_caller_stops() -> None:
    now = [0.0]
    watch = Stopwatch(lambda: now[0])

    def at(seconds: float) -> Stopwatch:
        now[0] = seconds
        return watch

    at(1).speaker("agentSpeaking", True)  # El saludo no es una respuesta.
    at(4).speaker("clientSpeaking", False)
    at(4.5).prompted()
    at(4.8).replied(filler=True)
    at(5.0).speaker("agentSpeaking", True)
    at(5.1).speaker("agentSpeaking", True)
    at(5.3).replied()
    at(5.9).replied()
    assert watch.answers == [800]
    assert watch.waits == [Wait(confirm=500, think=300, speak=200)]
    assert "total 1000 ms" in watch.summary()


def test_twilio_says_who_is_speaking() -> None:
    message = relay.INBOUND.validate_json('{"type":"info","name":"agentSpeaking","value":"on"}')
    assert isinstance(message, relay.Info)
    assert (message.name, message.on) == ("agentSpeaking", True)


@pytest.mark.parametrize(
    ("handoff", "human", "verb"),
    [("{}", "+15005550009", "Dial"), ("", "+15005550009", "Hangup"), ("{}", None, "Hangup")],
)
def test_after_the_session(handoff: str, human: str | None, verb: str) -> None:
    with client(human=human) as http:
        form = {"CallSid": "CA1"} | ({"HandoffData": handoff} if handoff else {})
        reply = http.post("/voice/after", data=form, headers=signed("/voice/after", form))
        assert ET.fromstring(reply.text)[0].tag == verb


def test_a_failed_session_is_opened_again_and_then_a_person_takes_it() -> None:
    form = {"CallSid": "CA1", "SessionStatus": "failed", "CallStatus": "in-progress"}
    with client(human="+15005550009") as http:

        def after(path: str) -> ET.Element:
            reply = http.post(path, data=form, headers=signed(path, form))
            assert reply.status_code == 200
            return ET.fromstring(reply.text)[0]

        assert after("/voice/after").attrib["action"].endswith("/voice/after?retry=1")
        assert after("/voice/after?retry=1").attrib["action"].endswith("?retry=2")
        assert after("/voice/after?retry=2").tag == "Dial"
        form["CallStatus"] = "completed"
        assert after("/voice/after").tag == "Hangup"


def test_phone_never_enters_the_case() -> None:
    ref = caller("+15005550006", "secreto")
    assert ref.phone_masked == "***0006"
    assert "5005550006" not in json.dumps(ref.model_dump())
    assert ref == caller("+15005550006", "secreto") != caller("+15005550006", "otro")


def test_models_come_from_the_environment() -> None:
    assert models({}).models == {"fast": "claude-haiku-5-5", "capable": "claude-sonnet-5-6"}
    assert models({"KORO_MODEL_CAPABLE": "otro"}).models["capable"] == "otro"
    assert tiers({"KORO_CAPABLE_ROLES": "dispatch, agenda"}, PACK) == {
        "dispatch": "capable", "agenda": "capable",
    }  # fmt: skip
    with pytest.raises(ValueError, match="despacho"):
        tiers({"KORO_CAPABLE_ROLES": "despacho"}, PACK)


def signed(path: str, form: dict[str, str]) -> dict[str, str]:
    return {"x-twilio-signature": _sign(URL + path, form)}


def _sign(url: str, form: dict[str, str]) -> str:
    """Escrita aparte del código que se prueba."""
    import base64
    import hmac

    text = url + "".join(k + v for k, v in sorted(form.items()))
    return base64.b64encode(hmac.digest(TOKEN.encode(), text.encode(), "sha1")).decode()


@pytest.mark.anyio
@pytest.mark.parametrize("pack_id", sorted(p.parent.name for p in PACKS_DIR.glob("*/pack.yaml")))
async def test_the_server_opens_with_every_pack(pack_id: str) -> None:
    def opened() -> AbstractAsyncContextManager[Services]:
        return open_services(
            brain=ScriptedBrain([]), understanding=AlwaysALeak(), env={"KORO_PACK": pack_id}
        )

    pack = load_pack(PACKS_DIR / pack_id)
    async with local_server(opened) as url, call(url) as phone:
        await phone.wait_for(pack.manifest.specialists[0].display_name)


@pytest.mark.anyio
async def test_an_unknown_pack_says_which_ones_exist() -> None:
    with pytest.raises(ValueError, match="roadside"):
        async with open_services(brain=ScriptedBrain([]), env={"KORO_PACK": "../secret"}):
            pass


def ring(http: TestClient, sender: str = "+15005550006", to: str = "") -> ET.Element:
    form = {"CallSid": "CA1", "From": sender, "To": to}
    reply = http.post("/voice", data=form, headers=signed("/voice", form))
    assert reply.status_code == 200
    return ET.fromstring(reply.text)


def test_each_number_has_a_daily_limit() -> None:
    with client(human="+15005550009", calls_per_day=2) as http:
        assert [ring(http)[0].tag for _ in range(3)] == ["Connect", "Connect", "Say"]
        refused = ring(http)
        assert "911" in str(refused[0].text)
        assert refused[-1].tag == "Dial"
        assert ring(http, "+15005550001")[0].tag == "Connect"
        # Un número oculto es el mismo para todos: tiene más cupo.
        assert [ring(http, "anonymous")[0].tag for _ in range(9)] == ["Connect"] * 8 + ["Say"]


def test_without_a_limit_per_number_the_total_still_holds() -> None:
    with client(calls_per_day=0, calls_total=7) as http:
        assert [ring(http)[0].tag for _ in range(8)] == ["Connect"] * 7 + ["Say"]


def test_a_refused_number_does_not_use_up_the_total() -> None:
    with client(calls_per_day=1, calls_total=2) as http:
        assert [ring(http)[0].tag for _ in range(4)] == ["Connect", "Say", "Say", "Say"]
        assert ring(http, "+15005550001")[0].tag == "Connect"


def test_the_switch_and_the_busy_line_do_not_open_a_session() -> None:
    with client(off=True) as http:
        assert [item.tag for item in ring(http)] == ["Say", "Say", "Hangup"]
    with client(max_calls=0) as http:
        assert ring(http)[0].tag == "Say"


@pytest.mark.anyio
async def test_the_count_lives_in_redis() -> None:
    redis = FakeAsyncRedis()
    assert [await RedisCounter(redis).add("20270104:c_1") for _ in range(2)] == [1, 2]
    assert await redis.ttl("koro:calls:20270104:c_1") > 0


@pytest.mark.anyio
async def test_the_dialed_number_chooses_the_sector() -> None:
    env = {"TWILIO_NUMBER_ROADSIDE": "+15005550001", "TWILIO_NUMBER_MUNICIPAL": "+15005550002"}
    brain = ScriptedBrain([])
    async with open_services(brain=brain, understanding=AlwaysALeak(), env=env) as found:

        @asynccontextmanager
        async def opened() -> AsyncIterator[Services]:
            yield found

        async with local_server(opened) as url:
            for number, name in (("+15005550001", "Bruno"), ("+15005550002", "Vera"), ("", "Sol")):
                async with call(url, to=number) as phone:
                    await phone.wait_for(name)


def test_two_sectors_cannot_share_a_number() -> None:
    env = {"TWILIO_NUMBER_ROADSIDE": "+15005550001", "TWILIO_NUMBER_MUNICIPAL": "+15005550001"}
    with pytest.raises(ValueError, match="ya es de municipal"):
        dialed_packs(env)


@pytest.mark.anyio
@pytest.mark.skipif("KORO_TEST_DATABASE_URL" not in os.environ, reason="sin Postgres de prueba")
async def test_a_known_caller_is_remembered() -> None:
    env = {"DATABASE_URL": os.environ["KORO_TEST_DATABASE_URL"]}

    def opened() -> AbstractAsyncContextManager[Services]:
        return open_services(brain=ScriptedBrain([]), understanding=AlwaysALeak(), env=env)

    async with local_server(opened) as url, call(url, "+15005550042") as phone:
        await phone.wait_for("virtual assistant")
        await phone.say("buenas, necesito ayuda")
        await phone.wait_for("¿Me lo repites?")
    async with local_server(opened) as url, call(url, "+15005550042") as phone:
        await phone.wait_for("asistente virtual")


@pytest.mark.anyio
async def test_without_a_reachable_database_the_server_still_opens() -> None:
    env = {"DATABASE_URL": "postgresql://postgres@127.0.0.1:1/postgres"}
    async with open_services(
        brain=ScriptedBrain([]), understanding=AlwaysALeak(), env=env
    ) as found:
        assert found.history is None


def test_slow_speech_uses_a_model_that_accepts_speed() -> None:
    assert relay.speak_as("es", "abc")["voice"] == "abc-v4"
    assert relay.speak_as("es", "abc", "slow")["voice"] == "abc-flash_v2_5-0.85_0.5_0.75"
