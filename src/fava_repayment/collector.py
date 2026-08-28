"""Core extraction and calculation engine for fava_repayment."""

from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime
from decimal import Decimal
import re
from typing import Any, Iterable, Optional

from beancount.core import data
from beancount.core.amount import Amount

from fava_repayment.models import (
    AccountSummary,
    DashboardSummary,
    RepaymentStatus,
    RepaymentTransaction,
    Statement,
    StatementReport,
)

DEFAULT_ACCOUNT_PATTERNS = [
    r"^Liabilities:.*Credit.*",
    r"^Liabilities:.*Card.*",
    r"^Liabilities:.*Loan.*",
]


def parse_date(val: Any) -> Optional[date]:
    """Parse various date representations into a datetime.date."""
    if isinstance(val, date):
        return val
    if isinstance(val, datetime):
        return val.date()
    if isinstance(val, str):
        val = val.strip().strip('"').strip("'")
        try:
            return datetime.strptime(val, "%Y-%m-%d").date()
        except ValueError:
            return None
    return None


def parse_decimal(val: Any) -> Optional[Decimal]:
    """Parse various numeric/amount representations into a Decimal."""
    if isinstance(val, Decimal):
        return val
    if isinstance(val, (int, float)):
        return Decimal(str(val))
    if isinstance(val, Amount):
        return val.number
    if isinstance(val, str):
        val = val.strip().strip('"').strip("'")
        # Extract leading numeric part if currency symbol/name is attached
        match = re.search(r"[-+]?\d+(?:\.\d+)?", val)
        if match:
            return Decimal(match.group(0))
    return None


def is_credit_card_account(
    account_name: str,
    open_entry: Optional[data.Open],
    account_patterns: list[str],
) -> bool:
    """Check if an account qualifies as a credit card or loan account."""
    if open_entry and open_entry.meta:
        meta = open_entry.meta
        if meta.get("repayment") is True or str(meta.get("repayment", "")).lower() == "true":
            return True
        if meta.get("credit_card") is True or str(meta.get("credit_card", "")).lower() == "true":
            return True

    for pattern in account_patterns:
        if re.search(pattern, account_name, re.IGNORECASE):
            return True
    return False


def find_credit_card_accounts(
    entries: Iterable[data.Directive],
    account_patterns: Optional[list[str]] = None,
) -> dict[str, Optional[data.Open]]:
    """Discover all credit card / liability repayment accounts in the ledger."""
    patterns = account_patterns or DEFAULT_ACCOUNT_PATTERNS
    accounts: dict[str, Optional[data.Open]] = {}

    # First collect all Open directives
    open_entries: dict[str, data.Open] = {}
    all_seen_accounts: set[str] = set()

    for entry in entries:
        if isinstance(entry, data.Open):
            open_entries[entry.account] = entry
            all_seen_accounts.add(entry.account)
        elif isinstance(entry, data.Transaction):
            for posting in entry.postings:
                all_seen_accounts.add(posting.account)
        elif isinstance(entry, data.Balance):
            all_seen_accounts.add(entry.account)
        elif isinstance(entry, data.Custom) and entry.type == "statement":
            if entry.values and hasattr(entry.values[0], "value"):
                all_seen_accounts.add(str(entry.values[0].value))
            elif entry.values and isinstance(entry.values[0], str):
                all_seen_accounts.add(entry.values[0])

    for acct in all_seen_accounts:
        open_entry = open_entries.get(acct)
        if is_credit_card_account(acct, open_entry, patterns):
            accounts[acct] = open_entry

    return accounts


def extract_statements_from_entries(
    entries: Iterable[data.Directive],
    tracked_accounts: set[str],
) -> dict[str, list[Statement]]:
    """Extract all statement definitions (both balance and custom directives)."""
    statements_by_account: dict[str, list[Statement]] = defaultdict(list)

    for entry in entries:
        # Option 1: Native Balance directive with 'due' metadata
        if isinstance(entry, data.Balance):
            if entry.account not in tracked_accounts:
                continue

            meta = entry.meta or {}
            due_val = meta.get("due") or meta.get("due_date") or meta.get("due-date")
            is_stmt_flag = (
                meta.get("statement") is True
                or str(meta.get("statement", "")).lower() == "true"
                or meta.get("stmt") is True
            )

            if due_val is not None or is_stmt_flag:
                # Statement balance: if specified in meta, use it; otherwise use debt amount
                custom_bal = meta.get("statement_balance") or meta.get("statement-balance")
                if custom_bal is not None:
                    bal_val = parse_decimal(custom_bal) or Decimal("0.00")
                    if bal_val < Decimal("0.00"):
                        bal_val = abs(bal_val)
                else:
                    if entry.amount.number < Decimal("0.00"):
                        bal_val = -entry.amount.number
                    else:
                        # Statement balance >= 0 in Beancount liability account means zero debt / credit
                        bal_val = Decimal("0.00")

                if bal_val > Decimal("0.00"):
                    due_date = parse_date(due_val) if due_val else entry.date
                    if not due_date:
                        due_date = entry.date
                else:
                    due_date = None

                min_pay_val = parse_decimal(
                    meta.get("min_payment") or meta.get("min-payment") or meta.get("min_pay")
                )

                stmt = Statement(
                    account=entry.account,
                    statement_date=entry.date,
                    due_date=due_date,
                    balance=bal_val,
                    currency=entry.amount.currency,
                    min_payment=min_pay_val,
                    stmt_id=str(meta.get("stmt_id") or meta.get("id") or ""),
                    meta=meta,
                    source_file=meta.get("filename"),
                    source_lineno=meta.get("lineno"),
                )
                statements_by_account[entry.account].append(stmt)

        # Option 2: Custom "statement" directive
        elif isinstance(entry, data.Custom) and entry.type == "statement":
            meta = entry.meta or {}
            values = entry.values or []
            if not values:
                continue

            # Extract account
            acct_raw = values[0].value if hasattr(values[0], "value") else str(values[0])
            account = acct_raw.strip().strip('"').strip("'")
            if account not in tracked_accounts:
                continue

            # Extract amount & currency
            balance_amt = Decimal("0.00")
            currency = "USD"
            due_date: Optional[date] = None

            if len(values) > 1:
                val1 = values[1].value if hasattr(values[1], "value") else values[1]
                if isinstance(val1, Amount):
                    balance_amt = val1.number if val1.number > 0 else Decimal("0.00")
                    currency = val1.currency
                else:
                    parsed_num = parse_decimal(val1)
                    if parsed_num is not None:
                        balance_amt = parsed_num if parsed_num > 0 else Decimal("0.00")

            if balance_amt > Decimal("0.00"):
                # Check if 3rd arg is currency or date
                if len(values) > 2:
                    val2 = values[2].value if hasattr(values[2], "value") else values[2]
                    if isinstance(val2, str) and not re.match(r"^\d{4}-\d{2}-\d{2}$", val2):
                        currency = val2.strip().strip('"')
                    else:
                        due_candidate = parse_date(val2)
                        if due_candidate:
                            due_date = due_candidate

                # Check if 4th arg is due date
                if len(values) > 3:
                    val3 = values[3].value if hasattr(values[3], "value") else values[3]
                    due_candidate = parse_date(val3)
                    if due_candidate:
                        due_date = due_candidate

                # Fallback to metadata for due date
                if not due_date:
                    due_val = meta.get("due") or meta.get("due_date") or meta.get("due-date")
                    due_date = parse_date(due_val) if due_val else entry.date
            else:
                due_date = None

            min_pay_val = parse_decimal(
                meta.get("min_payment") or meta.get("min-payment") or meta.get("min_pay")
            )

            stmt = Statement(
                account=account,
                statement_date=entry.date,
                due_date=due_date,
                balance=balance_amt,
                currency=currency,
                min_payment=min_pay_val,
                stmt_id=str(meta.get("stmt_id") or meta.get("id") or ""),
                meta=meta,
                source_file=meta.get("filename"),
                source_lineno=meta.get("lineno"),
            )
            statements_by_account[account].append(stmt)

    # Sort statements chronologically per account
    for acct in statements_by_account:
        statements_by_account[acct].sort(key=lambda s: s.statement_date)

    return statements_by_account


def calculate_ledger_balances(
    entries: Iterable[data.Directive],
    tracked_accounts: set[str],
) -> dict[str, dict[str, Decimal]]:
    """Compute real-time balance for tracked accounts grouped by currency."""
    balances: dict[str, dict[str, Decimal]] = defaultdict(lambda: defaultdict(lambda: Decimal("0.00")))

    for entry in entries:
        if isinstance(entry, data.Transaction):
            for posting in entry.postings:
                if posting.account in tracked_accounts and posting.units:
                    balances[posting.account][posting.units.currency] += posting.units.number

    return balances


def extract_repayments_for_account(
    entries: Iterable[data.Directive],
    account: str,
    statements: list[Statement],
    config: Optional[dict[str, Any]] = None,
) -> dict[str, list[RepaymentTransaction]]:
    """Extract and assign repayment transactions to corresponding statements."""
    config = config or {}
    include_refunds = config.get("include_refunds", True)
    required_tag = config.get("tag")

    # Collect all transactions with positive postings to this liability account
    repayment_postings: list[tuple[data.Transaction, data.Posting]] = []

    for entry in entries:
        if isinstance(entry, data.Transaction):
            # Check exclusions
            meta = entry.meta or {}
            tags = entry.tags or set()
            if "no-repayment" in tags or "exclude-repayment" in tags:
                continue
            if meta.get("repayment") is False or str(meta.get("repayment", "")).lower() == "false":
                continue
            if meta.get("exclude_repayment") is True or str(meta.get("exclude_repayment", "")).lower() == "true":
                continue

            if required_tag and required_tag not in tags:
                continue

            for posting in entry.postings:
                if posting.account == account and posting.units and posting.units.number > 0:
                    repayment_postings.append((entry, posting))

    # Sort repayment postings by date
    repayment_postings.sort(key=lambda item: item[0].date)

    # Map statements to their repayment transactions
    statement_repayments: dict[str, list[RepaymentTransaction]] = defaultdict(list)

    if not statements:
        return statement_repayments

    # Assign each repayment to the appropriate statement window
    for entry, posting in repayment_postings:
        tx_date = entry.date
        meta = entry.meta or {}

        # Determine source account and refund classification
        other_accounts = [p.account for p in entry.postings if p.account != account]
        source_account = other_accounts[0] if other_accounts else None

        is_refund = False
        if source_account:
            if source_account.startswith("Expenses:") or source_account.startswith("Income:"):
                is_refund = True
        if "refund" in (entry.tags or set()) or meta.get("refund") is True:
            is_refund = True

        if is_refund and not include_refunds:
            continue

        repayment_tx = RepaymentTransaction(
            date=tx_date,
            amount=posting.units.number,
            currency=posting.units.currency,
            payee=entry.payee,
            narration=entry.narration or "",
            source_account=source_account,
            is_refund=is_refund,
            tags=entry.tags or set(),
            links=entry.links or set(),
            source_file=meta.get("filename"),
            source_lineno=meta.get("lineno"),
        )

        # Find the statement window where this transaction falls
        # Statement i covers: statement_date[i] <= tx_date < statement_date[i+1]
        target_stmt: Optional[Statement] = None
        for i, stmt in enumerate(statements):
            if tx_date >= stmt.statement_date:
                # Check if next statement exists
                if i + 1 < len(statements):
                    next_stmt = statements[i + 1]
                    if tx_date < next_stmt.statement_date:
                        target_stmt = stmt
                        break
                else:
                    target_stmt = stmt
                    break

        # If payment is before first statement, attribute to first statement if near
        if target_stmt is None and statements:
            target_stmt = statements[0]

        if target_stmt:
            statement_repayments[target_stmt.key].append(repayment_tx)

    return statement_repayments


def evaluate_statement_report(
    statement: Statement,
    repayments: list[RepaymentTransaction],
    today: Optional[date] = None,
    warning_days: int = 7,
) -> StatementReport:
    """Calculate the settlement metrics and status for a single statement."""
    today = today or date.today()

    total_paid = Decimal("0.00")
    total_bank_paid = Decimal("0.00")
    total_refund_paid = Decimal("0.00")

    for rep in repayments:
        if rep.currency == statement.currency:
            total_paid += rep.amount
            if rep.is_refund:
                total_refund_paid += rep.amount
            else:
                total_bank_paid += rep.amount

    remaining_due = max(Decimal("0.00"), statement.balance - total_paid)
    days_remaining = (statement.due_date - today).days if statement.due_date else 0

    if statement.balance > 0:
        percent_paid = min(100.0, float((total_paid / statement.balance) * 100))
    else:
        percent_paid = 100.0

    # Determine status
    if remaining_due == Decimal("0.00"):
        if total_paid > statement.balance:
            status = RepaymentStatus.OVERPAID
        else:
            status = RepaymentStatus.SETTLED
    elif statement.due_date and days_remaining < 0:
        status = RepaymentStatus.OVERDUE
    elif total_paid > Decimal("0.00"):
        status = RepaymentStatus.PARTIAL
    else:
        status = RepaymentStatus.PENDING

    return StatementReport(
        statement=statement,
        repayments=repayments,
        total_paid=total_paid,
        total_bank_paid=total_bank_paid,
        total_refund_paid=total_refund_paid,
        remaining_due=remaining_due,
        days_remaining=days_remaining,
        status=status,
        percent_paid=percent_paid,
    )


def generate_suggested_snippet(
    account: str,
    current_balance: Decimal,
    currency: str,
    today: Optional[date] = None,
) -> str:
    """Generate a ready-to-copy Beancount statement directive snippet."""
    today = today or date.today()
    stmt_date_str = today.strftime("%Y-%m-%d")
    bal_str = f"{abs(current_balance):.2f} {currency}"

    return (
        f"{stmt_date_str} balance {account} -{bal_str}\n"
        f"  due: {stmt_date_str}"
    )


def build_dashboard_summary(
    entries: Iterable[data.Directive],
    config: Optional[dict[str, Any]] = None,
    today: Optional[date] = None,
) -> DashboardSummary:
    """Generate the complete dashboard summary for all credit card accounts."""
    config = config or {}
    today = today or date.today()
    warning_days = int(config.get("due_date_warning_days", 7))
    account_patterns = config.get("account_patterns") or DEFAULT_ACCOUNT_PATTERNS
    hide_settled = bool(config.get("hide_settled", False))

    tracked_accounts = find_credit_card_accounts(entries, account_patterns)
    account_names = set(tracked_accounts.keys())

    statements_by_account = extract_statements_from_entries(entries, account_names)
    ledger_balances = calculate_ledger_balances(entries, account_names)

    account_summaries: list[AccountSummary] = []
    unbilled_accounts: list[AccountSummary] = []

    total_due_by_currency: dict[str, Decimal] = defaultdict(lambda: Decimal("0.00"))
    total_paid_by_currency: dict[str, Decimal] = defaultdict(lambda: Decimal("0.00"))
    due_soon_count = 0
    overdue_count = 0
    settled_count = 0
    active_statement_count = 0

    for acct in sorted(account_names):
        open_entry = tracked_accounts.get(acct)
        # Determine currency
        acct_currencies = open_entry.currencies if open_entry and open_entry.currencies else []
        bal_currencies = list(ledger_balances.get(acct, {}).keys())
        currency = acct_currencies[0] if acct_currencies else (bal_currencies[0] if bal_currencies else "USD")

        # Current balance from ledger (typically negative for liabilities)
        current_bal = ledger_balances.get(acct, {}).get(currency, Decimal("0.00"))

        acct_statements = statements_by_account.get(acct, [])
        if acct_statements:
            repayments_map = extract_repayments_for_account(entries, acct, acct_statements, config)
            reports: list[StatementReport] = []

            for stmt in acct_statements:
                reps = repayments_map.get(stmt.key, [])
                report = evaluate_statement_report(stmt, reps, today=today, warning_days=warning_days)
                reports.append(report)

            latest_report = reports[-1] if reports else None
            historical = reports[:-1] if len(reports) > 1 else []
            historical.reverse()  # Latest first for historical list

            if latest_report:
                active_statement_count += 1
                total_due_by_currency[latest_report.statement.currency] += latest_report.remaining_due
                total_paid_by_currency[latest_report.statement.currency] += latest_report.total_paid

                if latest_report.status == RepaymentStatus.OVERDUE:
                    overdue_count += 1
                elif latest_report.status in (RepaymentStatus.PENDING, RepaymentStatus.PARTIAL):
                    if latest_report.statement.due_date and 0 <= latest_report.days_remaining <= warning_days:
                        due_soon_count += 1
                elif latest_report.is_settled:
                    settled_count += 1

            summary = AccountSummary(
                account=acct,
                currency=currency,
                latest_statement=latest_report,
                historical_statements=historical,
                current_ledger_balance=current_bal,
                has_statement=True,
                status_label=latest_report.status.label if latest_report else "No Statement",
                suggested_snippet="",
            )
            account_summaries.append(summary)
        else:
            # Account without statement
            snippet = generate_suggested_snippet(acct, current_bal, currency, today=today)
            if current_bal < Decimal("0.00"):
                status_lbl = "Unbilled Debt"
            elif current_bal > Decimal("0.00"):
                status_lbl = "Credit Balance"
            else:
                status_lbl = "Zero Balance"

            summary = AccountSummary(
                account=acct,
                currency=currency,
                latest_statement=None,
                historical_statements=[],
                current_ledger_balance=current_bal,
                has_statement=False,
                status_label=status_lbl,
                suggested_snippet=snippet,
            )
            account_summaries.append(summary)
            unbilled_accounts.append(summary)

    def _account_sort_key(acct: AccountSummary) -> tuple[int, date, date, str]:
        if acct.latest_statement and acct.latest_statement.statement:
            stmt = acct.latest_statement.statement
            due = stmt.due_date if (stmt.balance > Decimal("0.00") and stmt.due_date) else date.max
            stmt_date = stmt.statement_date
            return (0, due, stmt_date, acct.account)
        return (1, date.max, date.max, acct.account)

    account_summaries.sort(key=_account_sort_key)

    return DashboardSummary(
        accounts=account_summaries,
        total_due_by_currency=dict(total_due_by_currency),
        total_paid_by_currency=dict(total_paid_by_currency),
        due_soon_count=due_soon_count,
        overdue_count=overdue_count,
        settled_count=settled_count,
        active_statement_count=active_statement_count,
        unbilled_accounts=unbilled_accounts,
        hide_settled=hide_settled,
    )
