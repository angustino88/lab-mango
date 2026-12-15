from core.labs.features.keys import public


def test_public_surface():
    assert sorted(public.__all__) == ["KeyBookingPolicy", "booking_policy", "can_manage_keys", "list_key_loans"]
    for name in public.__all__:
        assert getattr(public, name)
