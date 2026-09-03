"""Tests for notifier module and Apprise-API client."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
import json
from unittest.mock import MagicMock, patch
import urllib.error

from beancount.loader import load_string
import pytest

from fava_repayment.collector import build_dashboard_summary
from fava_repayment.models import RepaymentStatus, Statement, StatementReport
from fava_repayment.notifier import (
    AppriseClient,
    AppriseNotificationError,
    DeduplicationState,
    NotificationCandidate,
    compose_notification_message,
    find_due_candidates,
    format_amount,
    send_due_date_notifications,
)


@pytest.fixture
def sample_dashboard(sample_ledger):
    entries, options = sample_ledger
    return build_dashboard_summary(entries, today=date(2026, 9, 3))



def test_format_amount():
    assert format_amount(Decimal("123.45"), "GBP") == "£123.45"
    assert format_amount(Decimal("50.00"), "USD") == "$50.00"
    assert format_amount(Decimal("10.00"), "EUR") == "€10.00"
    assert format_amount(Decimal("99.99"), "XYZ") == "99.99 XYZ"


def test_find_due_candidates(sample_dashboard):
    # On 2026-09-03:
    # Barclays due 2026-08-15 (overdue by 19 days)
    # Amex due 2026-09-10 (due in 7 days)
    # ABCBank due 2026-09-18 (due in 15 days, but already fully settled)
    candidates = find_due_candidates(
        sample_dashboard,
        today=date(2026, 9, 3),
        notify_days=[7, 3, 1, 0],
        include_overdue=True,
    )
    accounts = [c.account for c in candidates]
    assert "Liabilities:CreditCard:Barclays" in accounts
    assert "Liabilities:CreditCard:Amex" in accounts
    assert "Liabilities:CreditCard:ABCBank" not in accounts  # Fully settled


def test_find_due_candidates_exclude_overdue(sample_dashboard):
    candidates = find_due_candidates(
        sample_dashboard,
        today=date(2026, 9, 3),
        notify_days=[7, 3, 1, 0],
        include_overdue=False,
    )
    accounts = [c.account for c in candidates]
    assert "Liabilities:CreditCard:Barclays" not in accounts
    assert "Liabilities:CreditCard:Amex" in accounts


def test_find_due_candidates_notify_days_filter(sample_dashboard):
    # If notify_days is only [3, 0], Amex (due in 7 days) should not match
    candidates = find_due_candidates(
        sample_dashboard,
        today=date(2026, 9, 3),
        notify_days=[3, 0],
        include_overdue=False,
    )
    assert len(candidates) == 0


def test_compose_notification_message():
    stmt_overdue = Statement(
        account="Liabilities:CreditCard:Barclays",
        statement_date=date(2026, 7, 25),
        due_date=date(2026, 8, 15),
        balance=Decimal("150.00"),
        currency="GBP",
        min_payment=Decimal("10.00"),
    )
    report_overdue = StatementReport(
        statement=stmt_overdue,
        remaining_due=Decimal("150.00"),
        days_remaining=-19,
        status=RepaymentStatus.OVERDUE,
    )
    cand = NotificationCandidate(
        report=report_overdue,
        account="Liabilities:CreditCard:Barclays",
        currency="GBP",
        days_remaining=-19,
        is_overdue=True,
        remaining_due=Decimal("150.00"),
    )

    title, body, notify_type = compose_notification_message([cand], today=date(2026, 9, 3))
    assert notify_type == "failure"
    assert "⚠️ Overdue" in title
    assert "Barclays" in body
    assert "**OVERDUE** by 19 days" in body
    assert "£150.00" in body
    assert "**Min Payment:** £10.00" in body


def test_compose_notification_message_due_today():
    stmt_today = Statement(
        account="Liabilities:CreditCard:Amex",
        statement_date=date(2026, 8, 20),
        due_date=date(2026, 9, 10),
        balance=Decimal("500.00"),
        currency="USD",
    )
    report_today = StatementReport(
        statement=stmt_today,
        remaining_due=Decimal("250.00"),
        total_paid=Decimal("250.00"),
        percent_paid=50.0,
        days_remaining=0,
        status=RepaymentStatus.PARTIAL,
    )
    cand = NotificationCandidate(
        report=report_today,
        account="Liabilities:CreditCard:Amex",
        currency="USD",
        days_remaining=0,
        is_overdue=False,
        remaining_due=Decimal("250.00"),
    )

    title, body, notify_type = compose_notification_message([cand], today=date(2026, 9, 10))
    assert notify_type == "warning"
    assert "Due Today" in title
    assert "**DUE TODAY**" in body
    assert "$250.00" in body
    assert "**Paid So Far:** $250.00 (50%)" in body


def test_deduplication_state(tmp_path):
    state_file = tmp_path / "cache" / "notified.json"
    state = DeduplicationState(state_file=state_file)

    stmt = Statement(
        account="Liabilities:CreditCard:Test",
        statement_date=date(2026, 8, 1),
        due_date=date(2026, 8, 20),
        balance=Decimal("100.00"),
    )
    report = StatementReport(statement=stmt, remaining_due=Decimal("100.00"))
    candidate = NotificationCandidate(
        report=report,
        account="Liabilities:CreditCard:Test",
        currency="USD",
        days_remaining=3,
        is_overdue=False,
        remaining_due=Decimal("100.00"),
    )

    # Initial check: not notified
    assert not state.was_notified(candidate, date(2026, 8, 17))

    # Record and save
    state.record_notified(candidate, date(2026, 8, 17))
    state.save()

    # Verify persisted file
    assert state_file.is_file()

    # Re-load state
    loaded_state = DeduplicationState(state_file=state_file)
    assert loaded_state.was_notified(candidate, date(2026, 8, 17))

    # If day progresses or days_remaining changes to next reminder (e.g. 1 day left)
    next_candidate = NotificationCandidate(
        report=report,
        account="Liabilities:CreditCard:Test",
        currency="USD",
        days_remaining=1,
        is_overdue=False,
        remaining_due=Decimal("100.00"),
    )
    assert not loaded_state.was_notified(next_candidate, date(2026, 8, 19))


def test_apprise_client_endpoint_resolution():
    # Base URL with /notify
    c1 = AppriseClient("http://localhost:8000/notify")
    assert c1._resolve_endpoint() == "http://localhost:8000/notify"
    assert c1._resolve_endpoint(key="mykey") == "http://localhost:8000/notify/mykey"

    # Base URL host only
    c2 = AppriseClient("http://localhost:8000", key="telegram")
    assert c2._resolve_endpoint() == "http://localhost:8000/notify/telegram"

    # Base URL already has key
    c3 = AppriseClient("http://localhost:8000/notify/finance")
    assert c3._resolve_endpoint() == "http://localhost:8000/notify/finance"


def test_apprise_client_send_stateless():
    client = AppriseClient(
        "http://localhost:8000/notify",
        urls=["tgram://12345:ABC/9999"],
    )

    mock_resp = MagicMock()
    mock_resp.getcode.return_value = 200
    mock_resp.read.return_value = b'{"status": "success"}'
    mock_resp.__enter__.return_value = mock_resp
    mock_resp.__exit__.return_value = None

    with patch("urllib.request.urlopen", return_value=mock_resp) as mock_urlopen:
        result = client.send(title="Test Title", body="Test Body")
        assert result == {"status": "success"}

        req = mock_urlopen.call_args[0][0]
        assert req.get_method() == "POST"
        assert req.full_url == "http://localhost:8000/notify"
        payload = json.loads(req.data.decode("utf-8"))
        assert payload["title"] == "Test Title"
        assert payload["body"] == "Test Body"
        assert payload["urls"] == ["tgram://12345:ABC/9999"]
        assert payload["type"] == "warning"
        assert payload["format"] == "markdown"


def test_apprise_client_send_stateful():
    client = AppriseClient(
        "http://localhost:8000",
        key="myconfig",
        tags="alerts",
    )

    mock_resp = MagicMock()
    mock_resp.getcode.return_value = 200
    mock_resp.read.return_value = b"OK"
    mock_resp.__enter__.return_value = mock_resp
    mock_resp.__exit__.return_value = None

    with patch("urllib.request.urlopen", return_value=mock_resp) as mock_urlopen:
        result = client.send(title="Stateful Title", body="Stateful Body")
        assert result["status"] == "ok"

        req = mock_urlopen.call_args[0][0]
        assert req.full_url == "http://localhost:8000/notify/myconfig"
        payload = json.loads(req.data.decode("utf-8"))
        assert payload["tags"] == "alerts"
        assert "urls" not in payload


def test_apprise_client_http_error():
    client = AppriseClient("http://localhost:8000/notify")
    mock_err = urllib.error.HTTPError(
        url="http://localhost:8000/notify",
        code=500,
        msg="Internal Error",
        hdrs={},
        fp=MagicMock(read=lambda: b"Server error detail"),
    )

    with patch("urllib.request.urlopen", side_effect=mock_err):
        with pytest.raises(AppriseNotificationError, match="HTTP 500 error"):
            client.send(body="Test")


def test_send_due_date_notifications_dry_run(sample_dashboard):
    count, res = send_due_date_notifications(
        sample_dashboard,
        apprise_client=None,
        today=date(2026, 9, 3),
        notify_days=[7, 3, 1, 0],
        include_overdue=True,
        dry_run=True,
    )
    assert count == 2  # Barclays (overdue) and Amex (7 days remaining)
    assert res["dry_run"] is True
    assert "Credit Card" in res["title"]
