"""Proof that this application wrote a rule and its present state, like ``request_mac`` of a command.

Whoever can only write to the database can neither make up a rule, nor change one, nor bring a paused or ended one back
to life. A hash kept in the same database cannot stop somebody who saved an earlier row and writes that one back.
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from datetime import UTC, datetime

from django.utils.crypto import constant_time_compare, salted_hmac

from core.agents.models import SoftwareRule, SoftwareRuleComputer


def rule_mac(rule: SoftwareRule, named: Iterable[SoftwareRuleComputer]) -> str:
    value = [
        str(rule.pk),
        rule.package_name,
        rule.version,
        rule.scope,
        rule.created_by_id,
        _text(rule.created_at),
        sorted([item.equipment_id, item.is_test] for item in named),
        rule.is_paused,
        _text(rule.resumed_at),
        _text(rule.ended_at),
    ]
    return salted_hmac("core.agents.software_rules.request", json.dumps(value), algorithm="sha256").hexdigest()


def is_genuine(rule: SoftwareRule, named: Iterable[SoftwareRuleComputer]) -> bool:
    named = list(named)
    # Copies for the database constraint; they follow from the rule and are not in the hash.
    is_consistent = all(
        item.package_key == rule.package_name.lower() and item.is_active == (rule.ended_at is None) for item in named
    )
    return is_consistent and constant_time_compare(rule.request_mac, rule_mac(rule, named))


def _text(moment: datetime | None) -> str:
    return moment.astimezone(UTC).isoformat() if moment else ""


__all__ = ["is_genuine", "rule_mac"]
