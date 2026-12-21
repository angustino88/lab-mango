"""Seed the "E/E test lab 5S" template, version 1, published (docs/proposals/five-s-audit.md, Appendix A).

Created only when no template with this code exists, so a deleted seed is not recreated. Reverse removes the
seed only while no audit uses it.
"""

from django.db import migrations
from django.utils import timezone

TEMPLATE_CODE = "ee-test-lab"

# (pillar, prompt, weight, is_critical, photo_rule, auto_source, guidance)
CHECKS = (
    (
        "sort",
        "Only equipment needed for current work is on benches; idle devices returned or tagged",
        2,
        False,
        "on_low",
        "none",
        "Count each idle device on a bench that has no tag and no current job.",
    ),
    (
        "sort",
        "No unused cables, adapters, broken parts or packaging on benches or floor",
        1,
        False,
        "on_low",
        "none",
        "Count each loose cable, adapter, broken part or box that is not in use.",
    ),
    (
        "sort",
        "Prototype ECUs and harnesses are labelled with owner and project",
        2,
        False,
        "on_low",
        "none",
        "Count each prototype ECU or harness without an owner and project label.",
    ),
    (
        "sort",
        "Personal items are in lockers, not on benches",
        1,
        False,
        "on_low",
        "none",
        "Count each personal item (bag, jacket, food, drink) on a bench.",
    ),
    (
        "sort",
        "Red-tag area has nothing past its decision date",
        1,
        False,
        "on_low",
        "previous_fixes",
        "Count each red-tagged item past its decision date.",
    ),
    (
        "set_in_order",
        "Every device is in its recorded place",
        2,
        False,
        "on_low",
        "placement",
        "Count each device found somewhere other than its recorded place.",
    ),
    (
        "set_in_order",
        "Shelves, drawers and tool boards are labelled; shadow boards complete",
        1,
        False,
        "on_low",
        "none",
        "Count each unlabelled shelf or drawer and each empty shadow without a note.",
    ),
    (
        "set_in_order",
        "Cables routed and tied; no trip hazards; no chained power strips",
        3,
        True,
        "on_low",
        "none",
        "Count each untied cable run, trip hazard and power strip plugged into another strip.",
    ),
    (
        "set_in_order",
        "Bench and room QR labels present and readable",
        1,
        False,
        "on_low",
        "none",
        "Count each missing or unreadable QR label.",
    ),
    (
        "set_in_order",
        "Common tools within reach; any item found in 30 seconds",
        1,
        False,
        "on_low",
        "none",
        "Pick three items; count each one not found within 30 seconds.",
    ),
    (
        "shine",
        "Bench tops, ESD mats and floor free of dust, solder residue and debris",
        2,
        False,
        "on_low",
        "none",
        "Count each bench or floor area with dust, solder residue or debris.",
    ),
    (
        "shine",
        "Equipment vents, fans and screens clean",
        1,
        False,
        "on_low",
        "none",
        "Count each device with blocked vents, dusty fans or dirty screens.",
    ),
    (
        "shine",
        "Bins emptied; e-waste and batteries in the right containers",
        3,
        True,
        "on_low",
        "none",
        "Count each full bin and each piece of e-waste or battery in the wrong container.",
    ),
    (
        "shine",
        "Cleaning schedule posted and signed for this period",
        1,
        False,
        "on_low",
        "none",
        "Count each missing signature on this period's cleaning schedule.",
    ),
    (
        "shine",
        "ESD mats and wrist straps tested and in date",
        2,
        False,
        "on_low",
        "none",
        "Count each mat or strap that is untested or out of date.",
    ),
    (
        "standardize",
        "Bench layout matches its reference photo",
        1,
        False,
        "on_low",
        "none",
        "Count each difference from the bench's reference photo.",
    ),
    (
        "standardize",
        "Labels, colour codes and floor markings consistent across the room",
        1,
        False,
        "on_low",
        "none",
        "Count each label, colour code or floor marking that breaks the room's standard.",
    ),
    (
        "standardize",
        "Setup documents and SOPs are one scan away",
        1,
        False,
        "on_low",
        "none",
        "Count each bench whose setup document or SOP cannot be reached from its QR label.",
    ),
    (
        "standardize",
        "Emergency stop, extinguisher, exits and safety signs visible and unobstructed",
        3,
        True,
        "always",
        "none",
        "Count each emergency stop, extinguisher, exit or sign that is blocked or hidden.",
    ),
    (
        "standardize",
        "Calibration stickers in date on measuring equipment",
        2,
        False,
        "on_low",
        "calibration",
        "Count each measuring device with a missing or expired calibration sticker.",
    ),
    (
        "sustain",
        "Fixes from the last audit are closed and still held",
        2,
        False,
        "on_low",
        "previous_fixes",
        "Count each fix from the last audit that is open or has slipped back.",
    ),
    (
        "sustain",
        "Audit done on schedule",
        1,
        False,
        "on_low",
        "schedule",
        "Score 5 when on schedule; take one point off for each week late.",
    ),
    (
        "sustain",
        "Target owner and team know their 5S roles",
        1,
        False,
        "on_low",
        "none",
        "Ask two people; count each one who cannot say their 5S role.",
    ),
    (
        "sustain",
        "Daily five-minute tidy happens and is signed",
        1,
        False,
        "on_low",
        "none",
        "Count each missing day on this period's tidy sheet.",
    ),
    (
        "sustain",
        "Score steady or rising over the last three audits",
        1,
        False,
        "on_low",
        "trend",
        "Count each drop in total score over the last three audits.",
    ),
)


def seed_template(apps, schema_editor):
    FiveSTemplate = apps.get_model("labs", "FiveSTemplate")
    FiveSTemplateVersion = apps.get_model("labs", "FiveSTemplateVersion")
    FiveSCheck = apps.get_model("labs", "FiveSCheck")
    if FiveSTemplate.objects.filter(code=TEMPLATE_CODE).exists():
        return
    template = FiveSTemplate.objects.create(
        code=TEMPLATE_CODE,
        name="E/E test lab 5S",
        description="Default 5S checklist for E/E test rooms, stations and benches.",
        target_kinds=["room", "station", "bench"],
        is_active=True,
    )
    version = FiveSTemplateVersion.objects.create(
        template=template,
        version=1,
        status="published",
        good_from=80,
        poor_below=60,
        photo_threshold=2,
        require_overview_photo=True,
        published_at=timezone.now(),
    )
    positions: dict[str, int] = {}
    rows = []
    for pillar, prompt, weight, is_critical, photo_rule, auto_source, guidance in CHECKS:
        positions[pillar] = positions.get(pillar, 0) + 1
        rows.append(
            FiveSCheck(
                version=version,
                pillar=pillar,
                position=positions[pillar],
                prompt=prompt,
                guidance=guidance,
                weight=weight,
                photo_rule=photo_rule,
                is_critical=is_critical,
                auto_source=auto_source,
            )
        )
    FiveSCheck.objects.bulk_create(rows)


def remove_template(apps, schema_editor):
    FiveSTemplate = apps.get_model("labs", "FiveSTemplate")
    FiveSAudit = apps.get_model("labs", "FiveSAudit")
    template = FiveSTemplate.objects.filter(code=TEMPLATE_CODE).first()
    if template is None or FiveSAudit.objects.filter(template_version__template=template).exists():
        return
    for version in template.versions.all():
        version.checks.all().delete()
        version.delete()
    template.delete()


class Migration(migrations.Migration):
    dependencies = [("labs", "0002_five_s_audit")]

    operations = [migrations.RunPython(seed_template, remove_template)]
