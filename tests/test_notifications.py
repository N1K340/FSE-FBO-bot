# tests/test_notifications.py
from unittest.mock import MagicMock

import pytest

from fse_pipeline import notifications


@pytest.mark.parametrize(
    ("fn_name", "expected_url"),
    [
        ("send_fbo_embed", "https://discord.invalid/fbo"),
        ("send_mx_embed", "https://discord.invalid/mx"),
        ("send_alert_embed", "https://discord.invalid/mx"),
    ],
)
def test_webhook_routing(monkeypatch, isolate_settings, fn_name, expected_url):
    response = MagicMock()
    post_mock = MagicMock(return_value=response)
    monkeypatch.setattr(notifications.requests, "post", post_mock)

    embed = MagicMock(title="Test Report")
    embed.to_dict.return_value = {"title": "Test Report", "color": 0x3498DB}

    getattr(notifications, fn_name)(embed)

    post_mock.assert_called_once_with(
        expected_url,
        json={"embeds": [{"title": "Test Report", "color": 0x3498DB}]},
        timeout=10,
    )
    response.raise_for_status.assert_called_once()


@pytest.mark.parametrize(
    "fn_name", ["send_fbo_embed", "send_mx_embed", "send_alert_embed"]
)
def test_webhook_exceptions_are_swallowed(monkeypatch, fn_name):
    monkeypatch.setattr(
        notifications.requests,
        "post",
        MagicMock(side_effect=RuntimeError("webhook down")),
    )
    # Must not raise
    getattr(notifications, fn_name)(MagicMock())
