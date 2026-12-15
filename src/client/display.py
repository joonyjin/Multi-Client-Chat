"""Turn decoded server messages into lines for the terminal."""


def format_message(message: dict) -> str:
    msg_type = message["type"]
    if msg_type == "ok":
        return f"* {message['ref']} ok"
    if msg_type == "error":
        return f"! {message['code']}: {message['message']}"
    if msg_type == "msg":
        return f"[{message['room']}] {message['from']}: {message['text']}"
    if msg_type == "event":
        verb = "joined" if message["kind"] == "join" else "left"
        return f"* {message['nick']} {verb} {message['room']}"
    raise ValueError(f"unknown message type: {msg_type}")
