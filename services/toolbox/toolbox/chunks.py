"""Splits text into pieces small enough to be about one thing."""

from dataclasses import dataclass
from uuid import UUID

MAX_CHARACTERS = 700


@dataclass(frozen=True, slots=True)
class Chunk:
    id: str
    kind: str
    source_id: str
    product_id: UUID | None
    title: str
    text: str


def split(
    kind: str, source_id: str, title: str, text: str, product_id: UUID | None = None
) -> list[Chunk]:
    return [
        Chunk(f"{kind}:{source_id}:{number}", kind, source_id, product_id, title, piece)
        for number, piece in enumerate(_pieces(text))
    ]


def _pieces(text: str) -> list[str]:
    """Fills each piece with whole paragraphs. Only a paragraph that is too long is cut."""
    pieces = [""]
    for paragraph in text.split("\n\n"):
        for start in range(0, len(paragraph), MAX_CHARACTERS):
            part = paragraph[start : start + MAX_CHARACTERS].strip()
            if pieces[-1] and len(pieces[-1]) + len(part) > MAX_CHARACTERS:
                pieces.append("")
            pieces[-1] = f"{pieces[-1]}\n\n{part}".strip()
    return [piece for piece in pieces if piece]
