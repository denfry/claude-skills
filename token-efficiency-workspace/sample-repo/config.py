"""Configuration defaults for the API client."""

DEFAULT_TIMEOUT = 10
RETRY_COUNT = 3
MAX_CONNECTIONS = 20


def load_config(overrides=None):
    config = {
        "timeout": DEFAULT_TIMEOUT,
        "retries": RETRY_COUNT,
        "max_connections": MAX_CONNECTIONS,
    }
    if overrides:
        config.update(overrides)
    return config
