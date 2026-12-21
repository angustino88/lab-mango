"""Shared ordering expressions: checks and answers follow the fixed pillar order, then their position."""

from __future__ import annotations

from django.db.models import Case, IntegerField, Value, When

from core.labs.models.auditing.five_s import PILLAR_ORDER


def pillar_order(field: str = "pillar") -> Case:
    return Case(
        *(When(**{field: pillar}, then=Value(index)) for index, pillar in enumerate(PILLAR_ORDER)),
        default=Value(len(PILLAR_ORDER)),
        output_field=IntegerField(),
    )


__all__ = ["pillar_order"]
