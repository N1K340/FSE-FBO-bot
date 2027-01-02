# fse_pipeline/jobs_collector.py
import csv
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd

from fse_pipeline import fse_api
from fse_pipeline.config import settings
from fse_pipeline.logger import logger


def load_country_icaos(
    csv_path: str | Path | None = None,
    country: str | None = None,
) -> list[str]:
    """Reads airports.csv and returns sorted unique ICAO codes for the target country."""
    path = Path(csv_path or settings.AIRPORTS_CSV_PATH)
    target_country = (country or settings.JOBS_COUNTRY_FILTER).strip().lower()

    if not path.exists():
        raise FileNotFoundError(f"Airports CSV not found at {path}")

    icaos: set[str] = set()
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        if not reader.fieldnames:
            raise ValueError(f"{path} appears to be empty or missing headers.")

        headers = {h.strip().lower(): h for h in reader.fieldnames}
        icao_col = headers.get("icao")
        country_col = headers.get("country")

        if not icao_col or not country_col:
            raise ValueError(
                f"{path} must contain 'icao' and 'country' columns. "
                f"Found: {reader.fieldnames}"
            )

        for row in reader:
            row_country = (row.get(country_col) or "").strip().lower()
            if row_country != target_country:
                continue
            icao = (row.get(icao_col) or "").strip().upper()
            if icao:
                icaos.add(icao)

    return sorted(icaos)


def _atomic_write_csv(df: pd.DataFrame, path: Path) -> None:
    """Writes a DataFrame to CSV atomically via a temporary file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(path.suffix + ".tmp")
    df.to_csv(tmp_path, index=False, encoding="utf-8")
    os.replace(tmp_path, path)


def collect_daily_jobs(
    test: bool = False,
    airports_csv: str | Path | None = None,
    history_path: str | Path | None = None,
    country: str | None = None,
    retention_days: int | None = None,
    now_utc: datetime | None = None,
) -> dict:
    """
    Pulls current jobsfrom datafeed for all airports in the configured country,
    appends only unseen job Ids with FirstSeenUtc, and prunes rows older than
    retention_days (default 30).
    """
    now = now_utc or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)

    target_country = country or settings.JOBS_COUNTRY_FILTER
    days_to_keep = (
        settings.JOBS_RETENTION_DAYS if retention_days is None else retention_days
    )
    out_path = Path(history_path or settings.JOBS_HISTORY_PATH)
    cutoff = now - timedelta(days=days_to_keep)
    first_seen_str = now.strftime("%Y-%m-%dT%H:%M:%SZ")

    icaos = load_country_icaos(csv_path=airports_csv, country=target_country)
    if not icaos:
        logger.warning(
            f"No ICAOs found for country={target_country!r} in "
            f"{airports_csv or settings.AIRPORTS_CSV_PATH}."
        )
        return {
            "fetched": 0,
            "added": 0,
            "pruned": 0,
            "total_active": 0,
            "output_path": str(out_path),
        }

    logger.info(
        f"Fetching FSE jobsfrom feed for {len(icaos)} {target_country} airports "
        f"(test={test})..."
    )
    fresh_df = fse_api.fetch_jobs_from_icaos(icaos, test=test)
    fetched_count = len(fresh_df)

    if not fresh_df.empty:
        if "Id" not in fresh_df.columns:
            raise ValueError(
                f"Jobs feed missing 'Id' column. Found: {list(fresh_df.columns)}"
            )
        fresh_df = fresh_df.copy()
        fresh_df["Id"] = fresh_df["Id"].astype(str).str.strip()
        fresh_df = fresh_df.drop_duplicates(subset=["Id"], keep="first")
        fresh_df["FirstSeenUtc"] = first_seen_str

    # Load existing rolling history if present
    if out_path.exists() and out_path.stat().st_size > 0:
        existing_df = pd.read_csv(out_path, dtype={"Id": str}, low_memory=False)
        existing_df["Id"] = existing_df["Id"].astype(str).str.strip()
        if "FirstSeenUtc" not in existing_df.columns:
            existing_df["FirstSeenUtc"] = first_seen_str
    else:
        existing_df = pd.DataFrame()

    # Append only unseen job IDs (preserving original FirstSeenUtc)
    if existing_df.empty:
        added_df = fresh_df.copy()
        combined_df = fresh_df.copy()
    elif fresh_df.empty:
        added_df = pd.DataFrame()
        combined_df = existing_df.copy()
    else:
        seen_ids = set(existing_df["Id"].dropna())
        added_df = fresh_df[~fresh_df["Id"].isin(seen_ids)].copy()
        combined_df = pd.concat([existing_df, added_df], ignore_index=True)

    added_count = len(added_df)

    # Prune rows older than retention_days based on FirstSeenUtc
    pruned_count = 0
    if not combined_df.empty:
        parsed_ts = pd.to_datetime(
            combined_df["FirstSeenUtc"], utc=True, errors="coerce"
        )
        keep_mask = parsed_ts >= cutoff
        pruned_count = int((~keep_mask).sum())
        combined_df = combined_df.loc[keep_mask].copy()

    _atomic_write_csv(combined_df, out_path)

    total_active = len(combined_df)
    logger.info(
        f"Jobs collector ({target_country}): fetched={fetched_count}, "
        f"+{added_count} new IDs, -{pruned_count} pruned (>{days_to_keep}d), "
        f"{total_active} active in {out_path}"
    )

    return {
        "fetched": fetched_count,
        "added": added_count,
        "pruned": pruned_count,
        "total_active": total_active,
        "output_path": str(out_path),
    }
