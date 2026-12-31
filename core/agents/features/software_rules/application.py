"""Keep software on lab computers at the version an operator chose, without anyone asking for each update.

The rule says what a computer should have. ``apply_rule`` compares that with what the computers report and puts a job
in the queue of those that differ, are online and not in use; from there on it is an ordinary software job.

Race guards (write-safety section 2):
- apply, pause and end lock the rule row, so an ended rule starts nothing, and two workers start one job.
- create: ``Idempotency-Key``; ``software_rule_one_for_all_per_package`` and
  ``software_rule_one_per_computer_and_package`` keep two rules from pulling one computer in two directions.
Lock order: the rule, then the computers it names, then jobs, then their commands. No rule is locked while a job or an
agent is held, and neither a computer nor its agent while a job is: an agent's report holds the computer and waits for
the agent, and the start of a job holds the agent and waits for the job. ``lock_for_key_share`` therefore takes early
what the foreign keys of ``SoftwareRuleComputer`` would take at commit.
"""

from __future__ import annotations

import logging
from typing import Any
from uuid import UUID

from celery.exceptions import SoftTimeLimitExceeded
from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import ErrorDetail

from core.agents.features.commands.public import commands_enabled
from core.agents.features.software.public import PROTECTED_PACKAGES, offered_packages, offered_releases
from core.agents.features.software_jobs.public import (
    MAX_RULE_JOBS_AT_ONCE,
    cancel_jobs_for_new_rule,
    cancel_rule_jobs,
    queue_rule_jobs,
)
from core.agents.models import AgentIdentity, SoftwareRule, SoftwareRuleComputer, SoftwareRuleScope
from core.common.db.locks import lock_for_key_share
from core.common.db.transactions import atomic_command
from core.common.domain.errors import ValidationFailed

from .contracts import MAX_RULE_COMPUTERS, CreateSoftwareRuleInput
from .exceptions import SoftwareRuleEnded, SoftwareRuleNotFound, SoftwareRuleNotInForce, SoftwareRuleOverlap
from .proof import is_genuine, rule_mac
from .queries import RuleComputerState, RuleProblem, due_computers, evaluate, list_software_rules

logger = logging.getLogger(__name__)


@atomic_command(
    SoftwareRuleOverlap,
    constraints=("software_rule_one_for_all_per_package", "software_rule_one_per_computer_and_package"),
    message=SoftwareRuleOverlap.default_message,
)
def create_software_rule(command: CreateSoftwareRuleInput, *, actor: Any) -> SoftwareRule:
    """Make a rule. With ``replaces_id`` that rule ends in the same step; it must still be in force."""
    package_name, version, equipment_ids = _validate(command)
    previous = None
    if command.replaces_id is not None:
        previous = SoftwareRule.objects.select_for_update().filter(pk=command.replaces_id).first()
        if previous is None:
            raise ValidationFailed(details={"replaces_id": ErrorDetail("No such rule.", code="does_not_exist")})
        if previous.ended_at is not None:
            raise SoftwareRuleEnded()
    carried = _carried_over(previous, command, package_name) if previous else {}
    is_test_of = {equipment_id: agent_id in command.test_agent_ids for agent_id, equipment_id in equipment_ids.items()}
    is_test_of |= carried
    lock_for_key_share(_equipment_model(), is_test_of)
    if previous is not None:
        _mark_ended(previous, actor)
    now = timezone.now()
    rule = SoftwareRule(
        package_name=package_name,
        version=version,
        scope=command.scope,
        created_by=actor,
        created_at=now,
        updated_by=actor,
        updated_at=now,
    )
    named = [
        SoftwareRuleComputer(
            rule=rule,
            equipment_id=equipment_id,
            is_test=is_test,
            package_key=package_name.lower(),
        )
        for equipment_id, is_test in sorted(is_test_of.items())
    ]
    rule.request_mac = rule_mac(rule, named)
    rule.save()
    SoftwareRuleComputer.objects.bulk_create(named)
    if named or previous is not None:
        cancel_jobs_for_new_rule(
            rule, replaces_id=previous.pk if previous else None, equipment_ids=list(is_test_of), actor=actor
        )
    logger.info(
        "software_rule.created",
        extra={
            "rule_id": str(rule.pk),
            "actor_id": actor.pk,
            "package_name": package_name,
            "computers": len(named),
            "carried_over": len(carried),
            "replaces_id": str(command.replaces_id or ""),
        },
    )
    _apply_after_commit(rule.pk)
    return rule


@transaction.atomic
def set_rule_paused(rule_id: UUID, *, is_paused: bool, actor: Any) -> SoftwareRule:
    """Pause or resume. Pausing also takes back the jobs no computer has begun. Repeating it is a no-op."""
    rule = _lock(rule_id)
    if rule.ended_at is not None:
        raise SoftwareRuleNotInForce()
    if rule.is_paused == is_paused:
        return rule
    _change(rule, actor, is_paused=is_paused, resumed_at=rule.resumed_at if is_paused else timezone.now())
    if is_paused:
        cancel_rule_jobs(rule.pk, actor=actor)
    else:
        _apply_after_commit(rule.pk)
    logger.info(
        "software_rule.paused" if is_paused else "software_rule.resumed",
        extra={"rule_id": str(rule.pk), "actor_id": actor.pk},
    )
    return rule


@transaction.atomic
def end_software_rule(rule_id: UUID, *, actor: Any) -> SoftwareRule:
    """End the rule. The computers keep what they have; jobs no computer has begun are taken back. Repeating it is a
    no-op."""
    rule = _lock(rule_id)
    if rule.ended_at is None:
        _end(rule, actor)
    return rule


def apply_rules() -> int:
    """Start the updates every rule asks for. Bounded per rule; safe to run twice."""
    if not commands_enabled():
        return 0
    rules = list(list_software_rules().filter(is_paused=False))
    found = evaluate(rules)
    started = 0
    for rule in rules:
        if found[rule.pk].problem == RuleProblem.NOT_SAVED_HERE:
            logger.error("software_rule.not_saved_here", extra={"rule_id": str(rule.pk)})
        if not due_computers(found[rule.pk]):
            continue
        try:
            started += apply_rule(rule.pk)
        except SoftTimeLimitExceeded:
            raise
        except Exception:  # one rule's problem must not stop the others; the schedule tries again
            logger.exception("software_rule.apply_failed", extra={"rule_id": str(rule.pk)})
    return started


@transaction.atomic
def apply_rule(rule_id: UUID) -> int:
    """Put a job in the queue of the rule's computers that need one now, at most ``MAX_RULE_JOBS_AT_ONCE`` at a time."""
    if not commands_enabled():
        return 0
    if SoftwareRule.objects.select_for_update(skip_locked=True).filter(pk=rule_id).first() is None:
        return 0
    rule = list_software_rules().filter(pk=rule_id, is_paused=False).first()
    if rule is None:
        return 0
    status = evaluate([rule])[rule.pk]
    at_work = sum(bool(item.open_job) and item.state == RuleComputerState.UPDATING for item in status.computers)
    agent_ids = [item.agent_id for item in due_computers(status)[: max(0, MAX_RULE_JOBS_AT_ONCE - at_work)]]
    if not agent_ids:
        return 0
    queue_rule_jobs(rule, agent_ids=agent_ids, version=status.target_version)
    logger.info(
        "software_rule.applied",
        extra={"rule_id": str(rule.pk), "version": status.target_version, "computers": len(agent_ids)},
    )
    return len(agent_ids)


def _change(rule: SoftwareRule, actor: Any, **values: Any) -> None:
    """Change the state of a locked rule. One that was not genuine before does not become so by this."""
    named = list(rule.computers.all())
    was_genuine = is_genuine(rule, named)
    values |= {"updated_by": actor, "updated_at": timezone.now()}
    for field, value in values.items():
        setattr(rule, field, value)
    if was_genuine:
        rule.request_mac = rule_mac(rule, named)
    rule.save(update_fields=[*values, "request_mac"])


def _lock(rule_id: UUID) -> SoftwareRule:
    rule = SoftwareRule.objects.select_for_update().filter(pk=rule_id).first()
    if rule is None:
        raise SoftwareRuleNotFound()
    return rule


def _end(rule: SoftwareRule, actor: Any) -> None:
    _mark_ended(rule, actor)
    cancel_rule_jobs(rule.pk, actor=actor)


def _carried_over(previous: SoftwareRule, command: CreateSoftwareRuleInput, package_name: str) -> dict[int, bool]:
    """The computers of the replaced rule that have no active agent now, by equipment, and whether each is a test
    computer. Nobody can choose them, so an edit keeps them instead of dropping them unseen."""
    if previous.package_name.lower() != package_name.lower():
        return {}
    named = list(previous.computers.all())
    if not is_genuine(previous, named):
        return {}  # somebody may have added them in the database; saving must not vouch for them
    active = AgentIdentity.objects.filter(
        equipment_id__in=[item.equipment_id for item in named], state=AgentIdentity.State.ACTIVE
    )
    with_agent = set(active.values_list("equipment_id", flat=True))
    # Without test computers in the request: the operator removed them, unless there was none they could have named.
    keeps_tests = not command.version and (
        bool(command.test_agent_ids) or not any(item.is_test and item.equipment_id in with_agent for item in named)
    )
    kept = {item.equipment_id: item.is_test and keeps_tests for item in named if item.equipment_id not in with_agent}
    if command.scope == SoftwareRuleScope.SELECTED and previous.scope == SoftwareRuleScope.SELECTED:
        return kept
    return {equipment_id: is_test for equipment_id, is_test in kept.items() if is_test}


def _equipment_model() -> Any:
    return SoftwareRuleComputer._meta.get_field("equipment").related_model


def _mark_ended(rule: SoftwareRule, actor: Any) -> None:
    _change(rule, actor, ended_at=timezone.now(), ended_by=actor)
    rule.computers.update(is_active=False)
    logger.info("software_rule.ended", extra={"rule_id": str(rule.pk), "actor_id": actor.pk})


def _apply_after_commit(rule_id: UUID) -> None:
    def enqueue() -> None:
        from .tasks import apply_software_rule_task

        apply_software_rule_task.delay(str(rule_id))

    transaction.on_commit(enqueue, robust=True)  # the schedule applies it when the broker takes no message


def _validate(command: CreateSoftwareRuleInput) -> tuple[str, str, dict[int, int]]:
    """The package and version as the repository spells them, and the equipment of each agent. Raises ``ValidationFailed`` with every problem."""
    errors: dict[str, Any] = {}
    name, version = command.package_name.lower(), command.version.lower()
    package = offered_packages([name]).get(name)
    if name in PROTECTED_PACKAGES:
        errors["package_name"] = f"{command.package_name} cannot be changed here."
    elif package is None:
        errors["package_name"] = "This package is not in the repository."
    release = offered_releases([(name, version)]).get((name, version)) if version else None
    if version and release is None and "package_name" not in errors:
        errors["version"] = "The repository has no such version that can be installed."
    chosen, tests = set(command.agent_ids), set(command.test_agent_ids)
    if command.scope == SoftwareRuleScope.SELECTED:
        if not chosen:
            errors["agent_ids"] = "Choose at least one computer."
        elif tests - chosen:
            errors["test_agent_ids"] = "Choose the test computers among the computers of the rule."
    elif chosen:
        errors["agent_ids"] = "Only for chosen computers."
    if tests and version:
        errors["test_agent_ids"] = "Only for a rule that follows the newest version."
    if len(chosen | tests) > MAX_RULE_COMPUTERS:
        errors["agent_ids"] = f"At most {MAX_RULE_COMPUTERS} computers."
    active = AgentIdentity.objects.filter(pk__in=chosen | tests, state=AgentIdentity.State.ACTIVE)
    known = dict(active.values_list("pk", "equipment_id"))
    for field, given in (("agent_ids", chosen), ("test_agent_ids", tests)):
        if given - known.keys() and field not in errors:
            unknown = ", ".join(map(str, sorted(given - known.keys())))
            errors[field] = ErrorDetail(f"No active agent: {unknown}.", code="does_not_exist")
    if errors or package is None:
        raise ValidationFailed(details=errors)
    return package.name, release[1] if release else "", known


__all__ = [
    "apply_rule",
    "apply_rules",
    "create_software_rule",
    "end_software_rule",
    "set_rule_paused",
]
