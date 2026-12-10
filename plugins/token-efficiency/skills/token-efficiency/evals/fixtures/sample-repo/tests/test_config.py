from config import load_config


def test_defaults():
    config = load_config()
    assert config["timeout"] == 10
    assert config["retries"] == 3


def test_overrides():
    config = load_config({"timeout": 5})
    assert config["timeout"] == 5
