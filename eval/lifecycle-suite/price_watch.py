# Copyright (c) 2026 EGOGE
# SPDX-License-Identifier: Apache-2.0
"""The price watch (#216, change 2): compare the published price of the lifecycle suite's model with the committed one.

    price_watch.py [--prices FILE] [--page FILE]

Reads the committed price file (``prices/claude-sonnet-5-5.json`` by default) and the "Model pricing" table of the
public price page its ``source`` names (fetched over https, no key; ``--page`` reads a saved copy instead). Exit 0
when the model's row matches the committed prices, 1 when a price changed (each change is printed), 2 when the
table or the row cannot be found, since a changed page must be looked at as much as a changed price. A weekly CI job
runs it (``.github/workflows/price-watch.yml``); when it fails, re-read the prices, update this file and every
parameter block of an upcoming paid run (estimate.py's ``prices_as_of`` and ``prices_source``).

Standard library only.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
import urllib.request
from pathlib import Path
from typing import Any

SUITE_DIR = Path(__file__).resolve().parent
DEFAULT_PRICES = SUITE_DIR / "prices" / "claude-sonnet-5-5.json"
TABLE_HEADING = "## Model pricing"
# The table's columns, as the page names them, and the committed file's key for each.
COLUMNS = {
    "Base input tokens": "input",
    "5m cache writes": "cache_write_5m",
    "1h cache writes": "cache_write_1h",
    "Cache hits and refreshes": "cache_read",
    "Output tokens": "output",
}
FETCH_TIMEOUT_S = 30
_PRICE = re.compile(r"^\$(\d+(?:\.\d+)?) / MTok$")
_FOOTNOTE = re.compile(r"<sup>.*?</sup>")


class PageError(ValueError):
    """The page no longer holds the table or the row in the expected form."""


def _cells(line: str) -> list[str]:
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def published_prices(page: str, model: str) -> dict[str, float]:
    """The model's prices from the page's "Model pricing" table, keyed as in the committed file."""
    lines = page.splitlines()
    try:
        start = next(i for i, line in enumerate(lines) if line.strip() == TABLE_HEADING)
    except StopIteration:
        raise PageError(f"no {TABLE_HEADING!r} section") from None
    table: list[str] = []
    for line in lines[start + 1 :]:
        if line.lstrip().startswith("|"):
            table.append(line)
        elif table:
            break  # the table ends at the first line that is not a row
    if not table:
        raise PageError(f"no table under {TABLE_HEADING!r}")
    header = _cells(table[0])
    if header[0] != "Model" or set(COLUMNS) - set(header):
        raise PageError(f"the table's columns changed: {header}")
    for line in table[2:]:
        cells = _cells(line)
        if cells[0] != model:
            continue
        prices: dict[str, float] = {}
        for name, key in COLUMNS.items():
            cell = _FOOTNOTE.sub("", cells[header.index(name)]).strip()
            match = _PRICE.match(cell)
            if match is None:
                raise PageError(f"{model}: {name} is {cell!r}, not a '$N / MTok' price")
            prices[key] = float(match.group(1))
        return prices
    raise PageError(f"no row for {model!r} in the {TABLE_HEADING!r} table")


def differences(committed: dict[str, Any], published: dict[str, float]) -> list[str]:
    """One line per price that differs between the committed file and the page."""
    expected = committed["usd_per_mtok"]
    return [
        f"{key}: committed ${float(expected[key]):g}, published ${published[key]:g} per million tokens"
        for key in COLUMNS.values()
        if not math.isclose(float(expected[key]), published[key], rel_tol=0, abs_tol=1e-9)
    ]


def _fetch(url: str) -> str:
    if not url.startswith("https://"):
        raise PageError(f"the price source {url!r} is not an https URL")
    request = urllib.request.Request(url, headers={"User-Agent": "memkernel-price-watch"})
    with urllib.request.urlopen(request, timeout=FETCH_TIMEOUT_S) as response:  # noqa: S310 (https only, above)
        if not str(response.geturl()).startswith("https://"):  # urlopen follows redirects
            raise PageError(f"the price source redirected to {response.geturl()!r}, not an https URL")
        body: bytes = response.read()
    return body.decode("utf-8")


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Compare the published model price with the committed one (#216)")
    parser.add_argument("--prices", type=Path, default=DEFAULT_PRICES, help="the committed price file")
    parser.add_argument("--page", type=Path, help="a saved copy of the price page, instead of fetching it")
    args = parser.parse_args(argv)
    committed = json.loads(args.prices.read_text(encoding="utf-8"))
    try:
        page = args.page.read_text(encoding="utf-8") if args.page else _fetch(str(committed["source"]))
        published = published_prices(page, str(committed["page_model"]))
    except (OSError, PageError) as exc:
        print(f"price watch: {exc}; look at {committed['source']}", file=sys.stderr)
        return 2
    changed = differences(committed, published)
    if changed:
        for line in changed:
            print(f"price watch: {committed['model']}: {line}", file=sys.stderr)
        print(
            f"price watch: the prices of {committed['prices_as_of']} changed; update {args.prices.name} and the "
            "parameter block of every upcoming paid run",
            file=sys.stderr,
        )
        return 1
    print(f"price watch: {committed['model']}: the published prices match those of {committed['prices_as_of']}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
