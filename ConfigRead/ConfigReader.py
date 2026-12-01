import logging
import os
import secrets
import tomllib
from enum import Enum
from pathlib import Path
from typing import Any, Optional

from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator
from pydantic.networks import IPvAnyAddress

logger = logging.getLogger("ConfigReader")

current_dir = Path(__file__).parent
config_template_file = current_dir / "config_template.toml"


class ConfigError(ValueError):
    """Raised when the configuration file is syntactically invalid or fails validation."""


class LogLevel(str, Enum):
    DEBUG = "DEBUG"
    INFO = "INFO"
    WARNING = "WARNING"
    ERROR = "ERROR"
    CRITICAL = "CRITICAL"


class LoggingConfig(BaseModel):
    log_dir: str = "logs"
    console_level: LogLevel = LogLevel.INFO
    file_level: LogLevel = LogLevel.INFO
    retention_days: int = Field(default=30, ge=1)

    @field_validator("console_level", "file_level", mode="before")
    @classmethod
    def normalize_level(cls, value: Any) -> Any:
        if isinstance(value, str):
            return value.strip().upper()
        return value


class Users(BaseModel):
    user_url: str = ""
    user_id: int = 0
    user_name: str = ""


class Server(BaseModel):
    host: IPvAnyAddress = "0.0.0.0"
    port: int = Field(default=5000, ge=1, le=65535)


class DingTalk(BaseModel):
    enabled: bool = False
    access_token: Optional[str] = None
    secret: Optional[str] = None

    @model_validator(mode="after")
    def validate_token_if_enabled(self) -> "DingTalk":
        if self.enabled:
            missing: list[str] = []
            if not self.access_token or not self.access_token.strip():
                missing.append("access_token")
            if not self.secret or not self.secret.strip():
                missing.append("secret")
            if missing:
                logger.error(
                    "DingTalk 已启用但缺少 %s，功能将被自动禁用。请在 [DingTalk] 或环境变量中补全配置。",
                    ", ".join(missing),
                )
                self.enabled = False
        return self


class InputToken(BaseModel):
    require_input_token: bool = True
    input_access_token: str = ""
    url_access_token: str = ""

    @model_validator(mode="after")
    def validate_auth_settings(self) -> "InputToken":
        if self.require_input_token and not self.input_access_token.strip():
            raise ValueError(
                "require_input_token 为 true 时，InputToken.input_access_token 不能为空"
            )
        if not self.require_input_token and not self.url_access_token.strip():
            raise ValueError(
                "require_input_token 为 false 时，必须配置非空的 InputToken.url_access_token"
            )
        return self


class Debug(BaseModel):
    api_docs: bool = False
    debug_mode: bool = False

    @model_validator(mode="before")
    @classmethod
    def handle_legacy_typo(cls, data: Any) -> Any:
        if isinstance(data, dict) and "debug_mobe" in data:
            legacy_value = data.pop("debug_mobe")
            if "debug_mode" not in data:
                logger.warning(
                    "检测到旧配置项 Debug.debug_mobe，已按 debug_mode 处理；请尽快修改为 Debug.debug_mode。"
                )
                data["debug_mode"] = legacy_value
        return data


class Config(BaseModel):
    user: Users = Field(default_factory=Users)
    server: Server = Field(default_factory=Server)
    debug: Debug = Field(default_factory=Debug)
    dingtalk: DingTalk = Field(default_factory=DingTalk)
    logging: LoggingConfig = Field(default_factory=LoggingConfig)
    input_token: InputToken

    def sensitive_values(self) -> list[str]:
        """Return secrets that must always be masked in logs (excludes path routing key)."""
        candidates = [
            self.input_token.input_access_token,
            self.dingtalk.access_token or "",
            self.dingtalk.secret or "",
        ]
        return [value for value in candidates if value and value.strip()]


def _parse_bool_env(env_name: str, raw_value: str) -> bool:
    normalized = raw_value.strip().lower()
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off"}:
        return False
    raise ConfigError(f"环境变量 {env_name} 的布尔值无效: {raw_value!r}")


def _apply_env_overrides(raw_sections: dict[str, dict[str, Any]]) -> None:
    env_bindings: list[tuple[str, str, str, Any]] = [
        ("PUSHCAT_SERVER_HOST", "Server", "host", str),
        ("PUSHCAT_SERVER_PORT", "Server", "port", int),
        ("PUSHCAT_INPUT_ACCESS_TOKEN", "InputToken", "input_access_token", str),
        ("PUSHCAT_URL_ACCESS_TOKEN", "InputToken", "url_access_token", str),
        ("PUSHCAT_REQUIRE_INPUT_TOKEN", "InputToken", "require_input_token", None),
        ("PUSHCAT_DINGTALK_ENABLED", "DingTalk", "enabled", None),
        ("PUSHCAT_DINGTALK_ACCESS_TOKEN", "DingTalk", "access_token", str),
        ("PUSHCAT_DINGTALK_SECRET", "DingTalk", "secret", str),
    ]
    for env_name, section, key, caster in env_bindings:
        raw = os.environ.get(env_name)
        if raw is None:
            continue
        target = raw_sections.setdefault(section, {})
        if caster is None:
            target[key] = _parse_bool_env(env_name, raw)
        elif caster is int:
            try:
                target[key] = int(raw)
            except ValueError as exc:
                raise ConfigError(f"环境变量 {env_name} 必须为整数: {raw!r}") from exc
        else:
            target[key] = raw


def _create_default_config_file(config_path: Path) -> None:
    logger.warning("未读取到配置文件，正在根据模板生成默认配置: %s", config_path)
    config_path.parent.mkdir(parents=True, exist_ok=True)
    template_content = config_template_file.read_text(encoding="utf-8")
    generated_input_token = secrets.token_hex()
    generated_url_token = secrets.token_hex(8)
    updated_content = template_content.replace(
        'input_access_token = ""',
        f'input_access_token = "{generated_input_token}"',
    ).replace(
        'url_access_token = ""',
        f'url_access_token = "{generated_url_token}"',
    )
    config_path.write_text(updated_content, encoding="utf-8")
    logger.info("已生成配置文件与初始 Token，请前往 %s 查看并补充平台配置。", config_path)


def _format_validation_error(config_path: Path, exc: ValidationError) -> str:
    details = []
    for err in exc.errors():
        loc = ".".join(str(part) for part in err.get("loc", ()))
        details.append(f"{loc}: {err.get('msg')}")
    return f"配置校验失败 ({config_path}): " + "; ".join(details)


def load_config(
    toml_file_path: str | Path = Path("configs") / "config.toml",
    *,
    apply_env: bool = True,
) -> Config:
    """Load, override with env vars (optional), and validate PushCat configuration."""
    config_path = Path(toml_file_path)
    if not config_path.exists():
        _create_default_config_file(config_path)

    try:
        with open(config_path, "rb") as f:
            data = tomllib.load(f)
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"配置文件 TOML 语法错误 ({config_path}): {exc}") from exc
    except OSError as exc:
        raise ConfigError(f"无法读取配置文件 ({config_path}): {exc}") from exc

    sections: dict[str, dict[str, Any]] = {
        name: dict(data.get(name) or {})
        for name in ("Users", "Server", "Debug", "DingTalk", "Logging", "InputToken")
    }
    if apply_env:
        _apply_env_overrides(sections)

    mapped_data = {
        "user": sections["Users"],
        "server": sections["Server"],
        "debug": sections["Debug"],
        "dingtalk": sections["DingTalk"],
        "logging": sections["Logging"],
        "input_token": sections["InputToken"],
    }
    try:
        return Config.model_validate(mapped_data)
    except ValidationError as exc:
        raise ConfigError(_format_validation_error(config_path, exc)) from exc
