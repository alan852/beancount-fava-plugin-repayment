"""Command Line Interface for fava_repayment."""

from __future__ import annotations

import argparse
from datetime import date, datetime
import logging
import os
from pathlib import Path
import sys
from typing import Optional, Sequence

from beancount.loader import load_file

from fava_repayment.collector import build_dashboard_summary
from fava_repayment.notifier import (
    DEFAULT_NOTIFY_DAYS,
    AppriseClient,
    AppriseNotificationError,
    DeduplicationState,
    compose_notification_message,
    find_due_candidates,
    format_amount,
    send_due_date_notifications,
)

logger = logging.getLogger("fava_repayment")


def parse_days(val: str) -> list[int]:
    """Parse comma-separated days string into list of integers."""
    try:
        return [int(x.strip()) for x in val.split(",") if x.strip()]
    except ValueError as e:
        raise argparse.ArgumentTypeError(f"Invalid days specification '{val}': {e}") from e


def parse_date_arg(val: str) -> date:
    """Parse YYYY-MM-DD date argument."""
    try:
        return datetime.strptime(val.strip(), "%Y-%m-%d").date()
    except ValueError as e:
        raise argparse.ArgumentTypeError(f"Invalid date format '{val}', expected YYYY-MM-DD") from e


def build_parser() -> argparse.ArgumentParser:
    """Build argument parser for the fava-repayment CLI."""
    parser = argparse.ArgumentParser(
        prog="fava-repayment",
        description="CLI utilities for fava-repayment (credit card statement repayment tracker).",
    )
    subparsers = parser.add_subparsers(dest="command", help="Subcommand to execute")

    # 'notify' command
    notify_parser = subparsers.add_parser(
        "notify",
        help="Check statement due dates and send notifications via Apprise-API.",
        description="Evaluate credit card statement settlement status and send due date alerts via Apprise-API.",
    )
    notify_parser.add_argument(
        "beancount_file",
        type=str,
        help="Path to your Beancount ledger file.",
    )
    notify_parser.add_argument(
        "--apprise-url",
        type=str,
        default=os.environ.get("APPRISE_API_URL"),
        help="Apprise-API server URL (e.g. 'http://localhost:8000/notify' or env APPRISE_API_URL).",
    )
    notify_parser.add_argument(
        "--key",
        type=str,
        default=os.environ.get("APPRISE_KEY"),
        help="Config key for stateful Apprise-API mode (e.g. 'POST /notify/<key>' or env APPRISE_KEY).",
    )
    notify_parser.add_argument(
        "--urls",
        type=str,
        default=os.environ.get("APPRISE_URLS"),
        help="Comma-separated Apprise notification URLs for stateless mode (e.g. 'tgram://token/chat_id').",
    )
    notify_parser.add_argument(
        "--tags",
        type=str,
        default=os.environ.get("APPRISE_TAGS"),
        help="Tag filter for stateful Apprise-API notifications.",
    )
    notify_parser.add_argument(
        "--days",
        type=parse_days,
        default=DEFAULT_NOTIFY_DAYS,
        help="Comma-separated days before due date to alert (default: '7,3,1,0').",
    )
    notify_parser.add_argument(
        "--include-overdue",
        action="store_true",
        default=True,
        help="Alert on unsettled overdue statements (default: True).",
    )
    notify_parser.add_argument(
        "--no-overdue",
        action="store_false",
        dest="include_overdue",
        help="Do not alert on overdue statements.",
    )
    notify_parser.add_argument(
        "--today",
        type=parse_date_arg,
        default=None,
        help="Simulate running on a specific date (format: YYYY-MM-DD).",
    )
    notify_parser.add_argument(
        "--state-file",
        type=str,
        default=os.path.expanduser("~/.cache/fava_repayment/notifications.json"),
        help="Path to JSON file tracking sent alerts to prevent duplicates (default: ~/.cache/fava_repayment/notifications.json).",
    )
    notify_parser.add_argument(
        "--no-state",
        action="store_true",
        help="Disable deduplication state caching.",
    )
    notify_parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Display notifications to stdout without sending any HTTP requests.",
    )
    notify_parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Enable verbose output.",
    )

    return parser


def run_notify(args: argparse.Namespace) -> int:
    """Execute the notify subcommand."""
    log_level = logging.DEBUG if args.verbose else logging.INFO
    logging.basicConfig(level=log_level, format="%(levelname)s: %(message)s")

    beancount_path = Path(args.beancount_file).resolve()
    if not beancount_path.is_file():
        sys.stderr.write(f"Error: Beancount file '{beancount_path}' not found.\n")
        return 1

    check_date = args.today or date.today()
    if args.verbose:
        logger.info("Evaluating ledger %s for date %s", beancount_path, check_date)

    try:
        entries, errors, options_map = load_file(str(beancount_path))
        if errors and args.verbose:
            logger.warning("Beancount loader encountered %d syntax/validation errors", len(errors))
    except Exception as e:
        sys.stderr.write(f"Error loading Beancount file '{beancount_path}': {e}\n")
        return 1

    summary = build_dashboard_summary(entries, today=check_date)

    # Initialize deduplication state
    state = None
    if not args.no_state and args.state_file:
        state = DeduplicationState(state_file=args.state_file)

    candidates = find_due_candidates(
        summary=summary,
        today=check_date,
        notify_days=args.days,
        include_overdue=args.include_overdue,
        state=state,
    )

    if not candidates:
        print(f"[{check_date.isoformat()}] No statements due or requiring notification.")
        return 0

    title, body, notify_type = compose_notification_message(candidates, today=check_date)

    if args.dry_run:
        print(f"\n--- [DRY RUN] Apprise-API Notification ({notify_type.upper()}) ---")
        print(f"Title: {title}")
        print("-" * 50)
        print(body)
        print("-" * 50)
        print(f"Candidates matched: {len(candidates)}")
        return 0

    # Ensure apprise_url is provided for real dispatch
    apprise_url = args.apprise_url
    if not apprise_url:
        sys.stderr.write(
            "Error: --apprise-url or APPRISE_API_URL environment variable is required to send notifications.\n"
            "Use --dry-run to preview the notification without sending.\n"
        )
        return 1

    # Parse stateless URLs if provided
    urls = [u.strip() for u in args.urls.split(",") if u.strip()] if args.urls else None
    tags = [t.strip() for t in args.tags.split(",") if t.strip()] if args.tags else None

    client = AppriseClient(
        base_url=apprise_url,
        urls=urls,
        tags=tags,
        key=args.key,
    )

    print(f"Sending notification for {len(candidates)} statement(s) to Apprise-API ({apprise_url})...")
    try:
        count, resp = send_due_date_notifications(
            summary=summary,
            apprise_client=client,
            today=check_date,
            notify_days=args.days,
            include_overdue=args.include_overdue,
            state=state,
            dry_run=False,
        )
        print(f"✓ Notification successfully dispatched ({count} statement(s)). Response: {resp}")
        return 0
    except AppriseNotificationError as e:
        sys.stderr.write(f"Error sending Apprise-API notification: {e}\n")
        return 2
    except Exception as e:
        sys.stderr.write(f"Unexpected error: {e}\n")
        return 3


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Main CLI entry point."""
    parser = build_parser()

    # If first argument is a beancount file and not a command, default to 'notify'
    args_list = list(argv) if argv is not None else sys.argv[1:]
    if args_list and not args_list[0].startswith("-") and args_list[0] not in ("notify", "-h", "--help"):
        # Assume shorthand: fava-repayment myledger.beancount -> fava-repayment notify myledger.beancount
        args_list = ["notify"] + args_list

    args = parser.parse_args(args_list)

    if args.command == "notify":
        return run_notify(args)

    parser.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
