"""Splits a raw WhatsApp export into Message objects.

A message starts with a ``[date time] Sender:`` header and may span several
lines; following lines until the next header belong to the same body. Parsing is
a streaming generator so it scales to large exports.
"""

import re
from dataclasses import dataclass
from typing import Iterable, Iterator

from utils import strip_invisibles

_HEADER_RE = re.compile(
    r"^\[(?P<ts>\d{1,2}\.\s*\d{1,2}\.\s*\d{4}\.\s*\d{1,2}:\d{2}:\d{2})\]\s+"
    r"(?P<sender>[^:]+?):\s?(?P<body>.*)$"
)


@dataclass
class Message:
    timestamp: str
    sender: str
    body: str


def iter_messages(lines: Iterable[str]) -> Iterator[Message]:
    timestamp: str | None = None
    sender: str | None = None
    body_lines: list[str] = []

    def flush() -> Iterator[Message]:
        if sender is not None:
            yield Message(timestamp, sender.strip(), "\n".join(body_lines).strip())

    for raw_line in lines:
        line = strip_invisibles(raw_line).rstrip("\n")
        header = _HEADER_RE.match(line)
        if header:
            yield from flush()
            timestamp = header.group("ts")
            sender = header.group("sender")
            body_lines = [header.group("body")]
        elif sender is not None:
            body_lines.append(raw_line.rstrip("\n"))

    yield from flush()
