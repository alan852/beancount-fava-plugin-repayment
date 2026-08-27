"""Fava extension for credit card statement repayment tracking."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any, Optional

from fava.ext import FavaExtensionBase

from fava_repayment.collector import build_dashboard_summary
from fava_repayment.models import DashboardSummary


class FavaRepayment(FavaExtensionBase):
    """Credit Card Repayment Settlement Tracker for Fava."""

    report_title = "Credit Card Repayment"

    def get_dashboard(self, today: Optional[date] = None) -> DashboardSummary:
        """Calculate and return the dashboard summary for the current ledger state."""
        entries = self.ledger.all_entries
        config_dict = self.config if isinstance(self.config, dict) else {}
        return build_dashboard_summary(entries, config=config_dict, today=today)

    @staticmethod
    def format_currency(number: Decimal, currency: str) -> str:
        """Format an amount and currency cleanly."""
        symbols = {
            "USD": "$",
            "GBP": "£",
            "EUR": "€",
            "JPY": "¥",
            "CNY": "¥",
            "CAD": "CA$",
            "AUD": "A$",
            "HKD": "HK$",
        }
        sym = symbols.get(currency, "")
        if sym:
            if number < Decimal("0.00"):
                return f"-{sym}{abs(number):,.2f}"
            return f"{sym}{number:,.2f}"
        return f"{number:,.2f} {currency}"
