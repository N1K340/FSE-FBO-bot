# fse_pipeline/analytics.py
import datetime
import calendar
import math
import pandas as pd
from fse_pipeline.config import settings
from fse_pipeline.logger import logger


# FBO Analytics
def resolve_order_kg(airport_code: str, fuel_type: str, global_default: int) -> int:
    """Resolves bulk fuel order size (kg) from a tank size override, falling back to the global default."""
    airport_config = settings.fbo_overrides.get(airport_code, {})
    val = airport_config.get(fuel_type)

    if isinstance(val, str) and val in settings.TANK_ORDER_KG:
        return settings.TANK_ORDER_KG[val]

    return global_default


def get_supply_warnings(df: pd.DataFrame) -> pd.DataFrame:
    """Returns FBOs with supply days below threshold."""
    return df[df["SuppliedDays"] < settings.supplies_threshold]


def calculate_monthly_supplies_orders(
    df: pd.DataFrame,
    buffer_days: int | None = None,
    price_per_kg: float | None = None,
    reserve_amount: float | None = None,
) -> dict:
    """Calculates days in current UTC month, per-FBO supply deficits, and total required funds."""
    buffer = settings.supplies_threshold if buffer_days is None else buffer_days
    unit_price = (
        settings.SUPPLIES_PRICE_PER_KG if price_per_kg is None else price_per_kg
    )
    reserve = (
        settings.supplies_monthly_reserve if reserve_amount is None else reserve_amount
    )

    today = datetime.datetime.now(datetime.timezone.utc).date()
    days_in_month = calendar.monthrange(today.year, today.month)[1]
    target_days = days_in_month + buffer

    orders = []
    total_order_cost = 0.0

    for _, row in df.iterrows():
        icao = str(row.get("Icao", "")).strip()
        supplies_per_day = float(row.get("SuppliesPerDay", 0) or 0)
        current_supplies = float(row.get("Supplies", 0) or 0)

        if supplies_per_day <= 0:
            continue

        required_kg = math.ceil(supplies_per_day * target_days)
        deficit_kg = max(0, int(math.ceil(required_kg - current_supplies)))

        if deficit_kg > 0:
            cost = round(deficit_kg * unit_price, 2)
            total_order_cost += cost
            orders.append(
                {
                    "icao": icao,
                    "airport": row.get("Airport", icao),
                    "supplies_per_day": supplies_per_day,
                    "current_kg": int(current_supplies),
                    "required_kg": required_kg,
                    "order_kg": deficit_kg,
                    "estimated_cost": cost,
                }
            )

    total_order_cost = round(total_order_cost, 2)
    return {
        "month_label": today.strftime("%m/%Y"),
        "days_in_month": days_in_month,
        "buffer_days": buffer,
        "target_days": target_days,
        "orders": orders,
        "total_order_cost": total_order_cost,
        "reserve_amount": reserve,
        "total_required_funds": round(total_order_cost + reserve, 2),
    }


def _resolve_threshold(airport_code: str, fuel_type: str, global_default: int) -> int:
    """Helper to resolve whether an override is a tank size name or a raw number."""
    airport_config = settings.fbo_overrides.get(airport_code, {})
    val = airport_config.get(fuel_type)

    if val is None:
        return global_default

    # If they passed a tank size string like '40ft', look it up in our dictionary
    if isinstance(val, str) and val in settings.TANK_THRESHOLDS:
        return settings.TANK_THRESHOLDS[val]

    # Otherwise, assume it's a raw integer/number override
    try:
        return int(val)
    except (ValueError, TypeError):
        logger.warning(
            f"⚠️ Invalid {fuel_type} threshold override {val!r} for {airport_code}; "
            f"using default {global_default}."
        )
        return global_default


def get_jeta_warnings(df: pd.DataFrame) -> pd.DataFrame:
    """Evaluates Jet-A using container tank limits (US gal) or global defaults."""

    def get_threshold(row):
        return _resolve_threshold(row["Icao"], "jet", settings.DEFAULT_JET_THRESHOLD)

    df = df.copy()
    df["CustomJetThreshold"] = df.apply(get_threshold, axis=1)

    return df[(df["FuelJetAGal"] < df["CustomJetThreshold"]) & (df["PriceJetAGal"] > 0)]


def get_avgas_warnings(df: pd.DataFrame) -> pd.DataFrame:
    """Evaluates Avgas using container tank limits (US gal) or global defaults."""

    def get_threshold(row):
        return _resolve_threshold(
            row["Icao"], "avgas", settings.DEFAULT_AVGAS_THRESHOLD
        )

    df = df.copy()
    df["CustomAvgasThreshold"] = df.apply(get_threshold, axis=1)

    return df[
        (df["Fuel100LLGal"] < df["CustomAvgasThreshold"]) & (df["Price100LLGal"] > 0)
    ]


# Aircraft Analytics
# fse_pipeline/analytics.py
def calc_target_date() -> tuple[str, str]:
    """Returns the current UTC month ('01'-'12') and year ('YYYY') for month-end settlement."""
    today = datetime.datetime.now(datetime.timezone.utc).date()
    return today.strftime("%m"), today.strftime("%Y")


def _convert_dec(time_str: str):
    """Converts a 'HH:MM' string to decimal hours."""
    if pd.isna(time_str) or not str(time_str).strip():
        return 0.0
    try:
        hours, minutes = map(int, str(time_str).split(":"))
        return hours + (minutes / 60)
    except ValueError:
        logger.warning(
            f"⚠️ Could not parse FlightTime value {time_str!r}; treating as 0.0 hrs."
        )
        return 0.0


def calculate_aircraft_lease_cost(
    df: pd.DataFrame, cost_per_hour: float
) -> tuple[float, float]:
    """Calculates total flight hours and total cost for a specific aircraft log dataframe.

    Returns:
        tuple: (total_hours, total_cost)
    """
    if df.empty or "FlightTime" not in df.columns:
        return 0.0, 0.0

    df = df.copy()
    df["DecTime"] = df["FlightTime"].apply(_convert_dec)

    total_hrs = round(df["DecTime"].sum(), 1)
    total_cost = round(total_hrs * cost_per_hour, 2)

    return total_hrs, total_cost


def calculate_monthly_aircraft_fees(df: pd.DataFrame) -> float:
    """Calculates sum of monthly aircraft costs from aircraft by key datafeed."""
    if df.empty:
        return 0.0
    fee_cols = [col for col in df.columns if "monthly" in col.lower()]
    if fee_cols:
        return float(df[fee_cols[0]].sum())
    logger.warning(
        f"⚠️ No 'monthly' fee column found in aircraft datafeed "
        f"(columns: {list(df.columns)}); defaulting to $0.00."
    )
    return 0.0


def get_account_balance(df: pd.DataFrame) -> float:
    """Extracts available cash balance (Personal_balance) from statistics datafeed."""
    if df.empty:
        logger.warning(
            "⚠️ Statistics datafeed is empty; defaulting account balance to $0.00."
        )
        return 0.0
    if "Personal_balance" not in df.columns:
        logger.warning(
            f"⚠️ 'Personal_balance' column missing from statistics datafeed "
            f"(columns: {list(df.columns)}); defaulting to $0.00."
        )
        return 0.0
    return float(df["Personal_balance"].iloc[0])
