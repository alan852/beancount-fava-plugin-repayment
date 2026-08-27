"""Integration tests for FavaRepayment extension class."""

from datetime import date
from decimal import Decimal
from pathlib import Path
import tempfile

from fava.core import FavaLedger

from fava_repayment.extension import FavaRepayment
from fava_repayment.models import RepaymentStatus
from tests.conftest import SAMPLE_BEANCOUNT_TEXT


def test_fava_repayment_extension():
    """Verify FavaRepayment extension execution within FavaLedger."""
    with tempfile.NamedTemporaryFile("w", suffix=".beancount", delete=False) as f:
        f.write(
            '2020-01-01 custom "fava-extension" "fava_repayment" "{'
            "'due_date_warning_days': 7"
            '}"\n' + SAMPLE_BEANCOUNT_TEXT
        )
        temp_path = Path(f.name)

    try:
        ledger = FavaLedger(temp_path)
        ledger.load_file()

        ext = FavaRepayment(ledger, config="{'due_date_warning_days': 7}")
        dashboard = ext.get_dashboard(today=date(2026, 8, 27))

        assert ext.report_title == "Credit Card Repayment"
        assert len(dashboard.accounts) == 4
        assert ext.format_currency(Decimal("300.00"), "GBP") == "£300.00"
        assert ext.format_currency(Decimal("-150.50"), "USD") == "-$150.50"
    finally:
        if temp_path.exists():
            temp_path.unlink()
