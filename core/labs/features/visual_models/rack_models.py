"""Which library models are racks, and which sized rack shell fits a rack station.

A rack-kind station needs a model with 19-inch rails. Built-in models are known by ``reference_key``;
an uploaded model (no key) is trusted, because only its owner knows what it shows.
"""

from .reference_models import RACK_SHELLS

# Built-in models that are racks: the sized shells, the legacy shell, the open frames, the mobile HIL cart and
# the HIL cabinet, the wall cabinet and the relay frame.
RACK_MODEL_KEYS = frozenset(
    {
        *RACK_SHELLS,
        "server-rack",
        "open-frame-rack-12u",
        "wall-mount-rack-9u",
        "two-post-relay-rack-45u",
        "tabletop-rack-6u",
        "mobile-hil-rack-cart-16u",
        "hil-test-rack",
    }
)
SHELL_UNITS = (42, 45, 48)
SHELL_DEPTHS_MM = (1000, 1070, 1200)
DEFAULT_SHELL = "server-rack-42u-600x1200"


def sized_rack_shell_key(*, units: int | None = None, width_mm: int | None = None, depth_mm: int | None = None) -> str:
    """The sized shell closest to a rack's size: the smallest shell that holds ``units`` (48U at most), 800 mm
    wide (a network rack) from 700 mm, and the nearest depth. Unknown sizes take 42U, 600 mm and 1200 mm."""
    shell_units = next((size for size in SHELL_UNITS if units is None or units <= size), SHELL_UNITS[-1])
    width = 800 if width_mm is not None and width_mm >= 700 else 600
    depth = 1200 if depth_mm is None else min(SHELL_DEPTHS_MM, key=lambda size: (abs(size - depth_mm), -size))
    return f"{'network' if width == 800 else 'server'}-rack-{shell_units}u-{width}x{depth}"


def is_rack_model(reference_key: str) -> bool | None:
    """True for a built-in rack, False for any other built-in model, None for an uploaded model."""
    if not reference_key:
        return None
    return reference_key in RACK_MODEL_KEYS


def rack_model_warning(asset_name: str, reference_key: str) -> str | None:
    if is_rack_model(reference_key) is not False:
        return None
    return (
        f"'{asset_name}' is not a rack model, so this rack station shows no rails and no rack units. "
        f"Use a rack shell such as '{DEFAULT_SHELL}'."
    )
