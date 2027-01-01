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
    webhook_instance = MagicMock()
    from_url_mock = MagicMock(return_value=webhook_instance)
    monkeypatch.setattr(notifications.SyncWebhook, "from_url", from_url_mock)

    embed = MagicMock()
    getattr(notifications, fn_name)(embed)

    from_url_mock.assert_called_once_with(expected_url)
    webhook_instance.send.assert_called_once_with(embed=embed)


@pytest.mark.parametrize("fn_name", ["send_fbo_embed", "send_mx_embed", "send_alert_embed"])
def test_webhook_exceptions_are_swallowed(monkeypatch, fn_name):
    monkeypatch.setattr(
        notifications.SyncWebhook,
        "from_url",
        MagicMock(side_effect=RuntimeError("webhook down")),
    )
    # Must not raise
    getattr(notifications, fn_name)(MagicMock())
