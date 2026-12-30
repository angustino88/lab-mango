"""The command signature format is fixed by a golden vector that the agent repository checks too."""

import base64
import json
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from core.agents.features.commands import signing

VECTOR = json.loads((Path(__file__).parent / "command_signature_vector.json").read_text(encoding="utf-8"))


def test_message_bytes_match_the_golden_vector():
    assert signing.command_message(**VECTOR["fields"]).hex() == VECTOR["message_hex"]


def test_signature_and_public_key_match_the_golden_vector():
    key = Ed25519PrivateKey.from_private_bytes(bytes.fromhex(VECTOR["private_key_seed_hex"]))
    message = bytes.fromhex(VECTOR["message_hex"])

    assert signing.public_key_text(key.public_key()) == VECTOR["public_key"]
    assert base64.urlsafe_b64encode(key.sign(message)).rstrip(b"=").decode() == VECTOR["signature"]
    key.public_key().verify(base64.urlsafe_b64decode(VECTOR["signature"] + "=="), message)
