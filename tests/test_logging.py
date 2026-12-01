import logging

from app_logging import (
    get_logger,
    redact_text,
    reset_logging,
    setup_logging,
    token_fingerprint,
    update_log_secrets,
)


def test_import_and_get_logger_have_no_fs_side_effects(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    logger = get_logger("test.isolated")
    logger.info("safe log before setup")
    assert not (tmp_path / "logs").exists()


def test_redact_text_masks_secrets_and_urls_while_keeping_short_words():
    secrets = ["super_secret_token", "SEC_dingtalk_key", "a"]
    text = (
        "auth failed with super_secret_token and "
        "https://oapi.dingtalk.com/robot/send?access_token=dt_tok&timestamp=123&sign=sig_val "
        "header Authorization: Bearer my_bearer_tok and url_key=path123"
    )
    masked = redact_text(text, secrets)
    assert "super_secret_token" not in masked
    assert "dt_tok" not in masked
    assert "sig_val" not in masked
    assert "my_bearer_tok" not in masked
    # Short dummy token < 6 chars must not mangle normal English words like 'and'/'failed'
    assert "failed" in masked
    assert "path123" in masked


def test_token_fingerprint_deterministic():
    fp1 = token_fingerprint("token_abc")
    fp2 = token_fingerprint("token_abc")
    fp3 = token_fingerprint("token_xyz")
    assert len(fp1) == 6
    assert fp1 == fp2
    assert fp1 != fp3
    assert token_fingerprint("") == ""


def test_setup_logging_redacts_file_output(tmp_path):
    reset_logging()
    try:
        log_dir = tmp_path / "logs"
        setup_logging(
            log_dir=log_dir,
            console_level="INFO",
            file_level="DEBUG",
            sensitive_values=["body_secret_987654", "dt_secret_654321"],
        )
        logger = get_logger("test.redaction")
        logger.info("incoming body token=%s path=/v1/webhook/url123", "body_secret_987654")

        update_log_secrets(["body_secret_987654", "dt_secret_654321", "new_secret_112233"])
        logger.warning("new token leaked? new_secret_112233")

        log_files = list(log_dir.glob("*.log"))
        assert len(log_files) == 1
        content = log_files[0].read_text(encoding="utf-8")
        assert "body_secret_987654" not in content
        assert "new_secret_112233" not in content
        assert "/v1/webhook/url123" in content
        assert "***" in content
    finally:
        reset_logging()
