"""Command line: `python -m psd_scraper dex update` and `python -m psd_scraper dex tier-changes`."""

import argparse
import logging
from collections.abc import Callable
from datetime import date
from pathlib import Path

from psd_scraper.sources.cache import DiskCache
from psd_scraper.sources.dex_update import DATASETS, FAILED, UNCHANGED, DatasetResult, update_dex
from psd_scraper.sources.http import HttpClient
from psd_scraper.storage.db import connect, migrate
from psd_scraper.storage.tiers import TierHistoryRow, first_load_times, get_tier_history

ClientFactory = Callable[[Path], HttpClient]

DEFAULT_DATA_DIR = Path("data")
NAME_WIDTH = 10


def default_client(cache_dir: Path) -> HttpClient:
    return HttpClient(cache=DiskCache(cache_dir), timeout=120.0)


def dataset_list(text: str) -> list[str]:
    """argparse type for --only: comma-separated dataset names."""
    names = []
    for part in text.split(","):
        name = part.strip()
        if name == "":
            continue
        if name not in DATASETS:
            choices = ", ".join(DATASETS)
            raise argparse.ArgumentTypeError(f"unknown dataset {name!r} (choose from {choices})")
        names.append(name)
    if len(names) == 0:
        raise argparse.ArgumentTypeError("no dataset names given")
    return names


def iso_date(text: str) -> str:
    """argparse type for --since: YYYY-MM-DD."""
    try:
        return date.fromisoformat(text).isoformat()
    except ValueError:
        raise argparse.ArgumentTypeError(f"not a YYYY-MM-DD date: {text!r}") from None


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="psd_scraper", description="Pokémon Showdown data.")
    commands = parser.add_subparsers(dest="command")

    dex = commands.add_parser("dex", help="Pokédex, moves, items, learnsets and tiers")
    dex_commands = dex.add_subparsers(dest="dex_command")

    update = dex_commands.add_parser("update", help="download dex data into the database")
    update.add_argument("--data-dir", type=Path, default=DEFAULT_DATA_DIR)
    update.add_argument(
        "--only",
        type=dataset_list,
        help="comma-separated datasets: " + ", ".join(DATASETS),
    )

    changes = dex_commands.add_parser("tier-changes", help="list recorded tier changes")
    changes.add_argument("--data-dir", type=Path, default=DEFAULT_DATA_DIR)
    changes.add_argument("--since", type=iso_date, help="only changes on or after YYYY-MM-DD")
    changes.add_argument("--section", help="only this section, e.g. natdexchampions")
    changes.add_argument("--species", help="only this species, e.g. garchomp")
    changes.add_argument(
        "--all", action="store_true", help="include first sightings from each section's first load"
    )
    return parser


def main(argv: list[str] | None = None, client_factory: ClientFactory | None = None) -> int:
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "dex" and args.dex_command == "update":
        if client_factory is None:
            client_factory = default_client
        return run_dex_update(args.data_dir, args.only, client_factory)
    if args.command == "dex" and args.dex_command == "tier-changes":
        return run_tier_changes(args.data_dir, args.since, args.section, args.species, args.all)
    parser.print_help()
    return 0


def run_dex_update(
    data_dir: Path, datasets: list[str] | None, client_factory: ClientFactory
) -> int:
    conn = connect(data_dir / "psd.db")
    client = client_factory(data_dir / "cache")
    try:
        migrate(conn)
        result = update_dex(client, conn, datasets)
    finally:
        client.close()
        conn.close()
    for item in result.results:
        print(describe(item))
        for section, reason in item.section_errors.items():
            if item.dataset == "tiers":
                print(f"  warning: tier section {section} skipped: {reason}")
            else:
                print(f"  warning: {item.dataset} {section} skipped: {reason}")
    if result.failed:
        return 1
    return 0


def describe(item: DatasetResult) -> str:
    """One output line per dataset: `loaded N`, `unchanged` or `FAILED: reason`."""
    name = item.dataset.ljust(NAME_WIDTH)
    if item.status == FAILED:
        return f"{name} FAILED: {item.error}"
    if item.dataset == "tiers":
        if item.status == UNCHANGED:
            return f"{name} unchanged, 0 tier changes"
        changes = item.tier_changes
        if changes is None:
            return f"{name} loaded {item.count} sections, 0 tier changes"
        return (
            f"{name} loaded {item.count} sections, {len(changes.changes)} tier changes"
            f" ({changes.count_new()} new, {changes.count_changed()} changed,"
            f" {changes.count_removed()} removed)"
        )
    if item.status == UNCHANGED:
        return f"{name} unchanged"
    if item.dataset == "champions":
        return f"{name} loaded {item.count} learnset rows, {item.override_count} overrides"
    return f"{name} loaded {item.count}"


def run_tier_changes(
    data_dir: Path,
    since: str | None,
    section: str | None,
    species: str | None,
    include_baseline: bool,
) -> int:
    conn = connect(data_dir / "psd.db")
    try:
        migrate(conn)
        rows = get_tier_history(conn, species_id=species, section=section, since=since)
        first_loads = first_load_times(conn)
    finally:
        conn.close()

    shown = 0
    for row in rows:
        if not include_baseline and is_baseline(row, first_loads):
            continue
        print(format_change(row))
        shown += 1
    if shown == 0:
        print("No tier changes recorded.")
    return 0


def is_baseline(row: TierHistoryRow, first_loads: dict[str, str]) -> bool:
    return row.old_tier is None and first_loads.get(row.section) == row.observed_at


def tier_or_dash(tier: str | None) -> str:
    if tier is None:
        return "-"
    return tier


def format_change(row: TierHistoryRow) -> str:
    day = row.observed_at[:10]
    return (
        f"{day}  {row.section.ljust(16)} {row.species_id.ljust(20)}"
        f" {tier_or_dash(row.old_tier)} -> {tier_or_dash(row.new_tier)}"
    )
