"""Opt-in execution telemetry shared by SonaTools. No Maya/Qt imports here."""
from .client import Client, get_client

__all__ = ["Client", "get_client"]
