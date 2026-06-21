"""Turns a parsed Message into a Customer (name + normalised phone).

System/media noise and messages without a usable name and phone are skipped.
"""

from dataclasses import dataclass
from typing import Iterable, Iterator

from utils import (
    clean_line,
    find_phone,
    is_system_message,
    is_valid_customer,
    looks_like_name,
)
from .whatsapp_parser import Message

DEFAULT_SOURCE = "whatsapp"


@dataclass(frozen=True)
class Customer:
    name: str
    phone: str
    source: str = DEFAULT_SOURCE
    is_valid: bool = True


def parse_customer(message: Message, source: str = DEFAULT_SOURCE) -> Customer | None:
    if is_system_message(message.body):
        return None

    # Field order is inconsistent, so search the whole body for a phone.
    phone = find_phone(message.body)
    if not phone:
        return None

    name: str | None = None
    for raw_line in message.body.splitlines():
        candidate = clean_line(raw_line)
        if looks_like_name(candidate):
            name = candidate.strip(" .,")
            break
    if not name:
        return None

    return Customer(
        name=name,
        phone=phone,
        source=source,
        is_valid=is_valid_customer(name, phone),
    )


def parse_customers(
    messages: Iterable[Message], source: str = DEFAULT_SOURCE
) -> Iterator[Customer]:
    for message in messages:
        customer = parse_customer(message, source=source)
        if customer is not None:
            yield customer
