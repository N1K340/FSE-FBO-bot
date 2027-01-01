# fse_pipeline/notifications.py
import requests

from fse_pipeline.config import settings
from fse_pipeline.logger import logger
from fse_pipeline.reporters import Embed


def _post_webhook(url: str, embed: Embed) -> None:
    """POSTs a single embed payload to a Discord webhook URL."""
    resp = requests.post(url, json={"embeds": [embed.to_dict()]}, timeout=10)
    resp.raise_for_status()


def send_fbo_embed(embed: Embed):
    """Delivers the constructed embed to the FBO Discord channel safely."""
    try:
        _post_webhook(settings.fbohook_url, embed)
        logger.info(f"📨 Sent FBO Discord embed: {embed.title}")
    except Exception as e:
        detail = (
            f"HTTP {e.response.status_code}"
            if isinstance(e, requests.HTTPError) and e.response is not None
            else type(e).__name__
        )
        logger.error(f"⚠️ Failed to send FBO Discord webhook: {detail}")


def send_mx_embed(embed: Embed):
    """Delivers the constructed embed to the Maintenance Discord channel safely."""
    try:
        _post_webhook(settings.mxhook_url, embed)
        logger.info(f"📨 Sent MX Discord embed: {embed.title}")
    except Exception as e:
        detail = (
            f"HTTP {e.response.status_code}"
            if isinstance(e, requests.HTTPError) and e.response is not None
            else type(e).__name__
        )
        logger.error(f"⚠️ Failed to send MX Discord webhook: {detail}")


def send_alert_embed(embed: Embed):
    """Delivers system alerts to the Maintenance Discord channel safely."""
    try:
        _post_webhook(settings.mxhook_url, embed)
        logger.info(f"📨 Sent Discord alert embed: {embed.title}")
    except Exception as e:
        detail = (
            f"HTTP {e.response.status_code}"
            if isinstance(e, requests.HTTPError) and e.response is not None
            else type(e).__name__
        )
        logger.error(f"⚠️ Failed to send Discord alert webhook: {detail}")
