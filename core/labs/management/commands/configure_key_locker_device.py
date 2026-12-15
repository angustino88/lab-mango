"""Register a locker controller and its slot, tag and person mappings from a JSON document.

    python manage.py configure_key_locker_device mapping.json

See core/labs/features/keys/application/device_setup.py for the format. Secrets are not part of the document:
set them in the KEY_DEVICE_WEBHOOK_SECRETS environment variable.
"""

import json
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from core.common.domain.errors import DomainError
from core.labs.features.keys.public import configure_key_locker_device


class Command(BaseCommand):
    help = "Register a key locker controller and its identifier mappings from a JSON file."

    def add_arguments(self, parser) -> None:
        parser.add_argument("path", type=Path)

    def handle(self, *args, path: Path, **options) -> None:
        try:
            document = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise CommandError(f"Cannot read {path}: {exc}") from exc
        if not isinstance(document, dict):
            raise CommandError("The document must be a JSON object.")
        try:
            result = configure_key_locker_device(document)
        except DomainError as exc:
            raise CommandError(exc.message) from exc
        device = result.device
        self.stdout.write(
            f"Device {device.pk} ({device}) on {device.locker.name}, mode {device.mode}: "
            f"{result.slots} slots, {result.tags} tags, {result.persons} persons."
        )
