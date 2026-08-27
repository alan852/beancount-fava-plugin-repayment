"""Unit tests for extraction, matching, and calculation in collector.py."""

from datetime import date
from decimal import Decimal

from fava_repayment.collector import (
    build_dashboard_summary,
    evaluate_statement_report,
    extract_repayments_for_account,
    extract_statements_from_entries,
    find_credit_card_accounts,
    generate_suggested_snippet,
    parse_date,
    parse_decimal,
)
from fava_repayment.models import RepaymentStatus, RepaymentTransaction, Statement


def test_parse_helpers():
    """Verify parse_date and parse_decimal helper functions."""
    assert parse_date("2026-08-27") == date(2026, 8, 27)
    assert parse_date(date(2026, 8, 27)) == date(2026, 8, 27)
    assert parse_date("invalid") is None

    assert parse_decimal("300.00") == Decimal("300.00")
    assert parse_decimal("-150.50 GBP") == Decimal("-150.50")
    assert parse_decimal(100) == Decimal("100")
    assert parse_decimal(None) is None


def test_find_credit_card_accounts(sample_ledger):
    """Verify that all credit card accounts are discovered."""
    entries, _ = sample_ledger
    accounts = find_credit_card_accounts(entries)
    expected = {
        "Liabilities:CreditCard:ABCBank",
        "Liabilities:CreditCard:Amex",
        "Liabilities:CreditCard:Barclays",
        "Liabilities:CreditCard:UnbilledCard",
    }
    assert expected.issubset(set(accounts.keys()))


def test_extract_statements(sample_ledger):
    """Verify extraction of both balance directives and custom statement directives."""
    entries, _ = sample_ledger
    accounts = {"Liabilities:CreditCard:ABCBank", "Liabilities:CreditCard:Amex", "Liabilities:CreditCard:Barclays"}
    statements = extract_statements_from_entries(entries, accounts)

    # ABCBank (Option A: balance directive)
    abc_stmts = statements["Liabilities:CreditCard:ABCBank"]
    assert len(abc_stmts) == 1
    assert abc_stmts[0].statement_date == date(2026, 8, 28)
    assert abc_stmts[0].due_date == date(2026, 9, 18)
    assert abc_stmts[0].balance == Decimal("300.00")
    assert abc_stmts[0].currency == "GBP"
    assert abc_stmts[0].min_payment == Decimal("25.00")

    # Amex (Option B: custom statement directive)
    amex_stmts = statements["Liabilities:CreditCard:Amex"]
    assert len(amex_stmts) == 1
    assert amex_stmts[0].statement_date == date(2026, 8, 20)
    assert amex_stmts[0].due_date == date(2026, 9, 10)
    assert amex_stmts[0].balance == Decimal("500.00")
    assert amex_stmts[0].currency == "USD"

    # Barclays (balance directive)
    barclays_stmts = statements["Liabilities:CreditCard:Barclays"]
    assert len(barclays_stmts) == 1
    assert barclays_stmts[0].statement_date == date(2026, 7, 25)
    assert barclays_stmts[0].due_date == date(2026, 8, 15)
    assert barclays_stmts[0].balance == Decimal("150.00")


def test_extract_repayments(sample_ledger):
    """Verify payment and refund matching."""
    entries, _ = sample_ledger
    accounts = {"Liabilities:CreditCard:ABCBank", "Liabilities:CreditCard:Amex"}
    statements = extract_statements_from_entries(entries, accounts)

    # ABCBank repayment
    abc_stmts = statements["Liabilities:CreditCard:ABCBank"]
    abc_reps = extract_repayments_for_account(entries, "Liabilities:CreditCard:ABCBank", abc_stmts)
    assert len(abc_reps[abc_stmts[0].key]) == 1
    rep = abc_reps[abc_stmts[0].key][0]
    assert rep.amount == Decimal("300.00")
    assert rep.is_refund is False
    assert rep.source_account == "Assets:Bank:CurrentAccount"

    # Amex repayment (1 bank payment + 1 refund)
    amex_stmts = statements["Liabilities:CreditCard:Amex"]
    amex_reps = extract_repayments_for_account(entries, "Liabilities:CreditCard:Amex", amex_stmts)
    assert len(amex_reps[amex_stmts[0].key]) == 2
    bank_rep = next(r for r in amex_reps[amex_stmts[0].key] if not r.is_refund)
    refund_rep = next(r for r in amex_reps[amex_stmts[0].key] if r.is_refund)
    assert bank_rep.amount == Decimal("200.00")
    assert refund_rep.amount == Decimal("50.00")


def test_evaluate_statement_report():
    """Verify evaluation of settlement statuses."""
    stmt = Statement(
        account="Liabilities:CreditCard:ABCBank",
        statement_date=date(2026, 8, 27),
        due_date=date(2026, 9, 18),
        balance=Decimal("300.00"),
        currency="GBP",
    )

    # 1. Settled in full
    reps_full = [
        RepaymentTransaction(
            date=date(2026, 9, 5),
            amount=Decimal("300.00"),
            currency="GBP",
            source_account="Assets:Bank:CurrentAccount",
        )
    ]
    report = evaluate_statement_report(stmt, reps_full, today=date(2026, 9, 1))
    assert report.status == RepaymentStatus.SETTLED
    assert report.remaining_due == Decimal("0.00")
    assert report.total_paid == Decimal("300.00")
    assert report.percent_paid == 100.0

    # 2. Partially paid
    reps_partial = [
        RepaymentTransaction(
            date=date(2026, 9, 5),
            amount=Decimal("100.00"),
            currency="GBP",
            source_account="Assets:Bank:CurrentAccount",
        )
    ]
    report_partial = evaluate_statement_report(stmt, reps_partial, today=date(2026, 9, 1))
    assert report_partial.status == RepaymentStatus.PARTIAL
    assert report_partial.remaining_due == Decimal("200.00")
    assert report_partial.percent_paid == 33.333333333333336

    # 3. Overdue (due date passed with unpaid balance)
    report_overdue = evaluate_statement_report(stmt, [], today=date(2026, 9, 20))
    assert report_overdue.status == RepaymentStatus.OVERDUE
    assert report_overdue.days_remaining == -2

    # 4. Overpaid
    reps_over = [
        RepaymentTransaction(
            date=date(2026, 9, 5),
            amount=Decimal("350.00"),
            currency="GBP",
            source_account="Assets:Bank:CurrentAccount",
        )
    ]
    report_over = evaluate_statement_report(stmt, reps_over, today=date(2026, 9, 1))
    assert report_over.status == RepaymentStatus.OVERPAID
    assert report_over.remaining_due == Decimal("0.00")


def test_build_dashboard_summary(sample_ledger):
    """Verify complete end-to-end dashboard computation."""
    entries, _ = sample_ledger
    # Evaluate as of 2026-08-27
    today = date(2026, 8, 27)
    dashboard = build_dashboard_summary(entries, today=today)

    # 4 accounts tracked
    assert len(dashboard.accounts) == 4

    # Check accounts with statements
    abc_summary = next(a for a in dashboard.accounts if a.account == "Liabilities:CreditCard:ABCBank")
    assert abc_summary.has_statement is True
    # ABCBank is settled (payment made on 2026-09-05, statement due 2026-09-18)
    assert abc_summary.latest_statement.status == RepaymentStatus.SETTLED

    amex_summary = next(a for a in dashboard.accounts if a.account == "Liabilities:CreditCard:Amex")
    assert amex_summary.has_statement is True
    # Amex: statement 500 USD, paid 200 + 50 = 250 USD, remaining 250 USD
    assert amex_summary.latest_statement.status == RepaymentStatus.PARTIAL
    assert amex_summary.latest_statement.remaining_due == Decimal("250.00")

    barclays_summary = next(a for a in dashboard.accounts if a.account == "Liabilities:CreditCard:Barclays")
    assert barclays_summary.has_statement is True
    # Barclays: due 2026-08-15, evaluated on 2026-08-27 -> Overdue
    assert barclays_summary.latest_statement.status == RepaymentStatus.OVERDUE

    # UnbilledCard: no statement recorded, active debt of -75.00 GBP
    unbilled_summary = next(a for a in dashboard.accounts if a.account == "Liabilities:CreditCard:UnbilledCard")
    assert unbilled_summary.has_statement is False
    assert unbilled_summary.current_ledger_balance == Decimal("-75.00")
    assert "balance Liabilities:CreditCard:UnbilledCard -75.00 GBP" in unbilled_summary.suggested_snippet

    # Verify counts
    assert dashboard.overdue_count == 1
    assert len(dashboard.unbilled_accounts) == 1
    assert dashboard.settled_count == 1
