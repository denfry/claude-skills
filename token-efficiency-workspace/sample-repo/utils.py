"""Assorted helpers."""

import json


def parse_json_safe(raw):
    # TODO: log parse failures once we add a logging module
    try:
        return json.loads(raw)
    except ValueError:
        return None


def chunk(items, size):
    # TODO: raise ValueError if size <= 0
    for i in range(0, len(items), size):
        yield items[i:i + size]
