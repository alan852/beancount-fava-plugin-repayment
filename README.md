# fava-repayment 💳

A **Fava** extension and **Beancount** plugin for automated credit card statement tracking and repayment settlement status.

Never miss a credit card payment deadline or wonder if a statement has been settled in full.

---

## ✨ Features

- **Automated Settlement Tracking:** Automatically detects payments made to credit cards from your bank accounts or merchant refunds and matches them against active statements.
- **Support for Native `balance` Assertions (Option A):** Uses Beancount's native `balance` directives with `due:` metadata so your statement cutoff verifies your ledger balance.
- **Custom `statement` Directive Support (Option B):** Also supports `custom "statement"` directives if you prefer decoupled statement logging.
- **Real-Time Settlement Status Badges:**
  - 🟢 **Settled** — Paid in full.
  - 🔵 **Overpaid** — Repaid more than statement amount.
  - 🟠 **Partially Paid** — Partial payment made, with interactive progress bar.
  - ⏱ **Pending** — Unpaid statement with days remaining.
  - 🔴 **Overdue** — Settlement deadline passed with unpaid balance.
- **Unbilled & Untracked Card Overview:** Discovers all credit card accounts in your ledger and alerts you to cards carrying debt without a statement logged yet, complete with a one-click **"Copy Statement Snippet"** helper.
- **Payment Breakdown Accordion:** Expand any active statement to see the matched transactions (date, amount, source bank account, or merchant return).
- **Dark & Light Mode Support:** Seamlessly matches Fava's native theme.

---

## 📦 Installation

Install `fava-repayment` using pip in the same Python environment where Fava is installed:

```bash
pip install fava-repayment
```

Or install in editable development mode from source:

```bash
git clone https://github.com/alan/beancount-fava-plugin-repayment.git
cd beancount-fava-plugin-repayment
pip install -e .
```

---

## 🚀 Quick Start

### 1. Enable the Extension in your Beancount file

Add the `custom "fava-extension"` directive near the top of your `.beancount` file:

```beancount
2020-01-01 custom "fava-extension" "fava_repayment" "{
    'due_date_warning_days': 7,
    'include_refunds': True
}"
```

### 2. Log Credit Card Statements

#### Approach 1: Native `balance` Directive with `due:` *(Recommended)*

When you receive your monthly credit card statement, assert the balance on the cutoff date and include the payment due date in metadata:

```beancount
; Statement cutoff date: 2026-08-27 (assert balance at start of next day)
2026-08-28 balance Liabilities:CreditCard:ABCBank -300.00 GBP
  due: 2026-09-18
  min_payment: 25.00 GBP   ; (Optional) Minimum payment required
```

#### Approach 2: Custom `statement` Directive

```beancount
2026-08-27 custom "statement" Liabilities:CreditCard:ABCBank 300.00 GBP 2026-09-18
  min_payment: 25.00 GBP
```

### 3. Record Repayments as Normal

Record your card repayments as standard double-entry transactions. The extension will automatically detect them:

```beancount
2026-09-05 * "ABC Bank" "Direct Debit Credit Card Repayment"
  Assets:Bank:CurrentAccount     -300.00 GBP
  Liabilities:CreditCard:ABCBank   300.00 GBP
```

### 4. View the Dashboard in Fava

Open Fava and navigate to the **Credit Card Repayment** entry in the sidebar (or visit `http://localhost:5000/<your-ledger>/extension/FavaRepayment/`).

---

## ⚙️ Configuration Options

You can customize the extension behavior by passing a Python dictionary string in the `custom "fava-extension"` directive:

```beancount
2020-01-01 custom "fava-extension" "fava_repayment" "{
    'due_date_warning_days': 7,
    'include_refunds': True,
    'account_patterns': ['^Liabilities:.*Credit.*', '^Liabilities:.*Card.*']
}"
```

| Option | Type | Default | Description |
| :--- | :--- | :--- | :--- |
| `due_date_warning_days` | `int` | `7` | Number of days before the due date to highlight statement as due soon. |
| `include_refunds` | `bool` | `True` | Whether merchant refunds / return credits reduce the statement due amount. |
| `tag` | `str` | `None` | (Optional) Restrict repayment detection only to transactions containing this tag (e.g. `'repayment'`). If omitted, all positive postings to the card are automatically matched. |
| `account_patterns` | `list[str]` | `['^Liabilities:.*Credit.*', '^Liabilities:.*Card.*', '^Liabilities:.*Loan.*']` | Regex patterns used to automatically discover credit card liability accounts. |

---

## 🛠 Advanced Controls & Overrides

- **Explicit Exclusions:** To exclude a transaction from being counted toward credit card repayment, add `#no-repayment` tag or `repayment: FALSE` metadata.
- **Account Opt-in:** Any account can be explicitly tracked by adding `repayment: TRUE` metadata to its `open` directive:
  ```beancount
  2024-01-01 open Liabilities:SpecialAccount USD
    repayment: TRUE
  ```

---

## 🧪 Running Tests

Run the test suite using pytest:

```bash
pytest -v
```

To run the interactive example with Fava:

```bash
fava examples/example.beancount
```

---

## 📄 License

MIT License.
