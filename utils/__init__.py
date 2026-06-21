"""Reusable, dependency-free utilities (text cleaning + phone normalization)."""

from .phone import normalize_phone, find_phone
from .text import (
    read_text,
    strip_invisibles,
    clean_line,
    is_system_message,
    looks_like_name,
)
from .validation import is_valid_phone, is_valid_name, is_valid_customer

__all__ = [
    "normalize_phone",
    "find_phone",
    "read_text",
    "strip_invisibles",
    "clean_line",
    "is_system_message",
    "looks_like_name",
    "is_valid_phone",
    "is_valid_name",
    "is_valid_customer",
]
