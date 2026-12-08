"""Parse, compose and merge entry descriptions (spec section 8).

A description is free text with category labels, for example
`Meetings: standup. Analysis: ADO 1234`. This module splits the text into
category sections and writes the sections back as one text.

The functions take the category list as an argument. A category is any
object with `name` and `aliases`. This module does not import `config.py`.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol

JOINER = "; "
_END_MARKS = (".", "?", "!")


class CategoryLike(Protocol):
    """The part of a category that this module reads."""

    @property
    def name(self) -> str: ...

    @property
    def aliases(self) -> Sequence[str]: ...


@dataclass(frozen=True)
class Category:
    """A local category for callers that do not have the config model."""

    name: str
    aliases: tuple[str, ...] = ()


def _collapse(text: str) -> str:
    """Change each run of whitespace and newlines to one space. Strip the ends."""
    return " ".join(text.split())


def _label_map(categories: Iterable[CategoryLike]) -> dict[str, str]:
    """Map each lower-case name and alias to the canonical category name."""
    labels: dict[str, str] = {}
    for category in categories:
        for label in (category.name, *category.aliases):
            low = label.strip().lower()
            if low:
                labels.setdefault(low, category.name)
    return labels


def _label_regex(labels: Mapping[str, str]) -> re.Pattern[str] | None:
    if not labels:
        return None
    # The longest label is first, so "Meetings" wins before "Meeting".
    ordered = sorted(labels, key=lambda label: (-len(label), label))
    choices = "|".join(re.escape(label) for label in ordered)
    return re.compile(rf"\b({choices})\s*:", re.IGNORECASE)


def _clean_segment(text: str) -> str:
    """Collapse the whitespace and remove the trailing dots of one segment."""
    return _collapse(text).rstrip(". ")


def parse(text: str, categories: Sequence[CategoryLike]) -> tuple[dict[str, list[str]], str]:
    """Split `text` into category sections.

    Return `(sections, leftover)`. `sections` maps each canonical category
    name to its list of segments, in config order. It has only the categories
    that have text. `leftover` is the text before the first label.
    """
    labels = _label_map(categories)
    regex = _label_regex(labels)
    matches = list(regex.finditer(text)) if regex else []
    if not matches:
        return {}, _collapse(text)

    leftover = _collapse(text[: matches[0].start()])
    found: dict[str, list[str]] = {}
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        segment = _clean_segment(text[match.end() : end])
        if segment:
            name = labels[match.group(1).lower()]
            found.setdefault(name, []).append(segment)

    sections = {c.name: found[c.name] for c in categories if c.name in found}
    return sections, leftover


def compose(
    sections: Mapping[str, Sequence[str]],
    categories: Sequence[CategoryLike],
    leftover: str = "",
) -> str:
    """Write the sections as one text, in config order.

    Each section that has text becomes `Name: text.`. The segments of one
    section are joined with `; `. A trailing `.`, `?` or `!` is not doubled.
    Leftover text goes first.
    """
    labels = _label_map(categories)
    by_name: dict[str, list[str]] = {}
    for key, segments in sections.items():
        name = labels.get(key.strip().lower())
        if name is None:
            raise ValueError(f"'{key}' is not a category name or alias")
        if isinstance(segments, str):
            segments = [segments]
        for segment in segments:
            clean = _collapse(segment)
            if clean:
                by_name.setdefault(name, []).append(clean)

    parts: list[str] = []
    lead = _collapse(leftover)
    if lead:
        parts.append(lead)
    for category in categories:
        segments = by_name.get(category.name)
        if not segments:
            continue
        body = JOINER.join(segments)
        if not body.endswith(_END_MARKS):
            body += "."
        parts.append(f"{category.name}: {body}")
    return " ".join(parts)


def merge(texts: Iterable[str], categories: Sequence[CategoryLike]) -> str:
    """Merge the descriptions of one day into one description.

    Parse each text. Join the segments of each category with `; `. Compose.
    The leftover texts go first, in the order of the entries, with one space
    between them.
    """
    merged: dict[str, list[str]] = {}
    leftovers: list[str] = []
    for text in texts:
        sections, leftover = parse(text, categories)
        if leftover:
            leftovers.append(leftover)
        for name, segments in sections.items():
            merged.setdefault(name, []).extend(segments)
    return compose(merged, categories, " ".join(leftovers))
