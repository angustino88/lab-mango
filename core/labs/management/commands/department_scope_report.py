"""List what blocks enforcing department scope: resources and lab operators without a department."""

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from core.labs.features.base.department_readiness import department_scope_gaps


class Command(BaseCommand):
    help = (
        "List resources without a department and lab operators without an assigned department "
        "(docs/proposals/department-scope-within-a-workspace.md, rollout step 2)."
    )

    def add_arguments(self, parser):
        parser.add_argument("--check", action="store_true", help="Exit with an error while anything is listed.")

    def handle(self, *args, check: bool = False, **options):
        gaps = department_scope_gaps()
        enforced = getattr(settings, "LABS_DEPARTMENT_SCOPE_ENFORCED", False)
        self.stdout.write(f"Department scope enforced: {'yes' if enforced else 'no (refusals are only logged)'}")
        if gaps.resources:
            self.stdout.write(
                f"Resources without a department ({gaps.resource_total}); only administrators can change them:"
            )
            for item in gaps.resources:
                shown = ", ".join(item.samples)
                more = f" and {item.total - len(item.samples)} more" if item.total > len(item.samples) else ""
                self.stdout.write(f"  {item.kind}: {item.total} ({shown}{more})")
        else:
            self.stdout.write("Every resource has a department.")
        if gaps.operators:
            self.stdout.write(
                f"Lab coordinators without a department ({len(gaps.operators)}); they can change nothing:"
            )
            for username in gaps.operators:
                self.stdout.write(f"  {username}")
        else:
            self.stdout.write("Every lab coordinator has a department.")
        if check and not gaps.ready:
            raise CommandError("Department scope is not ready to enforce.")
