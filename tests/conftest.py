# tests/conftest.py
from __future__ import annotations

import datetime as real_datetime
from types import SimpleNamespace
from unittest.mock import MagicMock

import pandas as pd
import pytest
import requests

from fse_pipeline.config import settings


@pytest.fixture(autouse=True)
def block_network(monkeypatch):
    """Fail immediately if any test attempts a real HTTP request."""

    def _blocked(self, request, *args, **kwargs):
        raise RuntimeError(
            f"Unexpected real HTTP call blocked in tests: {request.method} {request.url}"
        )

    monkeypatch.setattr(requests.sessions.Session, "send", _blocked)


@pytest.fixture(autouse=True)
def isolate_settings(monkeypatch):
    """Reset the module-level settings singleton to safe, deterministic defaults."""
    monkeypatch.setattr(settings, "TEST_MODE", False)
    monkeypatch.setattr(settings, "AUTO_BUY_FUEL", False)
    monkeypatch.setattr(settings, "AUTO_BUY_SUPPLIES", False)
    monkeypatch.setattr(settings, "supplies_threshold", 5)
    monkeypatch.setattr(settings, "SUPPLIES_PRICE_PER_KG", 6.75)
    monkeypatch.setattr(settings, "DEFAULT_AVGAS_THRESHOLD", 1090)
    monkeypatch.setattr(settings, "DEFAULT_JET_THRESHOLD", 3720)
    monkeypatch.setattr(settings, "DEFAULT_AVGAS_ORDER_KG", 5000)
    monkeypatch.setattr(settings, "DEFAULT_JET_ORDER_KG", 10000)
    monkeypatch.setattr(
        settings,
        "TANK_THRESHOLDS",
        {"10ft": 1090, "20ft": 3720, "40ft": 6700},
    )
    monkeypatch.setattr(
        settings,
        "TANK_ORDER_KG",
        {"10ft": 5000, "20ft": 10000, "40ft": 15000},
    )
    monkeypatch.setattr(settings, "fbohook_url", "https://discord.invalid/fbo")
    monkeypatch.setattr(settings, "mxhook_url", "https://discord.invalid/mx")
    monkeypatch.setattr(settings, "fse_username", "test_user")
    monkeypatch.setattr(settings, "fsepassword", "test_pass")
    monkeypatch.setattr(settings, "fse_user_key", "SECRET_USER_KEY")
    monkeypatch.setattr(settings, "fsegroup1", "SECRET_GROUP1_KEY")
    monkeypatch.setattr(settings, "fsegroup2", "SECRET_GROUP2_KEY")
    monkeypatch.setattr(settings, "PERSONAL_ACC_ID", "1001")
    monkeypatch.setattr(settings, "FBO_ACC_ID", "2002")
    monkeypatch.setattr(settings, "FBO_ACC_NAME", "Test FBO Group")
    monkeypatch.setattr(settings, "AIRCRAFT_ACC_ID", "3003")
    monkeypatch.setattr(settings, "AIRCRAFT_ACC_NAME", "Test Aircraft Group")
    monkeypatch.setattr(settings, "MAINT_ACC_ID", "4004")
    monkeypatch.setattr(settings, "MAINT_ACC_NAME", "Test Maint Group")
    monkeypatch.setattr(settings, "supplies_monthly_reserve", 50000.00)
    monkeypatch.setattr(settings, "monthly_buffer", 10000.00)
    monkeypatch.setattr(settings, "aircraft", {})
    monkeypatch.setattr(settings, "fbo_overrides", {})
    return settings


@pytest.fixture
def make_response():
    """Factory producing minimal HTTP response mocks compatible with requests."""

    def _factory(
        text: str = "", status_code: int = 200, http_error: Exception | None = None
    ):
        resp = MagicMock()
        resp.text = text
        resp.status_code = status_code
        if http_error is not None:
            resp.raise_for_status.side_effect = http_error
        elif status_code >= 400:
            resp.raise_for_status.side_effect = requests.HTTPError(
                f"HTTP {status_code}"
            )
        else:
            resp.raise_for_status.return_value = None
        return resp

    return _factory


@pytest.fixture
def fake_utc_module():
    """Factory returning a drop-in replacement for the `datetime` module fixed at a UTC date."""

    def _factory(year: int, month: int, day: int, hour: int = 20, minute: int = 0):
        fixed_dt = real_datetime.datetime(
            year, month, day, hour, minute, tzinfo=real_datetime.timezone.utc
        )

        class _FrozenDateTime(real_datetime.datetime):
            @classmethod
            def now(cls, tz=None):
                if tz is None:
                    return fixed_dt.replace(tzinfo=None)
                return fixed_dt.astimezone(tz)

        return SimpleNamespace(
            datetime=_FrozenDateTime,
            timezone=real_datetime.timezone,
            timedelta=real_datetime.timedelta,
            date=real_datetime.date,
        )

    return _factory


@pytest.fixture
def sample_fbo_df() -> pd.DataFrame:
    """Synthetic FBO DataFrame matching the FSE 'FBOs By Key.csv' schema."""
    return pd.DataFrame(
        [
            {
                "FboId": 2648,
                "Status": "Active",
                "Airport": "Cloncurry",
                "Icao": "YCCY",
                "Fuel100LL": 21040,
                "FuelJetA": 0,
                "Supplies": 10,
                "SuppliesPerDay": 20,
                "SuppliedDays": 2,
                "Fuel100LLGal": 7829,
                "FuelJetAGal": 0,
                "Price100LLGal": 0.0,
                "PriceJetAGal": 0.0,
            },
            {
                "FboId": 16627,
                "Status": "Active",
                "Airport": "Mt Isa",
                "Icao": "YBMA",
                "Fuel100LL": 10,
                "FuelJetA": 11469,
                "Supplies": 5200,
                "SuppliesPerDay": 40,
                "SuppliedDays": 130,
                "Fuel100LLGal": 10,
                "FuelJetAGal": 4267,
                "Price100LLGal": 4.2,
                "PriceJetAGal": 4.0,
            },
            {
                "FboId": 28094,
                "Status": "Active",
                "Airport": "Normanton",
                "Icao": "YNTN",
                "Fuel100LL": 3134,
                "FuelJetA": 13196,
                "Supplies": 5200,
                "SuppliesPerDay": 40,
                "SuppliedDays": 130,
                "Fuel100LLGal": 1166,
                "FuelJetAGal": 4910,
                "Price100LLGal": 4.2,
                "PriceJetAGal": 4.0,
            },
            {
                "FboId": 32593,
                "Status": "Active",
                "Airport": "The Monument",
                "Icao": "YTMO",
                "Fuel100LL": 8070,
                "FuelJetA": 18000,
                "Supplies": 5220,
                "SuppliesPerDay": 40,
                "SuppliedDays": 130,
                "Fuel100LLGal": 3002,
                "FuelJetAGal": 6700,
                "Price100LLGal": 4.2,
                "PriceJetAGal": 4.0,
            },
            {
                "FboId": 34660,
                "Status": "Active",
                "Airport": "Mcarthur River Mine",
                "Icao": "YMHU",
                "Fuel100LL": 5121,
                "FuelJetA": 11960,
                "Supplies": 5200,
                "SuppliesPerDay": 40,
                "SuppliedDays": 130,
                "Fuel100LLGal": 1905,
                "FuelJetAGal": 4450,
                "Price100LLGal": 4.2,
                "PriceJetAGal": 4.0,
            },
        ]
    )


@pytest.fixture
def sample_flight_logs_df() -> pd.DataFrame:
    return pd.DataFrame(
        [
            {"Type": "maintenance", "Aircraft": "VH-NUO", "FlightTime": "0:00"},
            {"Type": "flight", "Aircraft": "VH-NUO", "FlightTime": "1:30"},
            {"Type": "flight", "Aircraft": "VH-NUO", "FlightTime": "0:45"},
            {"Type": "flight", "Aircraft": "VH-NUO", "FlightTime": "2:00"},
        ]
    )


@pytest.fixture
def sample_aircraft_df() -> pd.DataFrame:
    return pd.DataFrame(
        [
            {"Registration": "VH-FCZ", "MonthlyFee": 3762.00},
            {"Registration": "VH-ZCA", "MonthlyFee": 441.00},
            {"Registration": "VH-NUO", "MonthlyFee": 26256.00},
            {"Registration": "A62-001", "MonthlyFee": 28949.00},
        ]
    )


@pytest.fixture
def sample_stats_df() -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "Personal_balance": 126104.96,
                "Bank_balance": 0.00,
                "flights": 35,
                "Total_Miles": 19354,
                "Time_Flown": "83:56",
            }
        ]
    )
