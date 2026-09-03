"""Tests for fava_repayment CLI."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from fava_repayment.cli import main, parse_date_arg, parse_days

EXAMPLE_LEDGER = str(Path(__file__).parent.parent / "examples" / "example.beancount")


def test_parse_days():
    assert parse_days("7, 3, 1, 0") == [7, 3, 1, 0]
    assert parse_days("14") == [14]
    with pytest.raises(Exception):
        parse_days("abc,xyz")


def test_parse_date_arg():
    d = parse_date_arg("2026-09-03")
    assert d.year == 2026
    assert d.month == 9
    assert d.day == 3
    with pytest.raises(Exception):
        parse_date_arg("not-a-date")


def test_cli_dry_run(capsys):
    ret = main([
        "notify",
        EXAMPLE_LEDGER,
        "--dry-run",
        "--today",
        "2026-09-03",
        "--no-state",
    ])
    assert ret == 0
    captured = capsys.readouterr()
    assert "[DRY RUN]" in captured.out
    assert "Barclays" in captured.out
    assert "Amex" in captured.out


def test_cli_shorthand(capsys):
    # Running without explicit 'notify' command
    ret = main([
        EXAMPLE_LEDGER,
        "--dry-run",
        "--today",
        "2026-09-03",
        "--no-state",
    ])
    assert ret == 0
    captured = capsys.readouterr()
    assert "[DRY RUN]" in captured.out


def test_cli_no_candidates(capsys):
    # On 2025-01-01 (before statements exist), no alerts
    ret = main([
        "notify",
        EXAMPLE_LEDGER,
        "--dry-run",
        "--today",
        "2025-01-01",
        "--no-state",
    ])
    assert ret == 0
    captured = capsys.readouterr()
    assert "No statements due or requiring notification" in captured.out


def test_cli_missing_file(capsys):
    ret = main(["notify", "non_existent_file.beancount", "--dry-run"])
    assert ret == 1
    captured = capsys.readouterr()
    assert "not found" in captured.err


def test_cli_missing_apprise_url_without_dry_run(capsys):
    ret = main([
        "notify",
        EXAMPLE_LEDGER,
        "--today",
        "2026-09-03",
        "--no-state",
    ])
    assert ret == 1
    captured = capsys.readouterr()
    assert "--apprise-url or APPRISE_API_URL" in captured.err


def test_cli_success_send(capsys):
    with patch("fava_repayment.notifier.AppriseClient.send") as mock_send:
        mock_send.return_value = {"status": "ok"}
        ret = main([
            "notify",
            EXAMPLE_LEDGER,
            "--apprise-url",
            "http://localhost:8000/notify",
            "--urls",
            "tgram://12345:token/chat_id",
            "--today",
            "2026-09-03",
            "--no-state",
        ])
        assert ret == 0
        mock_send.assert_called_once()
        captured = capsys.readouterr()
        assert "Notification successfully dispatched" in captured.out
