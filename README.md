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

#### Approach 3: Zero or Credit Balance Statements *(No Payment Due)*

For billing cycles where the statement balance is zero or in credit (no debt to settle), assert the balance and tag it with `statement: TRUE`. The dashboard automatically marks it as settled and suppresses due dates, remaining due, and action reminders:

```beancount
; Zero statement balance (no debt to settle)
2026-08-26 balance Liabilities:CreditCard:ZeroCard 0.00 GBP
  statement: TRUE

; Credit balance statement from cashback rewards or return overpayment
2026-08-25 balance Liabilities:CreditCard:Cashback 25.00 USD
  statement: TRUE
```

### 3. Record Repayments as Normal

Record your card repayments as standard double-entry transactions. The extension will automatically detect them:

```beancount
2026-09-05 * "ABC Bank" "Direct Debit Credit Card Repayment"
  Assets:Bank:CurrentAccount     -300.00 GBP
  Liabilities:CreditCard:ABCBank   300.00 GBP
```

### 4. View the Dashboard in Fava

Open Fava and navigate to the **Repayment** entry in the sidebar (or visit `http://localhost:5000/<your-ledger>/extension/FavaRepayment/`).

- **Multi-Level Sorting:** Active statements are automatically sorted by **Due Date** (earliest deadline first), then **Statement Date**, then **Account**. Zero-balance statements sort cleanly at the end.
- **Hide Settled Filter:** Use the interactive **Hide Settled Statements** toggle in the UI (or `'hide_settled': True` in config) to hide settled bills and focus on upcoming or overdue deadlines.
- **Clean Zero-Balance Display:** For statements with balance $\ge 0$, `—` is shown for Due Date, Remaining Due, and Actions rather than misleading countdowns or "No payments yet".

---

## ⚙️ Configuration Options

You can customize the extension behavior by passing a Python dictionary string in the `custom "fava-extension"` directive:

```beancount
2020-01-01 custom "fava-extension" "fava_repayment" "{
    'due_date_warning_days': 7,
    'include_refunds': True,
    'hide_settled': False,
    'account_patterns': ['^Liabilities:.*Credit.*', '^Liabilities:.*Card.*']
}"
```

| Option | Type | Default | Description |
| :--- | :--- | :--- | :--- |
| `due_date_warning_days` | `int` | `7` | Number of days before the due date to highlight statement as due soon. |
| `include_refunds` | `bool` | `True` | Whether merchant refunds / return credits reduce the statement due amount. |
| `hide_settled` | `bool` | `False` | Initial default for hiding settled/zero-balance statements in the dashboard table (can also be toggled in the UI). |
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

## 🔔 Due Date Notifications (Apprise-API & Telegram)

`fava-repayment` includes a standalone CLI notification tool that evaluates statement settlement deadlines and sends alerts via [Apprise-API](https://github.com/caronc/apprise-api) to **Telegram** (as well as Discord, Slack, Pushover, or 80+ other services supported by Apprise).

### Quick Dry-Run Test

Test against your ledger without sending real notifications:

```bash
fava-repayment notify /path/to/main.beancount --dry-run
```

### 1. Stateless Mode (Direct Apprise URLs)

Send notifications by passing your target Telegram bot URL directly:

```bash
fava-repayment notify /path/to/main.beancount \
  --apprise-url "http://localhost:8000/notify" \
  --urls "tgram://123456789:ABCDefGhIjKlMnOpQrStUvWxYz/987654321"
```

> **Tip:** You can set environment variables so sensitive tokens aren't written to shell history or scripts:
> ```bash
> export APPRISE_API_URL="http://localhost:8000/notify"
> export APPRISE_URLS="tgram://<bot_token>/<chat_id>"
> fava-repayment notify /path/to/main.beancount
> ```

### 2. Stateful Mode (Pre-configured Key in Apprise-API)

If you have already configured a notification profile under a key (e.g. `telegram` or `finance`) in your Apprise-API instance:

```bash
fava-repayment notify /path/to/main.beancount \
  --apprise-url "http://localhost:8000" \
  --key "telegram"
```

### CLI Notification Options

| Option | Default | Description |
| :--- | :--- | :--- |
| `--apprise-url` | `$APPRISE_API_URL` | Base URL of your Apprise-API service (e.g. `http://localhost:8000` or `http://localhost:8000/notify`). |
| `--urls` | `$APPRISE_URLS` | Comma-separated Apprise URLs (e.g. `tgram://<token>/<chat_id>`). |
| `--key` | `$APPRISE_KEY` | Saved config key in Apprise-API for stateful mode. |
| `--tags` | `$APPRISE_TAGS` | Tag filter for stateful notifications. |
| `--days` | `7,3,1,0` | Comma-separated days before due date to alert. `0` = alert on due date. |
| `--include-overdue` / `--no-overdue` | `True` | Whether to alert on unsettled overdue statements. |
| `--state-file` | `~/.cache/fava_repayment/notifications.json` | Path to state file to prevent duplicate alerts on the same day. |
| `--no-state` | `False` | Disable state caching. |
| `--dry-run` | `False` | Print formatted notification to stdout without making HTTP requests. |
| `--today YYYY-MM-DD` | Today | Override date for testing or simulation. |

### Automating with Cron or Systemd Timer

To receive a daily morning reminder at 09:00:

```cron
# Crontab entry: Run daily at 09:00
0 9 * * * APPRISE_API_URL="http://localhost:8000/notify" APPRISE_URLS="tgram://<token>/<chat_id>" /path/to/venv/bin/fava-repayment notify /path/to/main.beancount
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
