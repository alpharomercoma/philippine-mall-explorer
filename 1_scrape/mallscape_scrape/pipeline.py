"""Stage 1 entry point: scrape chains and write this stage's artifacts.

Owns everything about producing a snapshot's `1_scrape/` directory, including
the carry-forward rule that keeps a single-chain run from silently dropping
the other chains.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import re
from pathlib import Path

import pandas as pd

from mallscape_core import config, storage
from mallscape_core.geo import region_for
from mallscape_scrape import geocode, validate
from mallscape_scrape.fetch import Fetcher, redact
from mallscape_scrape.registry_of_scrapers import SCRAPERS

# How far back `carry_failed_malls` may reach for a failed mall's rows:
# about three monthly snapshots. Older than that, an empty mall is the
# honest answer and the failing check says why.
CARRY_MAX_DAYS = 100


def run(chains: list[str], run_date: str, rate: float) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Scrape `chains` one after another, then assemble the snapshot.

    The same two steps CI runs as separate jobs, one per chain and then one to
    assemble, so a local run and a CI run go through the same code.
    """
    # A rerun that dies before writing its own record must not leave an
    # earlier attempt's clean one behind for `check` to vouch for.
    health_path(run_date).unlink(missing_ok=True)
    for name in chains:
        scrape_part(name, run_date, rate)
    return assemble(chains, run_date)


def part_path(run_date: str, chain: str) -> Path:
    # Outside snapshots/, which the monthly run commits: a part is the hand-off
    # between one chain's job and the assembly, not part of the record.
    return storage.DATA_DIR / "parts" / run_date / f"{chain}.json"


def scrape_part(name: str, run_date: str, rate: float) -> dict:
    """Scrape one chain and write what it found to its part file.

    A chain that fails outright still writes a part, holding only the reason,
    so the assembly can tell a chain that failed from one that never reported.
    Returns the part.
    """
    path = part_path(run_date, name)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.unlink(missing_ok=True)
    part: dict = {"chain": name, "error": None}
    cls = SCRAPERS[name]
    # Only the chains that refuse this runner's IP pay for proxy traffic.
    proxy = config.PROXY_URL if name in config.PROXY_CHAINS else None
    fetcher = Fetcher(
        storage.cache_dir(run_date, name), rate=rate, headers=cls.extra_headers, proxy=proxy
    )
    scraper = cls(fetcher)
    try:
        malls, stores = scraper.scrape_all()
    except Exception as exc:
        # One operator refusing this runner's IP outright (SM's WAF blocks
        # cloud address ranges wholesale) must not cost the other nine
        # their month. The chain contributes nothing here, which the
        # collapse reconciliation in `assemble` turns into last month's rows.
        part["error"] = redact(f"{type(exc).__name__}: {exc}")
        print(f"[{name}] FAILED: {part['error']}")
    else:
        print(
            f"[{name}] done: {len(malls)} malls, {len(stores)} stores "
            f"({fetcher.requests_made} requests, {fetcher.cache_hits} cache hits)"
        )
        part.update(
            malls=[m.to_row() for m in malls],
            stores=[s.to_row() for s in stores],
            warnings=scraper.warnings,
            failed=scraper.failed,
            alerts=scraper.alerts,
            confirmed_empty=scraper.confirmed_empty,
        )
    finally:
        fetcher.close()
    path.write_text(json.dumps(part, ensure_ascii=False))
    return part


def assemble(chains: list[str], run_date: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Combine the chains' parts into the snapshot, its run report and its
    health record. Reads only the parts, the committed snapshots and the
    registry, so it needs no network."""
    all_malls, all_stores, warnings = [], [], []
    confirmed_empty: set[tuple[str, str]] = set()
    failed_chains: dict[str, str] = {}
    failed_malls: dict[str, dict[str, str]] = {}
    alerts: dict[str, list[str]] = {}
    health_path(run_date).unlink(missing_ok=True)

    # Seed from this date's snapshot if it exists, else carry the previous run
    # forward, so scraping one chain never drops the rest.
    prev_malls = storage.read(run_date, storage.SCRAPE, "malls")
    prev_stores = storage.read(run_date, storage.SCRAPE, "stores")
    partial = len(chains) < len(SCRAPERS)
    if prev_malls is None and partial:
        carry_from = storage.previous_run(run_date)
        if carry_from:
            prev_malls = storage.read(carry_from, storage.SCRAPE, "malls")
            prev_stores = storage.read(carry_from, storage.SCRAPE, "stores")
            if prev_malls is not None:
                kept = sorted(set(prev_malls["chain"]) - set(chains))
                print(f"[scrape] carrying forward {carry_from} for chains: {kept}")

    succeeded = 0
    for name in chains:
        path = part_path(run_date, name)
        if path.exists():
            part = json.loads(path.read_text())
        else:
            # Its job died before writing even a failure: a crashed runner, a
            # timeout, a failed install. Treated like any other failed chain.
            part = {"error": "no result: its scrape ended before writing one"}
        if part["error"]:
            reason = part["error"]
            warnings.append(
                f"[{name}] scrape failed entirely ({reason}); "
                "expecting the previous snapshot's rows to be carried forward"
            )
            failed_chains[name] = reason
            continue
        succeeded += 1
        all_malls.extend(part["malls"])
        all_stores.extend(part["stores"])
        warnings.extend(part["warnings"])
        if part["failed"]:
            failed_malls[name] = part["failed"]
        if part["alerts"]:
            alerts[name] = part["alerts"]
        confirmed_empty.update((name, mall_id) for mall_id in part["confirmed_empty"])
    if not succeeded:
        raise SystemExit(
            "every chain failed to scrape; that is this runner's network, not "
            "ten simultaneous site redesigns. Nothing written."
        )

    # Only three operators publish a region. Fill the rest from name and
    # address so region filtering reaches every property, and report whatever
    # still cannot be resolved rather than leaving it silently null.
    unresolved = []
    for row in all_malls:
        if not row.get("region"):
            row["region"] = region_for(row.get("mall_name"), row.get("address"))
            if not row["region"]:
                unresolved.append(row["mall_id"])
    if unresolved:
        print(f"[scrape] region unresolved for {len(unresolved)} malls: {sorted(unresolved)[:8]}")

    malls_df = pd.DataFrame(all_malls)
    stores_df = pd.DataFrame(all_stores)
    # Stamp only what was fetched now; carried rows keep their true date so a
    # stale chain is never presented as fresh.
    malls_df["scraped_at"] = run_date
    stores_df["scraped_at"] = run_date
    if prev_malls is not None and partial:
        # ignore_index because both sides count from zero: without it the joined
        # frame has each low label twice, and any later `.at[label] = ...` write
        # hits both rows. That is how four Pasay properties ended up on Ortigas
        # coordinates, drawn on the map as confidently as the correct ones.
        malls_df = pd.concat(
            [prev_malls[~prev_malls["chain"].isin(chains)], malls_df], ignore_index=True
        )
        stores_df = pd.concat(
            [prev_stores[~prev_stores["chain"].isin(chains)], stores_df], ignore_index=True
        )

    malls_df, stores_df, carried = reconcile_collapse(run_date, malls_df, stores_df)
    stores_df, kept = carry_failed_malls(run_date, malls_df, stores_df, failed_malls, set(failed_chains))
    warnings.extend(
        f"[{chain}] {mall_id}: scrape failed; kept its {n:,} stores from the {date} snapshot"
        for (chain, mall_id), (date, n) in sorted(kept.items())
    )
    if carried:
        confirmed_empty = {(c, m) for c, m in confirmed_empty if c not in carried}
        warnings.extend(
            f"[{chain}] listings collapsed against the previous snapshot; carried "
            f"that snapshot's rows forward instead (their `fetched` date says so)"
            for chain in sorted(carried)
        )

    malls_df = place(malls_df)

    storage.validate_snapshot_frames(malls_df, stores_df)
    storage.write(run_date, storage.SCRAPE, "malls", malls_df)
    storage.write(run_date, storage.SCRAPE, "stores", stores_df)
    report = validate.build_report(run_date, malls_df, stores_df, warnings, confirmed_empty)
    storage.write_text(run_date, storage.SCRAPE, "run_report.md", report)
    print("\n" + report)
    # Everything in here is already redacted: warnings and failure reasons are
    # redacted where they are made. `mallscape check` reads this file.
    health = validate.health(
        run_date, malls_df, stores_df, chains=chains, failed_chains=failed_chains,
        carried=carried, failed_malls=failed_malls, alerts=alerts,
    )
    storage.write_text(run_date, storage.SCRAPE, "health.json", json.dumps(health, indent=2, ensure_ascii=False) + "\n")
    return malls_df, stores_df


def health_path(run_date: str) -> Path:
    # Not stage_dir(), which would create an empty snapshot for a bad date.
    return storage.DATA_DIR / "snapshots" / run_date / storage.SCRAPE / "health.json"


def check(run_date: str) -> bool:
    """Print what the scrape for `run_date` found that someone has to act on.

    Reads the health record `run` writes; False when it holds problems, or
    when there is no record at all, because a scrape that never got as far as
    writing one is the loudest failure of the lot.
    """
    path = health_path(run_date)
    if not path.exists():
        print(f"- no health record for {run_date}: the scrape did not finish")
        return False
    health = json.loads(path.read_text())
    problems, notices = health["problems"], health["notices"]
    if problems:
        print(f"{len(problems)} problem(s) in the {run_date} scrape:\n")
        print("\n".join(f"- {p}" for p in problems))
    else:
        print(f"No problems in the {run_date} scrape.")
    if notices:
        print("\nWorth a look, not failing the check:\n")
        print("\n".join(f"- {n}" for n in notices))
    return not problems


def carry_failed_malls(
    run_date: str,
    malls_df: pd.DataFrame,
    stores_df: pd.DataFrame,
    failed_malls: dict[str, dict[str, str]],
    skip_chains: set[str],
) -> tuple[pd.DataFrame, dict[tuple[str, str], tuple[str, int]]]:
    """Keep the last known rows for any single mall whose scrape raised.

    `reconcile_collapse` protects a chain that collapses as a whole, but one
    failed mall inside a healthy chain fell through it: on 2026-12-02 Farmers
    Plaza's scrape raised and the monthly run published it with 0 tenants
    against 205 the month before. A mall that raised is not an empty mall, so
    it keeps the rows of the newest earlier snapshot that has any. Those rows
    keep their own `scraped_at`, which says how stale they are, and the mall
    stays in `failed_malls`, so the weekly check still fails until the scraper
    is fixed.

    The search walks back past snapshots where the mall's scrape also failed
    (Farmers Plaza on 2026-12-02), and past any whose health record cannot
    say. It stops at one whose health record shows the chain scraped cleanly
    with the mall listed and empty: that run saw the directory empty, and
    restoring older tenants past it could bring back a closed mall's shops.
    Rows whose own `scraped_at` is older than CARRY_MAX_DAYS are never
    carried, however many snapshots carried them before.

    Only malls in this run's mall rows are carried, so a store never lands
    without its mall. A chain carried whole by `reconcile_collapse` is
    searched too: its rows are the previous snapshot's, which may already
    lack the mall.

    Returns the stores frame and, per carried mall, (snapshot date, row count).
    """
    present = set(zip(malls_df["chain"], malls_df["mall_id"], strict=True)) if not malls_df.empty else set()
    wanted = {
        (chain, mall_id)
        for chain, malls in failed_malls.items()
        if chain not in skip_chains
        for mall_id in malls
    } & present
    if not stores_df.empty:
        wanted -= set(zip(stores_df["chain"], stores_df["mall_id"], strict=True))
    found: dict[tuple[str, str], tuple[str, int]] = {}
    pieces = [stores_df]
    oldest = (dt.date.fromisoformat(run_date) - dt.timedelta(days=CARRY_MAX_DAYS)).isoformat()
    for date in sorted((r for r in storage.runs() if oldest <= r < run_date), reverse=True):
        if not wanted:
            break
        prev = storage.read(date, storage.SCRAPE, "stores")
        if prev is None or prev.empty:
            continue
        prev_malls = storage.read(date, storage.SCRAPE, "malls")
        listed = set() if prev_malls is None else set(zip(prev_malls["chain"], prev_malls["mall_id"], strict=True))
        clean = _scraped_cleanly(date)
        for chain, mall_id in sorted(wanted):
            rows = prev[(prev["chain"] == chain) & (prev["mall_id"] == mall_id)]
            if "scraped_at" in rows.columns:
                rows = rows[rows["scraped_at"].astype(str) >= oldest]
            if len(rows):
                pieces.append(rows)
                found[(chain, mall_id)] = (date, len(rows))
                wanted.discard((chain, mall_id))
            elif (chain, mall_id) in listed and (chain, mall_id) in clean:
                wanted.discard((chain, mall_id))  # seen empty by a clean scrape
    if not found:
        return stores_df, {}
    return pd.concat(pieces, ignore_index=True), found


def _scraped_cleanly(run_date: str) -> set[tuple[str, str]]:
    """(chain, mall_id) of every mall that run scraped without failing: its
    chain was scraped, neither failed outright nor carried forward, and the
    mall itself did not raise. Read from the run's health record; a run
    without one vouches for nothing."""
    path = health_path(run_date)
    malls = storage.read(run_date, storage.SCRAPE, "malls")
    if not path.exists() or malls is None:
        return set()
    health = json.loads(path.read_text())
    bad_chains, bad_malls = set(), set()
    for problem in health["problems"]:
        chain, _, rest = problem.partition(": ")
        if rest.startswith(("scrape failed entirely", "listings collapsed")):
            bad_chains.add(chain)
        match = re.match(r"FAILED ([^:]+):", rest)
        if match:
            bad_malls.add((chain, match.group(1)))
    ok_chains = set(health.get("chains", [])) - bad_chains
    return {
        (chain, mall_id)
        for chain, mall_id in zip(malls["chain"], malls["mall_id"], strict=True)
        if chain in ok_chains and (chain, mall_id) not in bad_malls
    }


def reconcile_collapse(
    run_date: str, malls_df: pd.DataFrame, stores_df: pd.DataFrame
) -> tuple[pd.DataFrame, pd.DataFrame, set[str]]:
    """Keep last month's rows for any chain whose listings collapsed.

    A directory that served hundreds of tenants last month and near zero today
    is almost always the operator's site breaking, not the malls emptying;
    Araneta's directory served empty gallery markup through 2026-08 while its
    per-tenant records were still live. For an unattended monthly run the
    least-wrong answer is the previous snapshot's rows for that chain alone:
    stale beats gone, the chain's `fetched` date in the report says exactly
    how stale, and every other chain stays fresh. When the shrink is real,
    set MALLSCAPE_ACCEPT_COLLAPSE to the chain names (comma separated, or
    "all") for that one run and the new rows are kept as scraped.

    Returns the possibly spliced frames and the chains carried forward.
    """
    previous = storage.previous_run(run_date)
    prev_stores = storage.read(previous, storage.SCRAPE, "stores") if previous else None
    prev_malls = storage.read(previous, storage.SCRAPE, "malls") if previous else None
    if prev_stores is None or prev_malls is None:
        return malls_df, stores_df, set()
    accepted = {
        c.strip() for c in os.environ.get("MALLSCAPE_ACCEPT_COLLAPSE", "").split(",") if c.strip()
    }
    before = prev_stores.groupby("chain").size()
    after = stores_df.groupby("chain").size()

    def collapsed_for(chain) -> bool:
        now = after.get(chain, 0)
        halved = before[chain] >= 50 and now < before[chain] * 0.5
        vanished = before[chain] >= 20 and now == 0
        return (halved or vanished) and chain not in accepted and "all" not in accepted

    carried = {chain for chain in before.index if collapsed_for(chain)}
    if not carried:
        return malls_df, stores_df, set()
    for chain in sorted(carried):
        print(
            f"[scrape] {chain}: {int(before[chain]):,} -> {int(after.get(chain, 0)):,} "
            f"listings since {previous}; the source likely broke, keeping the "
            f"{previous} rows (MALLSCAPE_ACCEPT_COLLAPSE={chain} accepts the shrink)"
        )
    malls_df = pd.concat(
        [malls_df[~malls_df["chain"].isin(carried)], prev_malls[prev_malls["chain"].isin(carried)]],
        ignore_index=True,
    )
    stores_df = pd.concat(
        [stores_df[~stores_df["chain"].isin(carried)], prev_stores[prev_stores["chain"].isin(carried)]],
        ignore_index=True,
    )
    return malls_df, stores_df, carried


def place(malls_df: pd.DataFrame) -> pd.DataFrame:
    """Attach committed coordinates, then use them to settle any open region.

    Reads the registry only, so this is offline and deterministic. Properties
    the registry cannot place are named on stdout rather than quietly dropped
    from the map; `mallscape geocode` is what resolves them.
    """
    malls_df, unplaced = geocode.attach(malls_df)
    # A coordinate answers the region question outright, so anything the text
    # rules could not classify gets a second chance here rather than staying null.
    for i, row in malls_df.iterrows():
        if not row.get("region") and pd.notna(row["lat"]):
            malls_df.at[i, "region"] = region_for(lat=row["lat"], lon=row["lon"])
    placed = int(malls_df["lat"].notna().sum())
    print(f"[scrape] coordinates: {placed}/{len(malls_df)} properties placed")
    if unplaced:
        print(
            f"[scrape] {len(unplaced)} without coordinates, run `mallscape geocode`: "
            f"{sorted(unplaced)[:8]}"
        )
    return malls_df


def geocode_run(run_date: str, offline: bool = False, verify: bool = False) -> pd.DataFrame:
    """Stage 1b. Resolve missing coordinates over the network and re-place the
    snapshot, without re-scraping any directory.

    `offline` skips the lookup and replays the committed registry alone, which
    is what repairs a snapshot whose coordinates were written to the wrong rows.
    `verify` adds a reverse lookup per placed property afterwards, which is the
    only check that reads the operator tier as well as the resolved one.
    """
    malls_df = storage.read(run_date, storage.SCRAPE, "malls")
    if malls_df is None:
        raise SystemExit(f"no stage 1 malls table for {run_date}; run `mallscape scrape` first")
    if offline:
        print("[geocode] offline: re-applying the committed registry, no lookups")
    else:
        _, log = geocode.refresh(malls_df, storage.cache_dir(run_date, "geocode"))
        print(log)
    malls_df = place(malls_df)
    storage.write(run_date, storage.SCRAPE, "malls", malls_df)
    if verify:
        fetcher = Fetcher(
            storage.cache_dir(run_date, "geocode"),
            rate=config.GEOCODE_RATE,
            headers={"User-Agent": config.GEOCODER_USER_AGENT},
        )
        try:
            # Bypass the cache: a stored answer would only tell us where the
            # pin was the last time we asked, and the pin is what changed.
            with fetcher.bypass_cache():
                lines, bad = geocode.verify_placements(fetcher, malls_df)
        finally:
            fetcher.close()
        print("\n".join(lines))
        if bad:
            raise SystemExit(f"{bad} pin(s) are not on land; fix them before publishing")
    return malls_df
