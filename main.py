import logging
import sys

import uvicorn

from app_logging import setup_logging
from ConfigRead.ConfigReader import Config, ConfigError, load_config
from httpServer import create_app


def _confirm_risky_option(prompt: str, expected_reply: str) -> bool:
    return input(prompt).strip() == expected_reply


def _check_dangerous_settings(config: Config, logger: logging.Logger) -> None:
    checks = [
        (
            config.debug.debug_mode,
            "你已经在配置文件中开启了调试模式，请进行二次确认。如要开启调试模式请输入 Yes i do: ",
            "Yes i do",
            "请关闭 configs/config.toml 中的 Debug.debug_mode 后重试。",
            "已开启调试模式，可能降低安全性与性能，请在使用后及时关闭。",
        ),
        (
            config.debug.api_docs,
            "你已在配置文件中开启了公开 API 文档，请进行二次确认。如要公开请输入 Yes: ",
            "Yes",
            "请关闭 configs/config.toml 中的 Debug.api_docs 后重试。",
            "已开启公开 API 文档，将暴露端点与调用说明，请在使用后及时关闭。",
        ),
    ]
    for enabled, prompt, expected, abort_msg, warn_msg in checks:
        if not enabled:
            continue
        if not _confirm_risky_option(prompt, expected):
            logger.error(abort_msg)
            sys.exit(1)
        logger.warning(warn_msg)


def main() -> None:
    try:
        config = load_config()
    except ConfigError as exc:
        print(f"[配置错误] {exc}", file=sys.stderr)
        sys.exit(1)

    setup_logging(
        log_dir=config.logging.log_dir,
        console_level=config.logging.console_level.value,
        file_level=config.logging.file_level.value,
        retention_days=config.logging.retention_days,
        sensitive_values=config.sensitive_values(),
    )
    logger = logging.getLogger("start")
    _check_dangerous_settings(config, logger)

    host_str = str(config.server.host)
    if config.debug.debug_mode:
        uvicorn.run(
            "httpServer.app:create_default_app",
            host=host_str,
            port=config.server.port,
            reload=True,
            factory=True,
            workers=1,
        )
    else:
        app = create_app(config)
        uvicorn.run(
            app,
            host=host_str,
            port=config.server.port,
            reload=False,
            workers=1,
        )


if __name__ == "__main__":
    main()
