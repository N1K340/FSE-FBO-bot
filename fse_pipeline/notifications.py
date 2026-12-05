# fse_pipeline/notifications.py
from discord import SyncWebhook, Embed
from fse_pipeline.config import settings

def send_fbo_embed(embed: Embed):
    """Delivers the constructed embed to the FBO Discord channel."""
    webhook = SyncWebhook.from_url(settings.fbohook_url)
    webhook.send(embed=embed)

def send_mx_embed(embed: Embed):
    """Delivers the constructed embed to the Mainteancne Discord channel."""
    webhook = SyncWebhook.from_url(settings.mxhook_url)
    webhook.send(embed=embed)

def send_alert_embed(embed: Embed):
    """Delivers system alerts to the Maintenance Discord channel safely."""
    try:
        webhook = SyncWebhook.from_url(settings.mxhook_url)
        webhook.send(embed=embed)
    except Exception as e:
        print(f"⚠️ Failed to send Discord alert webhook: {e}")