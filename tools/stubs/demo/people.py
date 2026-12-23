"""Who appears in the demo: the personas of ``personas.json`` and the colleagues of ``data/people.json``."""

from __future__ import annotations

from typing import Any

from tools.stubs import identities
from tools.stubs.common import load_personas
from tools.stubs.demo.timeline import DATA_DIR

PEOPLE_FILE = DATA_DIR / "people.json"

People = dict[str, Any]  # key -> user


def colleague_keys() -> list[str]:
    """People nobody signs in as, so the demo may act for them at any moment."""
    return list(load_personas(PEOPLE_FILE).personas)


class DemoUnavailable(RuntimeError):
    """The demo cannot be built on this backend right now."""


def ensure_people() -> People:
    """Create or converge everyone in the demo and return the active ones by key."""
    from django.conf import settings
    from django.contrib.auth import get_user_model

    if settings.BACKEND_ID != load_personas().get("fiona").backend:
        raise DemoUnavailable(f"the personas in the demo are not seeded on BACKEND_ID={settings.BACKEND_ID!r}.")
    found: People = {}
    for manifest in (load_personas(), load_personas(PEOPLE_FILE)):
        identities.seed(manifest)
        usernames = {persona.username: key for key, persona in manifest.personas.items()}
        for user in get_user_model().objects.filter(username__in=usernames, is_active=True):
            found[usernames[user.get_username()]] = user
    return found
