import pytest

from client.commands import CommandError, parse_command


@pytest.mark.parametrize(
    "line, expected",
    [
        ("/login alice", {"type": "login", "nick": "alice"}),
        ("/join general", {"type": "join", "room": "general"}),
        ("/leave general", {"type": "leave", "room": "general"}),
        ("/msg general hello", {"type": "msg", "room": "general", "text": "hello"}),
        ("/msg general a   b  c", {"type": "msg", "room": "general", "text": "a   b  c"}),
        ("/quit", {"type": "quit"}),
        ("/LOGIN alice", {"type": "login", "nick": "alice"}),
        ("   /join    general   ", {"type": "join", "room": "general"}),
    ],
)
def test_parse_valid_commands(line, expected):
    assert parse_command(line) == expected


@pytest.mark.parametrize(
    "line",
    [
        "",
        "   ",
        "hello",
        "/login",
        "/login a b",
        "/join",
        "/leave",
        "/msg",
        "/msg general",
        "/dance",
    ],
)
def test_parse_invalid_commands(line):
    with pytest.raises(CommandError):
        parse_command(line)
