# fse_pipeline/notifications.py
from discord import SyncWebhook, Embed
from fse_pipeline.config import settings
from fse_pipeline.logger import logger


def send_fbo_embed(embed: Embed):
    """Delivers the constructed embed to the FBO Discord channel safely."""
    try:
        webhook = SyncWebhook.from_url(settings.fbohook_url)
        webhook.send(embed=embed)
        logger.info(f"📨 Sent FBO Discord embed: {embed.title}")
    except Exception as e:
        logger.error(f"⚠️ Failed to send FBO Discord webhook: {e}")


def send_mx_embed(embed: Embed):
    """Delivers the constructed embed to the Maintenance Discord channel safely."""
    try:
        webhook = SyncWebhook.from_url(settings.mxhook_url)
        webhook.send(embed=embed)
        logger.info(f"📨 Sent MX Discord embed: {embed.title}")
    except Exception as e:
        logger.error(f"⚠️ Failed to send MX Discord webhook: {e}")


def send_alert_embed(embed: Embed):
    """Delivers system alerts to the Maintenance Discord channel safely."""
    try:
        webhook = SyncWebhook.from_url(settings.mxhook_url)
        webhook.send(embed=embed)
        logger.info(f"📨 Sent Discord alert embed: {embed.title}")
    except Exception as e:
        logger.error(f"⚠️ Failed to send Discord alert webhook: {e}")
