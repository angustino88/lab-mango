"""The two checklists a new database starts with."""

from __future__ import annotations

import pytest

from core.labs.features.five_s_audit.application.scoring import ScoredAnswer, score_audit
from core.labs.features.five_s_audit.tests.factories import seed_template
from core.labs.models.auditing.five_s import FiveSPillar

pytestmark = pytest.mark.django_db


def checks(kind):
    return list(seed_template(kind).versions.get(status="published").checks.all())


def test_a_bench_checklist_asks_nothing_about_the_room():
    assert seed_template("station") == seed_template("bench") != seed_template("room")
    assert not any("exit" in check.prompt.lower() for check in checks("bench"))


@pytest.mark.parametrize("kind", ["room", "bench"])
def test_every_check_has_a_counting_rule_and_every_pillar_has_checks(kind):
    assert {check.pillar for check in checks(kind)} == set(FiveSPillar.values)
    assert all(check.guidance for check in checks(kind))
    assert all(check.weight == 3 for check in checks(kind) if check.is_critical)


@pytest.mark.parametrize("kind", ["room", "bench"])
def test_only_a_safety_problem_needs_a_photo(kind):
    version = seed_template(kind).versions.get(status="published")
    assert (version.photo_threshold, version.require_overview_photo) == (4, False)
    assert all(check.photo_rule == ("on_low" if check.is_critical else "never") for check in checks(kind))


@pytest.mark.parametrize("kind", ["room", "bench"])
def test_one_problem_on_any_safety_check_rules_out_good(kind):
    seeded = checks(kind)
    safety = [check for check in seeded if check.is_critical]
    assert safety
    for broken in safety:
        rows = [
            ScoredAnswer(
                c.pillar, 4 if c == broken else 5, not_applicable=False, weight=c.weight, is_critical=c.is_critical
            )
            for c in seeded
        ]
        result = score_audit(rows, pillars=tuple(FiveSPillar.values), good_from=80, poor_below=60)
        assert (result.band, result.capped_by_critical) == ("needs_work", True)
