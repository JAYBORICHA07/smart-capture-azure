"""Use Smart Capture from the terminal, without the Functions host.

    python scripts/cli.py capture samples/receipt-cafe.png
    python scripts/cli.py list
    python scripts/cli.py ask "How much did I spend on food this month?"

Settings are read from environment variables, or from local.settings.json if present.
"""

from __future__ import annotations

import argparse
import json
import mimetypes
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from smartcapture import clients, search_index  # noqa: E402
from smartcapture.config import Settings  # noqa: E402
from smartcapture.pipeline import SmartCapture  # noqa: E402


def load_local_settings() -> None:
    path = ROOT / "local.settings.json"
    if path.exists():
        for key, value in json.loads(path.read_text())["Values"].items():
            os.environ.setdefault(key, value)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    cap = sub.add_parser("capture", help="extract, review and index one or more receipts")
    cap.add_argument("files", nargs="+", type=Path)
    sub.add_parser("list", help="show recent expenses")
    ask = sub.add_parser("ask", help="ask a question about your expenses")
    ask.add_argument("question")
    args = parser.parse_args()

    load_local_settings()
    settings = Settings.from_env()
    search_index.ensure_index(clients.search_index(settings), settings.search_index, settings.embedding_dimensions)
    app = SmartCapture.from_settings(settings)

    if args.command == "capture":
        for f in args.files:
            content_type = mimetypes.guess_type(f.name)[0] or "application/octet-stream"
            expense = app.capture(f.read_bytes(), content_type)
            print(json.dumps(expense.to_dict(), indent=2, ensure_ascii=False))
    elif args.command == "list":
        for e in app.list_expenses():
            flag = "REVIEW" if e.needs_review else "ok"
            print(
                f"{e.transaction_date or '?':10}  {e.merchant or '?':28.28}  {e.category:18}  "
                f"{e.currency or ''} {e.total if e.total is not None else '?':>9}  {flag}"
            )
    else:
        result = app.ask(args.question)
        print(result["answer"])
        for s in result["sources"][:8]:
            print(f"  [{s['ref']}] {s['merchant']} {s['date']} {s['currency'] or ''} {s['total']}")


if __name__ == "__main__":
    main()
