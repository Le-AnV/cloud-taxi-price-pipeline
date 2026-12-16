"""Export or verify the FastAPI OpenAPI v1 contract snapshot."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from backend.app import app

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUTPUT = REPO_ROOT / "contracts" / "api" / "openapi.v1.json"


def render_openapi() -> str:
    """Return canonical formatted JSON for the live FastAPI OpenAPI schema."""

    return json.dumps(app.openapi(), indent=2, sort_keys=True) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Export or check the FastAPI OpenAPI v1 contract snapshot."
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT,
        help="Target path for the OpenAPI JSON snapshot.",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Exit non-zero if the committed snapshot differs from live app.openapi().",
    )
    args = parser.parse_args(argv)

    rendered = render_openapi()

    if args.check:
        if not args.output.exists():
            print(
                f"OpenAPI snapshot missing at {args.output}. "
                "Run `uv run python scripts/export_openapi.py` to generate it.",
                file=sys.stderr,
            )
            return 1
        existing = args.output.read_text(encoding="utf-8")
        if existing != rendered:
            print(
                f"OpenAPI snapshot drift detected in {args.output}. "
                "Run `uv run python scripts/export_openapi.py` and commit the update.",
                file=sys.stderr,
            )
            return 1
        print(f"OpenAPI snapshot is up to date: {args.output}")
        return 0

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(rendered, encoding="utf-8")
    print(f"Exported OpenAPI snapshot to {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
