"""Data models for fava_repayment."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from enum import Enum
from typing import Any, Optional


class RepaymentStatus(str, Enum):
    """Status of credit card statement settlement."""

    SETTLED = "settled"
    OVERPAID = "overpaid"
    PARTIAL = "partial"
    PENDING = "pending"
    OVERDUE = "overdue"

    @property
    def label(self) -> str:
        """Human-readable display label."""
        labels = {
            RepaymentStatus.SETTLED: "Settled",
            RepaymentStatus.OVERPAID: "Overpaid",
            RepaymentStatus.PARTIAL: "Partially Paid",
            RepaymentStatus.PENDING: "Pending",
            RepaymentStatus.OVERDUE: "Overdue",
        }
        return labels.get(self, self.value.capitalize())

    @property
    def badge_class(self) -> str:
        """CSS class name for Fava UI badges."""
        classes = {
            RepaymentStatus.SETTLED: "status-settled",
            RepaymentStatus.OVERPAID: "status-overpaid",
            RepaymentStatus.PARTIAL: "status-partial",
            RepaymentStatus.PENDING: "status-pending",
            RepaymentStatus.OVERDUE: "status-overdue",
        }
        return classes.get(self, "status-pending")


@dataclass
class Statement:
    """Represents a credit card statement directive or balance assertion."""

    account: str
    statement_date: date
    due_date: Optional[date] = None
    balance: Decimal = Decimal("0.00")  # Positive magnitude of debt to settle
    currency: str = "USD"
    min_payment: Optional[Decimal] = None
    stmt_id: Optional[str] = None
    meta: dict[str, Any] = field(default_factory=dict)
    source_file: Optional[str] = None
    source_lineno: Optional[int] = None

    @property
    def key(self) -> str:
        """Unique key for the statement."""
        return f"{self.account}_{self.statement_date.isoformat()}"


@dataclass
class RepaymentTransaction:
    """Represents a transaction reducing the credit card liability."""

    date: date
    amount: Decimal  # Positive amount reducing the liability
    currency: str
    payee: Optional[str] = None
    narration: str = ""
    source_account: Optional[str] = None
    is_refund: bool = False
    tags: set[str] = field(default_factory=set)
    links: set[str] = field(default_factory=set)
    source_file: Optional[str] = None
    source_lineno: Optional[int] = None


@dataclass
class StatementReport:
    """Evaluated settlement report for a single statement."""

    statement: Statement
    repayments: list[RepaymentTransaction] = field(default_factory=list)
    total_paid: Decimal = field(default_factory=lambda: Decimal("0.00"))
    total_bank_paid: Decimal = field(default_factory=lambda: Decimal("0.00"))
    total_refund_paid: Decimal = field(default_factory=lambda: Decimal("0.00"))
    remaining_due: Decimal = field(default_factory=lambda: Decimal("0.00"))
    days_remaining: int = 0
    status: RepaymentStatus = RepaymentStatus.PENDING
    percent_paid: float = 0.0

    @property
    def is_settled(self) -> bool:
        """Return whether the statement is fully settled or overpaid."""
        return self.status in (RepaymentStatus.SETTLED, RepaymentStatus.OVERPAID)


@dataclass
class AccountSummary:
    """Consolidated summary for a credit card account."""

    account: str
    currency: str
    latest_statement: Optional[StatementReport] = None
    historical_statements: list[StatementReport] = field(default_factory=list)
    current_ledger_balance: Decimal = field(default_factory=lambda: Decimal("0.00"))
    has_statement: bool = False
    status_label: str = ""
    suggested_snippet: str = ""

    @property
    def display_name(self) -> str:
        """Clean short name for display."""
        parts = self.account.split(":")
        return parts[-1] if parts else self.account


@dataclass
class DashboardSummary:
    """Complete dashboard data structure for Fava presentation."""

    accounts: list[AccountSummary] = field(default_factory=list)
    total_due_by_currency: dict[str, Decimal] = field(default_factory=dict)
    total_paid_by_currency: dict[str, Decimal] = field(default_factory=dict)
    due_soon_count: int = 0
    overdue_count: int = 0
    settled_count: int = 0
    active_statement_count: int = 0
    unbilled_accounts: list[AccountSummary] = field(default_factory=list)
    hide_settled: bool = False
