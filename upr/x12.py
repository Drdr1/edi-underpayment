"""Minimal X12 reader: finds the separators from the ISA header and yields segments."""
from __future__ import annotations

from dataclasses import dataclass


class X12Error(ValueError):
    pass


@dataclass
class Transaction:
    kind: str                 # "837" or "835"
    segments: list[list[str]]
    component_sep: str


def el(seg: list[str], i: int) -> str:
    """Element i of a segment, or '' when the sender left it off the end."""
    return seg[i] if i < len(seg) else ""


def read_transactions(text: str) -> list[Transaction]:
    text = text.lstrip("﻿ \r\n\t")
    if not text.startswith("ISA") or len(text) < 106:
        raise X12Error("not an X12 interchange: no ISA header")
    # ISA is fixed width, so the three separators sit at known offsets.
    elem_sep, comp_sep, seg_term = text[3], text[104], text[105]
    segments = []
    for raw in text.split(seg_term):
        raw = raw.strip("\r\n")
        if raw.strip():
            segments.append(raw.split(elem_sep))
    out, current = [], None
    for seg in segments:
        if seg[0] == "ST":
            current = Transaction(el(seg, 1), [], comp_sep)
        elif seg[0] == "SE":
            if current is not None:
                out.append(current)
            current = None
        elif current is not None:
            current.segments.append(seg)
    if current is not None:
        raise X12Error("transaction set has ST without SE (truncated file?)")
    return out
