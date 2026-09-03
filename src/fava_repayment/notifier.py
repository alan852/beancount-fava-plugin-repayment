"""Apprise-API notification client and due date reminder engine for fava_repayment."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
import json
import logging
from pathlib import Path
from typing import Any, Iterable, Optional, Sequence
import urllib.error
import urllib.parse
import urllib.request

from fava_repayment.models import DashboardSummary, RepaymentStatus, StatementReport

logger = logging.getLogger(__name__)

DEFAULT_NOTIFY_DAYS = [7, 3, 1, 0]


class AppriseNotificationError(Exception):
    """Raised when an Apprise-API request fails."""


@dataclass
class NotificationCandidate:
    """A statement evaluated as candidate for sending an alert."""

    report: StatementReport
    account: str
    currency: str
    days_remaining: int
    is_overdue: bool
    remaining_due: Decimal

    @property
    def statement_key(self) -> str:
        stmt = self.report.statement
        due_str = stmt.due_date.isoformat() if stmt.due_date else "nodue"
        return f"{stmt.account}_{stmt.statement_date.isoformat()}_{due_str}"


class DeduplicationState:
    """Manages persistent tracking of sent notifications to avoid duplicate alerts."""

    def __init__(self, state_file: Optional[Path | str] = None) -> None:
        self.state_file = Path(state_file).expanduser().resolve() if state_file else None
        self._data: dict[str, dict[str, Any]] = {}
        self._load()

    def _load(self) -> None:
        if self.state_file and self.state_file.is_file():
            try:
                with open(self.state_file, "r", encoding="utf-8") as f:
                    content = json.load(f)
                    if isinstance(content, dict):
                        self._data = content.get("notified", {})
            except Exception as e:
                logger.warning("Failed to load notification state file %s: %s", self.state_file, e)
                self._data = {}

    def save(self) -> None:
        if not self.state_file:
            return
        try:
            self.state_file.parent.mkdir(parents=True, exist_ok=True)
            with open(self.state_file, "w", encoding="utf-8") as f:
                json.dump({"notified": self._data}, f, indent=2, sort_keys=True)
        except Exception as e:
            logger.warning("Failed to save notification state file %s: %s", self.state_file, e)

    def was_notified(self, candidate: NotificationCandidate, check_date: date) -> bool:
        """Return True if candidate was already notified on check_date for this reminder trigger."""
        key = candidate.statement_key
        record = self._data.get(key)
        if not record:
            return False
        # If notified today for this exact days_remaining trigger, skip
        last_date = record.get("last_notified_date")
        last_days = record.get("last_days_remaining")
        if last_date == check_date.isoformat() and last_days == candidate.days_remaining:
            return True
        return False

    def record_notified(self, candidate: NotificationCandidate, check_date: date) -> None:
        """Record candidate notification event."""
        key = candidate.statement_key
        self._data[key] = {
            "account": candidate.account,
            "due_date": candidate.report.statement.due_date.isoformat() if candidate.report.statement.due_date else None,
            "last_notified_date": check_date.isoformat(),
            "last_days_remaining": candidate.days_remaining,
            "remaining_due": str(candidate.remaining_due),
        }


class AppriseClient:
    """HTTP client for interacting with Apprise-API servers."""

    def __init__(
        self,
        base_url: str,
        urls: Optional[Sequence[str]] = None,
        tags: Optional[Sequence[str] | str] = None,
        key: Optional[str] = None,
        timeout: float = 15.0,
    ) -> None:
        """Initialize AppriseClient.

        Args:
            base_url: Apprise-API server URL (e.g. 'http://localhost:8000', 'http://localhost:8000/notify',
                      or 'http://localhost:8000/notify/mykey').
            urls: Target Apprise notification URLs (e.g. ['tgram://12345:ABC/67890']) for stateless calls.
            tags: Tag filter for stateful notifications.
            key: Config key for stateful notifications.
            timeout: Network request timeout in seconds.
        """
        self.base_url = base_url.rstrip("/")
        self.urls = list(urls) if urls else []
        self.tags = tags
        self.key = key
        self.timeout = timeout

    def _resolve_endpoint(self, key: Optional[str] = None) -> str:
        """Determine target API URL based on configuration."""
        eff_key = key or self.key
        parsed = urllib.parse.urlparse(self.base_url)
        path = parsed.path.rstrip("/")

        # Case 1: Base URL already specifies /notify/<key>
        if "/notify/" in path:
            return self.base_url

        # Case 2: Base URL specifies /notify
        if path.endswith("/notify"):
            if eff_key:
                return f"{self.base_url}/{eff_key}"
            return self.base_url

        # Case 3: Base URL is root host (e.g. http://localhost:8000)
        if eff_key:
            return f"{self.base_url}/notify/{eff_key}"
        return f"{self.base_url}/notify"

    def send(
        self,
        body: str,
        title: Optional[str] = None,
        notify_type: str = "warning",
        notify_format: str = "markdown",
        key: Optional[str] = None,
        urls: Optional[Sequence[str]] = None,
        tags: Optional[Sequence[str] | str] = None,
    ) -> dict[str, Any]:
        """Send notification via Apprise-API.

        Returns:
            Decoded response dict or status info.

        Raises:
            AppriseNotificationError: If the HTTP request fails.
        """
        target_url = self._resolve_endpoint(key=key)
        eff_urls = list(urls) if urls is not None else self.urls
        eff_tags = tags if tags is not None else self.tags

        payload: dict[str, Any] = {
            "body": body,
            "type": notify_type,
            "format": notify_format,
        }
        if title:
            payload["title"] = title

        # If endpoint is stateless (/notify without key), attach urls if present
        is_stateless = target_url.endswith("/notify")
        if is_stateless:
            if eff_urls:
                payload["urls"] = eff_urls
        else:
            # Stateful endpoint (/notify/{KEY})
            if eff_tags:
                payload["tags"] = eff_tags

        json_data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            target_url,
            data=json_data,
            headers={
                "Content-Type": "application/json; charset=utf-8",
                "Accept": "application/json, text/plain, */*",
                "User-Agent": "fava-repayment/0.1.0",
            },
            method="POST",
        )

        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                resp_code = resp.getcode()
                resp_body = resp.read().decode("utf-8", errors="replace")
                if resp_code not in (200, 204):
                    raise AppriseNotificationError(
                        f"Apprise-API returned HTTP {resp_code}: {resp_body}"
                    )
                try:
                    return json.loads(resp_body) if resp_body else {"status": "ok", "code": resp_code}
                except json.JSONDecodeError:
                    return {"status": "ok", "code": resp_code, "response": resp_body}
        except urllib.error.HTTPError as e:
            err_body = e.read().decode("utf-8", errors="replace")
            raise AppriseNotificationError(
                f"Apprise-API HTTP {e.code} error: {err_body or e.reason}"
            ) from e
        except urllib.error.URLError as e:
            raise AppriseNotificationError(
                f"Failed to connect to Apprise-API at {target_url}: {e.reason}"
            ) from e


def format_amount(amount: Decimal, currency: str) -> str:
    """Format decimal amount with currency symbol or code."""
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
        return f"{sym}{amount:,.2f}"
    return f"{amount:,.2f} {currency}"


def find_due_candidates(
    summary: DashboardSummary,
    today: date,
    notify_days: Sequence[int] = DEFAULT_NOTIFY_DAYS,
    include_overdue: bool = True,
    state: Optional[DeduplicationState] = None,
) -> list[NotificationCandidate]:
    """Inspect evaluated dashboard summary and identify statements that require notification."""
    candidates: list[NotificationCandidate] = []
    seen_keys: set[str] = set()

    for acct_summary in summary.accounts:
        all_reports: list[StatementReport] = []
        if acct_summary.latest_statement:
            all_reports.append(acct_summary.latest_statement)
        for h in acct_summary.historical_statements:
            if not h.is_settled and h.remaining_due > Decimal("0.00"):
                all_reports.append(h)

        for report in all_reports:
            stmt = report.statement
            if report.is_settled or report.remaining_due <= Decimal("0.00"):
                continue
            if not stmt.due_date:
                continue

            days_remaining = (stmt.due_date - today).days
            is_overdue = days_remaining < 0

            # Match criteria
            should_notify = False
            if is_overdue:
                if include_overdue:
                    should_notify = True
            elif days_remaining in notify_days:
                should_notify = True

            if not should_notify:
                continue

            candidate = NotificationCandidate(
                report=report,
                account=acct_summary.account,
                currency=acct_summary.currency,
                days_remaining=days_remaining,
                is_overdue=is_overdue,
                remaining_due=report.remaining_due,
            )

            if candidate.statement_key in seen_keys:
                continue
            seen_keys.add(candidate.statement_key)

            if state and state.was_notified(candidate, today):
                continue

            candidates.append(candidate)

    # Sort candidates: Overdue first, then soonest due date
    candidates.sort(key=lambda c: (0 if c.is_overdue else 1, c.days_remaining, c.account))
    return candidates


def compose_notification_message(
    candidates: Sequence[NotificationCandidate],
    today: date,
) -> tuple[str, str, str]:
    """Build notification (title, body, notify_type) for candidates in Markdown format."""
    if not candidates:
        return ("", "", "info")

    has_overdue = any(c.is_overdue for c in candidates)
    has_due_today = any(c.days_remaining == 0 for c in candidates)

    if has_overdue:
        title = f"⚠️ Overdue Credit Card Payment ({len(candidates)} statement{'s' if len(candidates) > 1 else ''})"
        notify_type = "failure"
    elif has_due_today:
        title = f"💳 Credit Card Payment Due Today ({len(candidates)} statement{'s' if len(candidates) > 1 else ''})"
        notify_type = "warning"
    else:
        title = f"🔔 Credit Card Payment Reminder ({len(candidates)} upcoming)"
        notify_type = "info"

    lines: list[str] = [
        f"**Credit Card Settlement Reminder** — *{today.isoformat()}*",
        "",
    ]

    for cand in candidates:
        stmt = cand.report.statement
        clean_name = cand.account.split(":")[-1]
        rem_str = format_amount(cand.remaining_due, cand.currency)
        total_str = format_amount(stmt.balance, cand.currency)

        if cand.is_overdue:
            overdue_days = abs(cand.days_remaining)
            status_badge = f"⚠️ **OVERDUE** by {overdue_days} day{'s' if overdue_days > 1 else ''}"
        elif cand.days_remaining == 0:
            status_badge = "🚨 **DUE TODAY**"
        elif cand.days_remaining == 1:
            status_badge = "⏳ **Due tomorrow** (1 day left)"
        else:
            status_badge = f"⏱ Due in {cand.days_remaining} days"

        lines.append(f"💳 **{clean_name}** (`{cand.account}`)")
        lines.append(f"• **Status:** {status_badge}")
        lines.append(f"• **Due Date:** `{stmt.due_date.isoformat() if stmt.due_date else 'N/A'}`")
        lines.append(f"• **Remaining Due:** **{rem_str}** *(Statement: {total_str})*")

        if cand.report.total_paid > Decimal("0.00"):
            paid_str = format_amount(cand.report.total_paid, cand.currency)
            lines.append(f"• **Paid So Far:** {paid_str} ({cand.report.percent_paid:.0f}%)")

        if stmt.min_payment and stmt.min_payment > Decimal("0.00"):
            min_str = format_amount(stmt.min_payment, cand.currency)
            lines.append(f"• **Min Payment:** {min_str}")

        lines.append("")

    lines.append("Check your Fava Repayment dashboard for full breakdown.")
    body = "\n".join(lines).strip()
    return title, body, notify_type


def send_due_date_notifications(
    summary: DashboardSummary,
    apprise_client: Optional[AppriseClient],
    today: Optional[date] = None,
    notify_days: Sequence[int] = DEFAULT_NOTIFY_DAYS,
    include_overdue: bool = True,
    state: Optional[DeduplicationState] = None,
    dry_run: bool = False,
) -> tuple[int, Optional[dict[str, Any]]]:
    """Evaluate statements and send Apprise notification if candidates exist.

    Args:
        summary: The DashboardSummary evaluated from ledger entries.
        apprise_client: Initialized AppriseClient (can be None if dry_run).
        today: Current date override (defaults to date.today()).
        notify_days: Sequence of integer day thresholds before due date to alert.
        include_overdue: Whether to alert on overdue statements.
        state: Optional DeduplicationState instance to record/filter sent alerts.
        dry_run: If True, do not send actual network request.

    Returns:
        tuple (number_of_candidates_notified, api_response_or_info_dict)
    """
    check_date = today or date.today()
    candidates = find_due_candidates(
        summary=summary,
        today=check_date,
        notify_days=notify_days,
        include_overdue=include_overdue,
        state=state,
    )

    if not candidates:
        return 0, None

    title, body, notify_type = compose_notification_message(candidates, today=check_date)

    if dry_run:
        result: dict[str, Any] = {
            "dry_run": True,
            "title": title,
            "body": body,
            "type": notify_type,
            "count": len(candidates),
        }
        return len(candidates), result

    if not apprise_client:
        raise ValueError("apprise_client must be provided when dry_run is False")

    resp = apprise_client.send(
        body=body,
        title=title,
        notify_type=notify_type,
        notify_format="markdown",
    )

    if state:
        for cand in candidates:
            state.record_notified(cand, check_date)
        state.save()

    return len(candidates), resp
