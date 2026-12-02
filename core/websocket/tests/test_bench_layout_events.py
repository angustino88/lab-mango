from asyncio import run
from unittest.mock import AsyncMock

import pytest

from core.websocket.features.monitoring_dashboard import handler


@pytest.mark.parametrize("can_read", [False, True])
def test_layout_events_require_dashboard_read(monkeypatch, can_read):
    async def events(_channel):
        yield {"event_type": "computer_status_change"}
        yield {"event_type": "bench_layout_updated", "data": {"bench_id": 12, "version": 2}}

    monkeypatch.setattr(handler.pubsub, "subscribe", events)
    monkeypatch.setattr(handler, "_can_read_bench_layouts", AsyncMock(return_value=can_read))
    send = AsyncMock()

    run(handler._listen_redis(send, "ws:monitoring:dashboard", 1))

    assert send.await_count == (2 if can_read else 1)
    assert "computer_status_change" in send.await_args_list[0].args[0]["text"]
