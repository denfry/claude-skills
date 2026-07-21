"""Minimal API client built on top of config.py."""

from config import load_config


class ApiClient:
    def __init__(self, overrides=None):
        self.config = load_config(overrides)

    def request(self, path):
        # TODO: add exponential backoff between retries instead of a flat retry count
        for attempt in range(self.config["retries"]):
            response = self._send(path, timeout=self.config["timeout"])
            if response is not None:
                return response
        return None

    def _send(self, path, timeout):
        # placeholder network call
        return {"path": path, "timeout": timeout}
