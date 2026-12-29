"""Lo que suena si ningún modelo dio una respuesta que pase. Solo dice lo comprobado."""

import re

from koro.agreement import ORDERS
from koro.contracts import TurnInput
from koro.contracts.common import HandoffTarget, Language

PHRASES: dict[str, dict[Language, str]] = {
    # El modelo vio un peligro que no está en safety.yaml: no hay frase propia de ese caso.
    "emergency": {
        "es": "Esto puede ser una emergencia. Si alguien corre peligro, llama al 911 ahora. "
        "Te paso con una persona.",
        "en": "This may be an emergency. If anyone is in danger, call 911 now. I'm connecting you "
        "to a person.",
        "fr": "C'est peut-être une urgence. Si quelqu'un est en danger, appelez le 911 "
        "tout de suite. Je vous passe quelqu'un.",
        "de": "Das könnte ein Notfall sein. Wenn jemand in Gefahr ist, rufen Sie jetzt "
        "sofort 911 an. Ich verbinde Sie mit einem Menschen.",
        "ja": "緊急事態かもしれません。危険な状況にある方がいる場合は、"
        "今すぐ911に電話してください。"
        "オペレーターにおつなぎします。",
        "ru": "Возможно, это экстренная ситуация. Если кому-то грозит опасность, звоните "
        "911 прямо сейчас. Соединяю вас с живым оператором.",
        "ko": "응급 상황일 수 있어요. 위험한 분이 계시면 지금 바로 911에 전화하세요. 상담원에게 "
        "연결해 드릴게요.",
        "pl": "To może być nagły wypadek. Jeśli komuś grozi niebezpieczeństwo, proszę "
        "natychmiast zadzwonić pod 911. Łączę z pracownikiem.",
        "no": "Dette kan være en nødsituasjon. Hvis noen er i fare, ring 911 nå. Jeg setter "
        "deg over til en person.",
        "zh": "这可能是紧急情况。如果有人有危险，请马上拨打 911。我现在帮您转接人工。",
    },
    "offer": {
        "es": "¿Quieres que te pase con una persona?",
        "en": "Would you like me to connect you to a person?",
        "fr": "Voulez-vous que je vous passe quelqu'un ?",
        "de": "Möchten Sie, dass ich Sie mit einem Menschen verbinde?",
        "ja": "オペレーターにおつなぎしましょうか？",
        "ru": "Соединить вас с живым оператором?",
        "ko": "상담원에게 연결해 드릴까요?",
        "pl": "Czy połączyć z pracownikiem?",
        "no": "Vil du at jeg skal sette deg over til en person?",
        "zh": "需要我帮您转接人工吗？",
    },
    "technician_pending": {
        "es": "Todavía espero la respuesta del técnico. Te aviso apenas confirme.",
        "en": "I'm still waiting for the technician to answer. I'll let you know once they do.",
        "fr": "J'attends toujours la réponse du technicien. Je vous préviens dès que je l'ai.",
        "de": "Ich warte noch auf Antwort vom technischen Dienst. Sobald ich eine habe, "
        "sage ich Ihnen Bescheid.",
        "ja": "技術担当者からの返答を、まだ待っているところです。返答があり次第、"
        "お知らせしますね。",
        "ru": "Всё ещё жду ответа от техника. Сообщу вам, как только он ответит.",
        "ko": "아직 기사님 답을 기다리고 있어요. 답이 오면 바로 알려 드릴게요.",
        "pl": "Nadal czekam na odpowiedź technika. Dam znać, gdy tylko się odezwie.",
        "no": "Jeg venter fortsatt på svar fra teknikeren. Jeg sier fra så snart jeg har "
        "fått svar.",
        "zh": "我还在等技术员答复。一有答复，我就告诉您。",
    },
    "technician_failed": {
        "es": "El técnico de turno no contestó. Te paso con una persona para que siga con tu caso.",
        "en": "The on-call technician didn't answer. I'm passing you to a person who can take it "
        "from here.",
        "fr": "Le technicien d'astreinte n'a pas répondu. Je vous passe quelqu'un qui "
        "pourra prendre le relais.",
        "de": "Der technische Bereitschaftsdienst hat sich nicht gemeldet. Ich verbinde "
        "Sie mit einem Menschen, der ab hier übernehmen kann.",
        "ja": "当番の技術担当者が電話に出ませんでした。ここからはオペレーターが引き継ぎますので、お"
        "つなぎしますね。",
        "ru": "Дежурный техник не ответил. Соединяю вас с живым оператором, который сможет "
        "помочь дальше.",
        "ko": "당직 기사님이 전화를 안 받으셨어요. 이어서 도와드릴 수 있는 상담원에게 "
        "연결해 드릴게요.",
        "pl": "Technik dyżurny nie odebrał. Łączę z pracownikiem, który może dalej poprowadzić "
        "tę sprawę.",
        "no": "Teknikeren på vakt svarte ikke. Jeg setter deg over til en person som kan "
        "ta det videre herfra.",
        "zh": "值班技术员没有接电话。我帮您转接人工，接着为您处理。",
    },
    "order_failed": {
        "es": "No pude confirmar que tu solicitud quedara registrada. Te paso con una persona "
        "para que siga con tu caso.",
        "en": "I couldn't confirm that your request went through. I'm passing you to a person who "
        "can take it from here.",
        "fr": "Je n'ai pas pu confirmer que votre demande a bien été enregistrée. Je vous "
        "passe quelqu'un qui pourra prendre le relais.",
        "de": "Ich konnte nicht bestätigen, dass Ihre Anfrage durchgegangen ist. Ich verbinde "
        "Sie mit einem Menschen, der ab hier übernehmen kann.",
        "ja": "ご依頼が受け付けられたかどうか、確認が取れませんでした。ここからはオペレーターが引き"
        "継ぎますので、おつなぎしますね。",
        "ru": "Мне не удалось подтвердить, что ваша заявка прошла. Соединяю вас с живым "
        "оператором, который сможет помочь дальше.",
        "ko": "요청이 제대로 접수됐는지 확인이 안 됐어요. 이어서 도와드릴 수 있는 상담원에게 "
        "연결해 드릴게요.",
        "pl": "Nie udało mi się potwierdzić, że zgłoszenie zostało przyjęte. Łączę z pracownikiem, "
        "który może dalej poprowadzić tę sprawę.",
        "no": "Jeg fikk ikke bekreftet at forespørselen din gikk gjennom. Jeg setter deg "
        "over til en person som kan ta det videre herfra.",
        "zh": "我没能确认您的请求是否提交成功。我帮您转接人工，接着为您处理。",
    },
    "sms_failed": {
        "es": "El mensaje no se pudo entregar. Te paso con una persona para que te dé los datos.",
        "en": "The message couldn't be delivered. I'm passing you to a person who can give you the "
        "details.",
        "fr": "Le message n'a pas pu être remis. Je vous passe quelqu'un qui pourra vous "
        "donner les informations.",
        "de": "Die Nachricht konnte nicht zugestellt werden. Ich verbinde Sie mit einem "
        "Menschen, der Ihnen die Einzelheiten geben kann.",
        "ja": "メッセージをお届けできませんでした。詳しい内容はオペレーターがご案内しますので、おつ"
        "なぎしますね。",
        "ru": "Сообщение не удалось доставить. Соединяю вас с живым оператором, который "
        "сможет сообщить вам все данные.",
        "ko": "문자가 전송되지 않았어요. 자세한 내용을 알려 드릴 수 있는 상담원에게 연결해 "
        "드릴게요.",
        "pl": "Nie udało się dostarczyć wiadomości. Łączę z pracownikiem, który może podać "
        "szczegóły.",
        "no": "Meldingen kom ikke fram. Jeg setter deg over til en person som kan gi deg "
        "informasjonen.",
        "zh": "短信没能送达。我帮您转接人工，把具体信息告诉您。",
    },
    "pending": {
        "es": "Sigo en eso. Te digo cómo quedó apenas lo compruebe.",
        "en": "I'm still working on it. I'll tell you how it went once I've checked.",
        "fr": "Je m'en occupe encore. Je vous dis ce qu'il en est dès que j'ai vérifié.",
        "de": "Ich bin noch dran. Sobald ich es geprüft habe, sage ich Ihnen, wie es gelaufen ist.",
        "ja": "まだ対応を進めているところです。確認が取れましたら、結果をお伝えしますね。",
        "ru": "Я ещё занимаюсь этим. Как только проверю, скажу, что получилось.",
        "ko": "아직 처리 중이에요. 확인되면 어떻게 됐는지 말씀드릴게요.",
        "pl": "Nadal się tym zajmuję. Powiem, jak poszło, gdy tylko to sprawdzę.",
        "no": "Jeg holder fortsatt på med det. Jeg sier fra hvordan det gikk når jeg har sjekket.",
        "zh": "我还在处理。等我核实好了，就告诉您结果。",
    },
    "more": {
        "es": "¿Hay algo más que quieras contarme?",
        "en": "Is there anything else you'd like to tell me?",
        "fr": "Est-ce qu'il y a autre chose que vous aimeriez me dire ?",
        "de": "Möchten Sie mir sonst noch etwas sagen?",
        "ja": "ほかに何か、お話しになりたいことはありますか？",
        "ru": "Хотите рассказать что-нибудь ещё?",
        "ko": "더 하고 싶은 말씀 있으세요?",
        "pl": "Czy jest coś jeszcze, o czym warto mi powiedzieć?",
        "no": "Er det noe mer du vil fortelle meg?",
        "zh": "您还有什么想告诉我的吗？",
    },
    "virtual": {
        "es": "Soy un asistente virtual, y sigo contigo. ¿Qué necesitas?",
        "en": "I'm a virtual assistant, and I'm still with you. What do you need?",
        "fr": "Je suis une assistance virtuelle, et je suis toujours avec vous. De quoi "
        "avez-vous besoin ?",
        "de": "Ich bin eine virtuelle Assistenz und weiterhin für Sie da. Was brauchen Sie?",
        "ja": "私はバーチャルアシスタントです。このままお話を伺いますね。どのようなご用件でしょうか"
        "？",
        "ru": "Я виртуальный ассистент, и я по-прежнему с вами. Чем помочь?",
        "ko": "저는 가상 어시스턴트예요. 계속 듣고 있어요. 무엇을 도와드릴까요?",
        "pl": "Tu wirtualny asystent, nadal jestem na linii. W czym mogę pomóc?",
        "no": "Jeg er en virtuell assistent, og jeg er her fortsatt. Hva trenger du hjelp med?",
        "zh": "我是虚拟助手，我还在线上陪着您。请问您需要什么？",
    },
    "repeat": {
        "es": "Perdona, quiero estar seguro de entenderte. ¿Me lo repites, por favor?",
        "en": "Sorry, I want to be sure I understood you. Could you say that again, please?",
        "fr": "Pardon, je veux être sûr de bien comprendre. Pouvez-vous répéter, s'il vous plaît ?",
        "de": "Entschuldigung, ich möchte Sie richtig verstehen. Können Sie das bitte wiederholen?",
        "ja": "申し訳ありません。正しく理解したいので、もう一度お願いできますか？",
        "ru": "Простите, я хочу правильно вас понять. Повторите, пожалуйста.",
        "ko": "죄송합니다. 정확히 이해하고 싶습니다. 다시 말씀해 주시겠어요?",
        "pl": "Przepraszam, chcę dobrze zrozumieć. Czy może Pan lub Pani powtórzyć?",
        "no": "Beklager, jeg vil være sikker på at jeg forstår. Kan du gjenta det?",
        "zh": "抱歉，我想确认我理解正确。请您再说一遍，好吗？",
    },
}
"""Solo es y en están revisadas; las demás esperan a un hablante nativo (CA-07)."""


def emergency(turn: TurnInput) -> str:
    """Vacío si no hay frase en ese idioma: ahí decide el protocolo de seguridad."""
    return PHRASES["emergency"].get(turn.case.language, "")


def offer(turn: TurnInput, said: str) -> str:
    """Pregunta en lugar de “te paso con una persona”. Vacío si anunciaba a otro especialista."""
    if not re.search(r"\b(person|persona|alguien|someone|human|humano)\b", said, re.I):
        return ""
    return PHRASES["offer"].get(turn.case.language, "")


def fallback(turn: TurnInput, reasons: tuple[str, ...]) -> tuple[str, HandoffTarget | None]:
    last = {item.tool: item.result.status for item in turn.tool_results}
    call = last.get("llamar_tecnico")
    if "claims_human" in reasons:
        key = "virtual"
    elif turn.specialist == "technician_outbound":
        key = "repeat"
    elif any(last.get(tool) in ("error", "timeout") for tool in ORDERS):
        key = "order_failed"
    elif call == "pending":
        key = "technician_pending"
    elif call in ("error", "timeout"):
        key = "technician_failed"
    elif turn.specialist in ("dispatch", "registry") and last.get("enviar_sms") in (
        "error",
        "timeout",
    ):
        key = "sms_failed"
    elif "pending" in last.values():
        key = "pending"
    elif reasons == ("needs_person",):
        key = "offer"
    elif turn.recent_turns and turn.recent_turns[-1].speaker == "koro":
        key = "more"  # Nadie dijo nada nuevo: pedir que repita no tiene sentido.
    else:
        key = "repeat"
    phrases = PHRASES[key]
    if turn.case.language not in phrases:
        key, phrases = "repeat", PHRASES["repeat"]
    return phrases[turn.case.language], "human" if key.endswith("_failed") else None
