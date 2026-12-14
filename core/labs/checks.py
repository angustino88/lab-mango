"""Database checks for Labs (run by ``manage.py check --database default`` and before ``migrate``)."""

from django.conf import settings
from django.core.checks import Tags, Warning, register
from django.db import DatabaseError


@register(Tags.database)
def check_department_scope_ready(app_configs, databases=None, **kwargs):
    """Warn while department scope is enforced but resources or lab coordinators have no department."""
    if not databases or not getattr(settings, "LABS_DEPARTMENT_SCOPE_ENFORCED", False):
        return []
    from core.labs.features.base.department_readiness import department_scope_gaps

    try:
        gaps = department_scope_gaps(sample_size=0)
    except DatabaseError:
        return []  # Tables missing (before migrate): nothing to check yet.
    warnings = []
    if gaps.resource_total:
        warnings.append(
            Warning(
                f"{gaps.resource_total} resources have no department; only Lab Administrators can change them.",
                hint="Run manage.py department_scope_report and set their department.",
                id="labs.W101",
            )
        )
    if gaps.operators:
        warnings.append(
            Warning(
                f"{len(gaps.operators)} lab coordinators have no department and can change nothing department-owned.",
                hint="Assign departments in Django admin (Users › Department assignments).",
                id="labs.W102",
            )
        )
    return warnings
