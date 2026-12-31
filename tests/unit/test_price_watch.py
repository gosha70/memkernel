# Copyright (c) 2026 EGOGE
# SPDX-License-Identifier: Apache-2.0
"""The price watch (#216, change 2): the published price of the lifecycle suite's model against the committed one."""

from __future__ import annotations

import json
import re
from typing import TYPE_CHECKING, Any

import pytest

from tests.unit._lifecycle_suite import SUITE_DIR, load

if TYPE_CHECKING:
    from pathlib import Path

price_watch = load("price_watch")

PAGE = """# Pricing

## Model pricing

The following table shows pricing for all Claude models:

| Model | Base input tokens | 5m cache writes | 1h cache writes | Cache hits and refreshes | Output tokens |
| :---- | :---- | :---- | :---- | :---- | :---- |
| Claude Opus 5.5 | $4 / MTok | $5 / MTok | $8 / MTok | $0.20 / MTok<sup>2</sup> | $20 / MTok |
| Claude Sonnet 5.5 | $2 / MTok | $2.50 / MTok | $4 / MTok | $0.10 / MTok<sup>2</sup> | $10 / MTok |

## Batch processing

| Model | Batch input | Batch output |
| :---- | :---- | :---- |
| Claude Sonnet 5.5 | $1 / MTok | $5 / MTok |
"""


def _committed() -> dict[str, Any]:
    data: dict[str, Any] = json.loads((SUITE_DIR / "prices" / "claude-sonnet-5-5.json").read_text(encoding="utf-8"))
    return data


def test_the_committed_file_matches_the_published_row() -> None:
    committed = _committed()
    published = price_watch.published_prices(PAGE, committed["page_model"])
    assert published == {"input": 2.0, "cache_write_5m": 2.5, "cache_write_1h": 4.0, "cache_read": 0.1, "output": 10.0}
    assert price_watch.differences(committed, published) == []


def test_the_model_table_is_read_not_the_batch_table() -> None:
    page = PAGE.replace("| Claude Sonnet 5.5 | $2 / MTok | $2.50", "| Claude Sonnet 5.4 | $2 / MTok | $2.50")
    with pytest.raises(price_watch.PageError, match="no row for 'Claude Sonnet 5.5'"):
        price_watch.published_prices(page, "Claude Sonnet 5.5")


def test_a_changed_price_is_reported() -> None:
    page = PAGE.replace("$0.10 / MTok<sup>2</sup> | $10 / MTok |", "$0.20 / MTok | $10 / MTok |")
    published = price_watch.published_prices(page, "Claude Sonnet 5.5")
    assert price_watch.differences(_committed(), published) == [
        "cache_read: committed $0.1, published $0.2 per million tokens"
    ]


@pytest.mark.parametrize(
    ("page", "message"),
    [
        (PAGE.replace("## Model pricing", "## Prices"), "no '## Model pricing' section"),
        (PAGE.replace("| 5m cache writes |", "| Cache writes |", 1), "the table's columns changed"),
        (PAGE.replace("| $2 / MTok | $2.50", "| Contact sales | $2.50"), "not a '$N / MTok' price"),
    ],
)
def test_a_changed_page_is_an_error(page: str, message: str) -> None:
    with pytest.raises(price_watch.PageError, match=re.escape(message)):
        price_watch.published_prices(page, "Claude Sonnet 5.5")


def test_the_cli_exits_0_1_or_2(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    page = tmp_path / "pricing.md"
    page.write_text(PAGE, encoding="utf-8")
    assert price_watch.main(["--page", str(page)]) == 0
    assert "match those of" in capsys.readouterr().out
    page.write_text(PAGE.replace("| $10 / MTok |\n\n## Batch", "| $12 / MTok |\n\n## Batch"), encoding="utf-8")
    assert price_watch.main(["--page", str(page)]) == 1
    err = capsys.readouterr().err
    assert "output: committed $10, published $12" in err and "update claude-sonnet-5-5.json" in err
    page.write_text("no table here", encoding="utf-8")
    assert price_watch.main(["--page", str(page)]) == 2
    assert "look at https://platform.claude.com/docs/en/about-claude/pricing.md" in capsys.readouterr().err


def test_only_an_https_source_is_fetched() -> None:
    with pytest.raises(price_watch.PageError, match="not an https URL"):
        price_watch._fetch("http://platform.claude.com/docs/en/about-claude/pricing.md")
