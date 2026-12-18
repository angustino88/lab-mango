"""Category labels and typical placement envelopes for the fourth reference batch.

The order is intentional. A keyboard drawer must match before a keyboard, and
a wall adapter before a generic power adapter. Sizes use bench coordinates.
"""

from typing import NamedTuple


class CategoryProfile(NamedTuple):
    key: str
    size_mm: tuple[int, int, int]  # width, depth, height
    labels: tuple[str, ...]


RACK_PROFILES = (
    CategoryProfile(
        "wall-mount-rack-9u",
        (600, 450, 500),
        ("wall mount rack", "wall mounted rack", "wall mount network cabinet", "9u wall rack"),
    ),
    CategoryProfile(
        "two-post-relay-rack-45u",
        (520, 380, 2134),
        ("two post relay rack", "two post rack", "2 post rack", "relay rack"),
    ),
    CategoryProfile("rack-cantilever-shelf-1u", (483, 400, 44), ("cantilever shelf", "rack shelf", "rack shelves")),
    CategoryProfile("rack-lockable-drawer-3u", (483, 450, 133), ("lockable drawer", "rack drawer", "rack drawers")),
    CategoryProfile(
        "rack-keyboard-drawer-1u", (483, 500, 44), ("keyboard drawer", "keyboard drawers", "rack keyboard tray")
    ),
    CategoryProfile(
        "rack-vertical-pdu-0u", (55, 60, 1800), ("vertical pdu", "vertical rack pdu", "0u pdu", "zero u pdu")
    ),
    CategoryProfile(
        "rack-cable-manager-1u", (483, 80, 44), ("rack cable manager", "horizontal cable manager", "finger duct")
    ),
    CategoryProfile("rack-fan-tray-1u", (483, 350, 44), ("fan tray", "fan trays")),
)

STORAGE_PROFILES = (
    CategoryProfile(
        "smart-key-cabinet-50",
        (700, 190, 850),
        (
            "50 key cabinet",
            "50 key smart cabinet",
            "smart key cabinet 50",
            "key cabinet 50",
            "key cabinet with 50 keys",
        ),
    ),
    CategoryProfile(
        "mechanical-key-cabinet-48",
        (300, 80, 400),
        ("mechanical key cabinet", "48 key cabinet", "key cabinet 48", "key cabinet with hook board"),
    ),
    CategoryProfile("smart-key-cabinet-20", (673, 230, 622), ("smart key cabinet", "key cabinet", "key cabinets")),
    CategoryProfile("smart-asset-locker-12", (900, 500, 1850), ("asset locker", "asset lockers")),
    CategoryProfile(
        "laptop-charging-cart-16", (700, 550, 1000), ("laptop charging cart", "charging cart", "charging carts")
    ),
    CategoryProfile("esd-stackable-tote", (600, 400, 220), ("esd tote", "stackable tote", "stackable totes")),
    CategoryProfile(
        "esd-component-organizer",
        (330, 215, 55),
        ("component organizer", "component organiser", "component organizers"),
    ),
    CategoryProfile("smd-reel-tower", (400, 400, 1200), ("reel tower", "reel storage tower")),
    CategoryProfile("rolling-hard-case", (560, 230, 360), ("rolling hard case", "rolling case")),
    CategoryProfile(
        "lithium-battery-safe-cabinet",
        (600, 600, 1100),
        ("lithium battery cabinet", "battery safe cabinet", "battery charging safe", "lithium battery safe"),
    ),
    CategoryProfile(
        "esd-louvre-bin-wall",
        (1000, 200, 1000),
        ("louvre bin wall", "louver bin wall", "louvre panel with hanging bins", "bin wall"),
    ),
    CategoryProfile("esd-garment-locker", (900, 450, 1800), ("garment locker", "smock locker", "garment lockers")),
    CategoryProfile(
        "co2-fire-extinguisher", (260, 180, 650), ("co2 extinguisher", "fire extinguisher", "fire extinguishers")
    ),
)

DESK_PROFILES = (
    CategoryProfile(
        "compact-keyboard",
        (355, 130, 35),
        ("compact keyboard", "compact keyboards", "tenkeyless keyboard", "tkl keyboard"),
    ),
    CategoryProfile("full-size-keyboard", (440, 135, 35), ("keyboard", "keyboards")),
    CategoryProfile("optical-mouse", (66, 120, 38), ("mouse", "mice")),
    CategoryProfile(
        "wall-plug-dc-adapter",
        (48, 75, 40),
        ("wall plug dc adapter", "wall plug adapter", "wall power adapter", "dc adapter"),
    ),
    CategoryProfile("desktop-power-brick", (150, 70, 35), ("power brick", "power bricks", "desktop power adapter")),
    CategoryProfile(
        "usb-c-power-adapter", (66, 66, 30), ("power adapter", "power adapters", "power adaptor", "laptop charger")
    ),
    CategoryProfile("usb-c-dock", (200, 80, 28), ("usb c dock", "usb c docks", "docking station", "docking stations")),
    CategoryProfile("multiport-gan-charger", (72, 72, 32), ("gan charger", "multiport charger", "multiport chargers")),
    CategoryProfile("monitor-webcam", (95, 26, 44), ("webcam", "webcams", "web camera")),
    CategoryProfile("barcode-scanner-stand", (82, 114, 184), ("barcode scanner", "barcode scanners")),
    CategoryProfile("desktop-rfid-reader", (100, 70, 20), ("rfid reader", "rfid badge reader", "rfid readers")),
    CategoryProfile("desktop-kvm-switch", (220, 110, 45), ("kvm switch", "kvm switches")),
    CategoryProfile("portable-monitor", (360, 10, 230), ("portable monitor", "portable monitors")),
    CategoryProfile(
        "dual-monitor-arm",
        (900, 300, 480),
        ("dual monitor arm", "dual monitor desk arm", "monitor arms", "monitor arm"),
    ),
    CategoryProfile("desktop-ups-tower", (100, 370, 230), ("desktop ups", "tower ups", "ups tower")),
    CategoryProfile("cable-extension-reel", (290, 200, 330), ("extension reel", "cable reel", "cable reels")),
    CategoryProfile("din-rail-power-supply", (63, 114, 125), ("din rail power supply", "din rail psu")),
)


def profile_words(profiles: tuple[CategoryProfile, ...]) -> tuple[tuple[frozenset[str], str], ...]:
    """Allow human labels and the normalized model key, including its unit or bay count."""
    return tuple((frozenset((*item.labels, item.key.replace("-", " "))), item.key) for item in profiles)


BATCH_4_PROFILES = RACK_PROFILES + STORAGE_PROFILES + DESK_PROFILES
BATCH_4_WORDS = profile_words(BATCH_4_PROFILES)
SIZE_BY_KEY = {item.key: item.size_mm for item in BATCH_4_PROFILES}
