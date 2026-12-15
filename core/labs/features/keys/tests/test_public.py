from core.labs.features.keys import public


def test_public_surface():
    assert sorted(public.__all__) == [
        "DeviceSetupResult",
        "KeyBookingPolicy",
        "booking_policy",
        "can_manage_keys",
        "configure_key_locker_device",
        "list_key_loans",
        "sign_simulator_webhook",
    ]
    for name in public.__all__:
        assert getattr(public, name)
