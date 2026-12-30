"""Store what one agent says is installed on its computer.

Race guard: the agent row is locked and must still hold the key that signed the request, as for every other agent
write. Each report replaces the one before it as a whole, so repeating a report changes nothing.
"""

from django.db import transaction
from django.utils import timezone

from core.agents.application import lock_current_identity
from core.agents.models import AgentIdentity, AgentSoftware

from ..contracts import RecordAgentSoftwareInput


@transaction.atomic
def record_agent_software(identity: AgentIdentity, report: RecordAgentSoftwareInput) -> AgentSoftware:
    lock_current_identity(identity)
    packages = {item.name.lower(): {"name": item.name, "version": item.version} for item in report.packages}
    software, _ = AgentSoftware.objects.update_or_create(
        agent=identity,
        defaults={
            "packages": [packages[key] for key in sorted(packages)],
            "chocolatey_version": report.chocolatey_version,
            "not_ready_reason": report.not_ready_reason,
            "reported_at": timezone.now(),
        },
    )
    return software


__all__ = ["record_agent_software"]
