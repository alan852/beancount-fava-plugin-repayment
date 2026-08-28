"""Unit tests for fava_repayment data models and status logic."""

from datetime import date
from decimal import Decimal

from fava_repayment.models import (
    AccountSummary,
    DashboardSummary,
    RepaymentStatus,
    RepaymentTransaction,
    Statement,
    StatementReport,
)


def test_repayment_status_properties():
    """Verify label and badge class for all enum statuses."""
    assert RepaymentStatus.SETTLED.label == "Settled"
    assert RepaymentStatus.SETTLED.badge_class == "status-settled"
    assert RepaymentStatus.OVERDUE.label == "Overdue"
    assert RepaymentStatus.OVERDUE.badge_class == "status-overdue"
    assert RepaymentStatus.PARTIAL.label == "Partially Paid"
    assert RepaymentStatus.PARTIAL.badge_class == "status-partial"
    assert RepaymentStatus.PENDING.label == "Pending"
    assert RepaymentStatus.PENDING.badge_class == "status-pending"
    assert RepaymentStatus.OVERPAID.label == "Overpaid"
    assert RepaymentStatus.OVERPAID.badge_class == "status-overpaid"


def test_statement_model():
    """Verify Statement initialization and key generation."""
    stmt = Statement(
        account="Liabilities:CreditCard:ABCBank",
        statement_date=date(2026, 8, 27),
        due_date=date(2026, 9, 18),
        balance=Decimal("300.00"),
        currency="GBP",
        min_payment=Decimal("25.00"),
    )
    assert stmt.key == "Liabilities:CreditCard:ABCBank_2026-08-27"
    assert stmt.balance == Decimal("300.00")
    assert stmt.min_payment == Decimal("25.00")

    # Statement with zero balance and no due date
    stmt_zero = Statement(
        account="Liabilities:CreditCard:ZeroCard",
        statement_date=date(2026, 8, 27),
    )
    assert stmt_zero.due_date is None
    assert stmt_zero.balance == Decimal("0.00")


def test_statement_report_is_settled():
    """Verify is_settled helper property."""
    stmt = Statement(
        account="Liabilities:CreditCard:ABCBank",
        statement_date=date(2026, 8, 27),
        due_date=date(2026, 9, 18),
        balance=Decimal("300.00"),
        currency="GBP",
    )
    report_settled = StatementReport(statement=stmt, status=RepaymentStatus.SETTLED)
    assert report_settled.is_settled is True

    report_overpaid = StatementReport(statement=stmt, status=RepaymentStatus.OVERPAID)
    assert report_overpaid.is_settled is True

    report_partial = StatementReport(statement=stmt, status=RepaymentStatus.PARTIAL)
    assert report_partial.is_settled is False

    report_pending = StatementReport(statement=stmt, status=RepaymentStatus.PENDING)
    assert report_pending.is_settled is False

    report_overdue = StatementReport(statement=stmt, status=RepaymentStatus.OVERDUE)
    assert report_overdue.is_settled is False


def test_account_summary_display_name():
    """Verify display_name extracts the card name from full account path."""
    acct = AccountSummary(
        account="Liabilities:CreditCard:ABCBank",
        currency="GBP",
    )
    assert acct.display_name == "ABCBank"
