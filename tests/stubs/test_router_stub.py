"""The Router stub asks /internal/changes for the first version it has not applied yet (QRY-5 `version_min`)."""

from tools.stubs.router import StubRouter


def test_changes_sends_the_version_after_the_cursor_and_advances_it(monkeypatch):
    router = StubRouter("http://backend.invalid", "token")
    router.cursors["users"] = {"epoch": "e", "version": 7}
    sent = []

    def fake_request(path, params=None):
        sent.append((path, params))
        return {"data": {"mode": "delta", "version": 9, "changes": []}}

    monkeypatch.setattr(router, "_request", fake_request)

    router.changes("users", wait=0, limit=10)

    assert sent == [("/internal/changes/users", {"version_min": 8, "epoch": "e", "limit": 10, "wait": 0})]
    assert router.cursors["users"]["version"] == 9
