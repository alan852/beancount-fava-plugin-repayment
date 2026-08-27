"""Pytest fixtures and test helpers for fava_repayment tests."""

from __future__ import annotations

from beancount.loader import load_string
import pytest

SAMPLE_BEANCOUNT_TEXT = """
option "title" "Test Ledger"
option "operating_currency" "GBP"
option "operating_currency" "USD"

2024-01-01 open Assets:Bank:CurrentAccount GBP
2024-01-01 open Assets:Bank:USChecking USD
2024-01-01 open Liabilities:CreditCard:ABCBank GBP
2024-01-01 open Liabilities:CreditCard:Amex USD
2024-01-01 open Liabilities:CreditCard:Barclays GBP
2024-01-01 open Liabilities:CreditCard:UnbilledCard GBP
2024-01-01 open Expenses:Groceries GBP
2024-01-01 open Expenses:Shopping GBP
2024-01-01 open Expenses:Electronics USD

; --- ABCBank (Option A: balance directive with due date) ---
; Initial spend
2026-08-10 * "Supermarket" "Weekly shopping"
  Liabilities:CreditCard:ABCBank  -300.00 GBP
  Expenses:Groceries               300.00 GBP

; Statement cut on 2026-08-27, balance assertion on 2026-08-28
2026-08-28 balance Liabilities:CreditCard:ABCBank -300.00 GBP
  due: 2026-09-18
  min_payment: 25.00 GBP

; Repayment made on 2026-09-05 (settles ABCBank in full)
2026-09-05 * "Bank Transfer" "Card repayment"
  Assets:Bank:CurrentAccount     -300.00 GBP
  Liabilities:CreditCard:ABCBank   300.00 GBP

; --- Amex (Option B: custom statement directive, partial payment + refund) ---
2026-08-01 * "Gadget Store" "New tablet"
  Liabilities:CreditCard:Amex  -500.00 USD
  Expenses:Electronics          500.00 USD

2026-08-20 custom "statement" Liabilities:CreditCard:Amex 500.00 USD 2026-09-10

; Partial bank payment
2026-08-25 * "US Checking" "Partial payment"
  Assets:Bank:USChecking   -200.00 USD
  Liabilities:CreditCard:Amex 200.00 USD

; Merchant refund
2026-08-28 * "Gadget Store" "Partial return" #refund
  Expenses:Electronics     -50.00 USD
  Liabilities:CreditCard:Amex 50.00 USD

; --- Barclays (Overdue statement, no payment made) ---
2026-07-01 * "Clothing" "Clothes"
  Liabilities:CreditCard:Barclays -150.00 GBP
  Expenses:Shopping                150.00 GBP

2026-07-25 balance Liabilities:CreditCard:Barclays -150.00 GBP
  due: 2026-08-15

; --- UnbilledCard (No statement directive logged yet, but active balance) ---
2026-08-22 * "Dinner" "Restaurant"
  Liabilities:CreditCard:UnbilledCard -75.00 GBP
  Expenses:Groceries                   75.00 GBP
"""


@pytest.fixture
def sample_ledger():
    """Load sample beancount string into entries, errors, and options."""
    entries, errors, options = load_string(SAMPLE_BEANCOUNT_TEXT)
    assert not errors, f"Ledger parsing errors: {errors}"
    return entries, options
