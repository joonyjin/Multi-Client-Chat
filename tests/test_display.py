from client.display import format_message


def test_format_ok():
    assert format_message({"type": "ok", "ref": "login"}) == "* login ok"


def test_format_error():
    msg = {"type": "error", "code": "NICK_TAKEN", "message": "nickname already in use"}
    assert format_message(msg) == "! NICK_TAKEN: nickname already in use"


def test_format_chat_message():
    msg = {"type": "msg", "room": "general", "from": "alice", "text": "hello", "ts": 1764201600}
    assert format_message(msg) == "[general] alice: hello"


def test_format_events():
    join = {"type": "event", "kind": "join", "room": "general", "nick": "bob"}
    leave = {"type": "event", "kind": "leave", "room": "general", "nick": "bob"}
    assert format_message(join) == "* bob joined general"
    assert format_message(leave) == "* bob left general"
