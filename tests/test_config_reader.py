from pathlib import Path

import pytest

from ConfigRead.ConfigReader import Config, ConfigError, Debug, DingTalk, InputToken, Server, load_config


def _write_toml(path: Path, content: str) -> str:
    path.write_text(content, encoding="utf-8")
    return str(path)


def test_load_valid_config(tmp_path):
    cfg_path = _write_toml(
        tmp_path / "config.toml",
        """
[Server]
host = "127.0.0.1"
port = 8080

[Debug]
debug_mode = false
api_docs = false

[DingTalk]
enabled = false

[InputToken]
input_access_token = "body_secret_123456"
url_access_token = "path_key_123"
""",
    )
    cfg = load_config(cfg_path, apply_env=False)
    assert str(cfg.server.host) == "127.0.0.1"
    assert cfg.server.port == 8080
    assert cfg.input_token.require_input_token is True
    assert cfg.input_token.input_access_token == "body_secret_123456"
    assert cfg.input_token.url_access_token == "path_key_123"


def test_server_default_host_is_string_not_tuple():
    server = Server()
    assert str(server.host) == "0.0.0.0"
    assert server.port == 5000


@pytest.mark.parametrize("bad_port", [0, -1, 65536])
def test_invalid_port_rejected(tmp_path, bad_port):
    cfg_path = _write_toml(
        tmp_path / "config.toml",
        f"""
[Server]
port = {bad_port}

[InputToken]
input_access_token = "body_secret_123456"
""",
    )
    with pytest.raises(ConfigError, match="port"):
        load_config(cfg_path, apply_env=False)


def test_invalid_toml_syntax_raises_config_error(tmp_path):
    cfg_path = _write_toml(tmp_path / "broken.toml", "[Server\nbroken = true")
    with pytest.raises(ConfigError, match="TOML"):
        load_config(cfg_path, apply_env=False)


def test_auto_generate_config_when_missing(tmp_path):
    cfg_path = tmp_path / "nested" / "config.toml"
    cfg = load_config(cfg_path, apply_env=False)
    assert cfg_path.exists()
    assert isinstance(cfg, Config)
    assert len(cfg.input_token.input_access_token) == 64
    assert len(cfg.input_token.url_access_token) == 16


def test_dingtalk_disabled_when_credentials_missing(caplog):
    dt = DingTalk(enabled=True, access_token="", secret="abc")
    assert dt.enabled is False
    assert "access_token" in caplog.text

    dt2 = DingTalk(enabled=True, access_token="tok", secret=None)
    assert dt2.enabled is False
    assert "secret" in caplog.text


def test_input_token_modes_and_safety_guard():
    # Strict mode rejects blank input_access_token
    with pytest.raises(ValueError):
        InputToken(require_input_token=True, input_access_token="", url_access_token="ok")

    # URL-only mode works if url_access_token is present
    url_only = InputToken(require_input_token=False, input_access_token="", url_access_token="hook123")
    assert url_only.require_input_token is False

    # Reject leaving both auth mechanisms blank
    with pytest.raises(ValueError):
        InputToken(require_input_token=False, input_access_token="", url_access_token="")


def test_debug_legacy_typo_backward_compat(caplog):
    dbg = Debug.model_validate({"debug_mobe": True, "api_docs": False})
    assert dbg.debug_mode is True
    assert "debug_mobe" in caplog.text

    dbg_override = Debug.model_validate({"debug_mobe": True, "debug_mode": False})
    assert dbg_override.debug_mode is False


def test_env_overrides_and_sensitive_values(tmp_path, monkeypatch):
    cfg_path = _write_toml(
        tmp_path / "config.toml",
        """
[DingTalk]
enabled = false
access_token = ""
secret = ""

[InputToken]
input_access_token = "file_body_token"
url_access_token = "file_url_token"
""",
    )
    monkeypatch.setenv("PUSHCAT_INPUT_ACCESS_TOKEN", "env_body_token_999")
    monkeypatch.setenv("PUSHCAT_DINGTALK_ENABLED", "true")
    monkeypatch.setenv("PUSHCAT_DINGTALK_ACCESS_TOKEN", "dt_token_secret_123")
    monkeypatch.setenv("PUSHCAT_DINGTALK_SECRET", "SEC_ding_secret_456")

    cfg = load_config(cfg_path, apply_env=True)
    assert cfg.input_token.input_access_token == "env_body_token_999"
    assert cfg.dingtalk.enabled is True

    sensitive = cfg.sensitive_values()
    assert "env_body_token_999" in sensitive
    assert "dt_token_secret_123" in sensitive
    assert "SEC_ding_secret_456" in sensitive
    # Path routing token stays excluded per policy
    assert "file_url_token" not in sensitive
