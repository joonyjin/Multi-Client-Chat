"""Turn what the user types into protocol messages."""

HELP_TEXT = """\
Commands:
  /login <nick>        log in with a nickname
  /join <room>         join a room
  /leave <room>        leave a room
  /msg <room> <text>   send a message to a room
  /help                show this help
  /quit                disconnect and exit"""

_USAGE = {
    "/login": "usage: /login <nick>",
    "/join": "usage: /join <room>",
    "/leave": "usage: /leave <room>",
    "/msg": "usage: /msg <room> <text>",
}

# command -> (message type, name of its single argument)
_SINGLE_ARG = {
    "/login": ("login", "nick"),
    "/join": ("join", "room"),
    "/leave": ("leave", "room"),
}


class CommandError(Exception):
    """The user typed something that is not a valid command."""


def parse_command(line: str) -> dict:
    """Convert one line typed by the user into a protocol message."""
    line = line.strip()
    if not line:
        raise CommandError("empty input")
    if not line.startswith("/"):
        raise CommandError("commands start with '/'. Type /help for the list.")

    parts = line.split(maxsplit=1)
    name = parts[0].lower()
    rest = parts[1] if len(parts) > 1 else ""

    if name == "/quit":
        return {"type": "quit"}

    if name in _SINGLE_ARG:
        msg_type, field = _SINGLE_ARG[name]
        args = rest.split()
        if len(args) != 1:
            raise CommandError(_USAGE[name])
        return {"type": msg_type, field: args[0]}

    if name == "/msg":
        args = rest.split(maxsplit=1)
        if len(args) != 2:
            raise CommandError(_USAGE[name])
        return {"type": "msg", "room": args[0], "text": args[1]}

    raise CommandError(f"unknown command: {name}. Type /help for the list.")
