"""Pure scoring (spec "Scoring", D3): N/A exclusion, null pillars, half-up rounding, band edges, critical cap."""

import pytest

from core.labs.features.five_s_audit.application.scoring import ScoredAnswer, band_for, pillar_percent, score_audit
from core.labs.models.auditing.five_s import PILLAR_ORDER


def answer(pillar="sort", score=5, weight=1, na=False, critical=False):
    return ScoredAnswer(
        pillar=pillar, score=None if na else score, not_applicable=na, weight=weight, is_critical=critical
    )


def test_pillar_percent_weights_scores_and_ignores_not_applicable():
    rows = [answer(score=5, weight=2), answer(score=0, weight=1), answer(na=True, weight=3)]
    assert pillar_percent(rows) == 67  # 100 * 10 / 15 = 66.67


def test_pillar_with_only_not_applicable_is_null_and_left_out_of_the_total():
    rows = [answer("sort", na=True)] + [answer(pillar, score=4) for pillar in PILLAR_ORDER[1:]]
    result = score_audit(rows, pillars=PILLAR_ORDER, good_from=80, poor_below=60)
    assert result.pillar_pct["sort"] is None
    assert result.total_pct == 80


def test_rounding_is_half_up():
    # 100 * 7 / 20 = 35.0; 100 * 9 / 40 = 22.5 -> 23 (banker's rounding would give 22)
    assert pillar_percent([answer(score=4, weight=1), answer(score=3, weight=1), answer(score=0, weight=2)]) == 35
    assert pillar_percent([answer(score=3, weight=3), answer(score=0, weight=5)]) == 23


@pytest.mark.parametrize(("total", "band"), [(59, "poor"), (60, "needs_work"), (79, "needs_work"), (80, "good")])
def test_band_edges(total, band):
    assert band_for(total, good_from=80, poor_below=60) == band


@pytest.mark.parametrize("score", [0, 2, 4])
def test_any_problem_on_a_critical_check_caps_a_good_band(score):
    rows = [answer(pillar, score=5) for pillar in PILLAR_ORDER for _ in range(4)]
    rows.append(answer("shine", score=score, critical=True))
    result = score_audit(rows, pillars=PILLAR_ORDER, good_from=80, poor_below=60)
    assert result.total_pct >= 80
    assert result.band == "needs_work"
    assert result.capped_by_critical is True


def test_a_clean_or_not_applicable_critical_check_does_not_cap():
    rows = [answer(pillar, score=5) for pillar in PILLAR_ORDER]
    rows += [answer("shine", score=5, critical=True), answer("shine", score=None, na=True, critical=True)]
    result = score_audit(rows, pillars=PILLAR_ORDER, good_from=80, poor_below=60)
    assert result.band == "good"
    assert result.capped_by_critical is False


def test_critical_cap_does_not_raise_a_poor_band_or_flag_it():
    rows = [answer(pillar, score=1) for pillar in PILLAR_ORDER] + [answer("shine", score=0, critical=True)]
    result = score_audit(rows, pillars=PILLAR_ORDER, good_from=80, poor_below=60)
    assert result.band == "poor"
    assert result.capped_by_critical is False
