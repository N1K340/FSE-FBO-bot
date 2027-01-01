# tests/test_analytics.py
import pandas as pd
import pytest

from fse_pipeline import analytics


class TestResolveOrderKg:
    @pytest.mark.parametrize(
        ("tank", "expected"),
        [("10ft", 5000), ("20ft", 10000), ("40ft", 15000)],
    )
    def test_named_tank_sizes_resolve_to_expected_kg(
        self, isolate_settings, tank, expected
    ):
        isolate_settings.fbo_overrides = {"YBMA": {"jet": tank}}
        assert analytics.resolve_order_kg("YBMA", "jet", 10000) == expected

    def test_missing_airport_or_fuel_type_falls_back_to_default(self, isolate_settings):
        isolate_settings.fbo_overrides = {"YBMA": {"jet": "40ft"}}
        assert analytics.resolve_order_kg("YNTN", "jet", 10000) == 10000
        assert analytics.resolve_order_kg("YBMA", "avgas", 5000) == 5000

    @pytest.mark.parametrize("override_val", [4000, "4000", "99ft", None])
    def test_non_tank_name_override_falls_back_to_default(
        self, isolate_settings, override_val
    ):
        isolate_settings.fbo_overrides = {"YBMA": {"jet": override_val}}
        assert analytics.resolve_order_kg("YBMA", "jet", 10000) == 10000


class TestResolveThreshold:
    def test_named_tank_threshold(self, isolate_settings):
        isolate_settings.fbo_overrides = {"YBMA": {"jet": "40ft", "avgas": "20ft"}}
        assert analytics._resolve_threshold("YBMA", "jet", 3720) == 6700
        assert analytics._resolve_threshold("YBMA", "avgas", 1090) == 3720

    @pytest.mark.parametrize("raw_val,expected", [(4200, 4200), ("3500", 3500)])
    def test_numeric_and_numeric_string_override(
        self, isolate_settings, raw_val, expected
    ):
        isolate_settings.fbo_overrides = {"YNTN": {"jet": raw_val}}
        assert analytics._resolve_threshold("YNTN", "jet", 3720) == expected

    @pytest.mark.parametrize("bad_val", ["unknown", "not-a-number", None])
    def test_invalid_or_none_override_falls_back_to_default(
        self, isolate_settings, bad_val
    ):
        isolate_settings.fbo_overrides = {"YNTN": {"jet": bad_val}}
        assert analytics._resolve_threshold("YNTN", "jet", 3720) == 3720


class TestFuelAndSupplyWarnings:
    def test_get_supply_warnings_strictly_below_threshold(self, sample_fbo_df):
        boundary_row = sample_fbo_df.iloc[[0]].copy()
        boundary_row["Icao"] = "YBND"
        boundary_row["SuppliedDays"] = 5  # Equal to threshold -> NOT warned
        df = pd.concat([sample_fbo_df, boundary_row], ignore_index=True)

        warnings = analytics.get_supply_warnings(df)
        assert list(warnings["Icao"]) == ["YCCY"]

    def test_get_jeta_warnings_applies_overrides_and_price_filter(
        self, isolate_settings, sample_fbo_df
    ):
        # YMHU has 4450 gal: healthy under default 3720, LOW under 40ft (6700)
        # YTMO has 6700 gal: exact boundary under 40ft (6700) -> NOT warned
        low_row = sample_fbo_df.loc[sample_fbo_df["Icao"] == "YMHU"].copy()
        low_row["Icao"] = "YLOW"
        low_row["FuelJetAGal"] = 3500
        df = pd.concat([sample_fbo_df, low_row], ignore_index=True)

        isolate_settings.fbo_overrides = {
            "YMHU": {"jet": "40ft"},
            "YTMO": {"jet": "40ft"},
        }
        original_cols = list(df.columns)

        warnings = analytics.get_jeta_warnings(df)
        assert "YCCY" not in list(warnings["Icao"])  # PriceJetAGal == 0
        assert "YTMO" not in list(warnings["Icao"])  # 6700 >= 6700
        assert set(warnings["Icao"]) == {"YMHU", "YLOW"}
        assert (
            warnings.loc[warnings["Icao"] == "YMHU", "CustomJetThreshold"].iloc[0]
            == 6700
        )
        assert (
            warnings.loc[warnings["Icao"] == "YLOW", "CustomJetThreshold"].iloc[0]
            == 3720
        )
        # Caller DataFrame must not be mutated
        assert list(df.columns) == original_cols

    def test_get_avgas_warnings_applies_overrides_and_price_filter(
        self, isolate_settings, sample_fbo_df
    ):
        # YMHU has 1905 gal: healthy under default 1090, LOW under 20ft (3720)
        isolate_settings.fbo_overrides = {"YMHU": {"avgas": "20ft"}}

        warnings = analytics.get_avgas_warnings(sample_fbo_df)
        assert "YCCY" not in list(warnings["Icao"])  # Price100LLGal == 0
        assert "YNTN" not in list(warnings["Icao"])  # 1166 >= 1090
        assert "YTMO" not in list(warnings["Icao"])  # 3002 >= 1090
        assert set(warnings["Icao"]) == {"YBMA", "YMHU"}
        assert (
            warnings.loc[warnings["Icao"] == "YMHU", "CustomAvgasThreshold"].iloc[0]
            == 3720
        )


class TestMonthlySuppliesOrders:
    @pytest.mark.parametrize(
        ("year", "month", "expected_days", "expected_label"),
        [
            (2027, 1, 31, "01/2027"),
            (2027, 2, 28, "02/2027"),
            (2024, 2, 29, "02/2024"),
            (2027, 4, 30, "04/2027"),
        ],
    )
    def test_month_length_and_deficit_math(
        self, monkeypatch, fake_utc_module, year, month, expected_days, expected_label
    ):
        monkeypatch.setattr(analytics, "datetime", fake_utc_module(year, month, 1))
        df = pd.DataFrame(
            [
                {
                    "Icao": " YCCY ",
                    "Airport": "Cloncurry",
                    "SuppliesPerDay": 20,
                    "Supplies": 100,
                },
                {
                    "Icao": "YFULL",
                    "Airport": "Full Strip",
                    "SuppliesPerDay": 10,
                    "Supplies": 10000,
                },
                {
                    "Icao": "YZERO",
                    "Airport": "Zero Usage",
                    "SuppliesPerDay": 0,
                    "Supplies": 0,
                },
                {
                    "Icao": "YNEG",
                    "Airport": "Negative Usage",
                    "SuppliesPerDay": -5,
                    "Supplies": 0,
                },
            ]
        )

        plan = analytics.calculate_monthly_supplies_orders(
            df, buffer_days=5, price_per_kg=6.75, reserve_amount=50000.00
        )

        target_days = expected_days + 5
        expected_req = 20 * target_days
        expected_deficit = expected_req - 100
        expected_cost = round(expected_deficit * 6.75, 2)

        assert plan["month_label"] == expected_label
        assert plan["days_in_month"] == expected_days
        assert plan["buffer_days"] == 5
        assert plan["target_days"] == target_days
        assert len(plan["orders"]) == 1
        order = plan["orders"][0]
        assert order["icao"] == "YCCY"
        assert order["required_kg"] == expected_req
        assert order["order_kg"] == expected_deficit
        assert order["estimated_cost"] == expected_cost
        assert plan["total_order_cost"] == expected_cost
        assert plan["reserve_amount"] == 50000.00
        assert plan["total_required_funds"] == round(expected_cost + 50000.00, 2)


class TestAircraftAndAccountAnalytics:
    def test_calc_target_date_uses_utc(self, monkeypatch, fake_utc_module):
        monkeypatch.setattr(analytics, "datetime", fake_utc_module(2027, 3, 31))
        assert analytics.calc_target_date() == ("03", "2027")

    @pytest.mark.parametrize(
        ("time_str", "expected"),
        [("1:30", 1.5), ("0:45", 0.75), ("10:00", 10.0), ("bad", 0.0), ("", 0.0)],
    )
    def test_convert_dec(self, time_str, expected):
        assert analytics._convert_dec(time_str) == pytest.approx(expected)

    def test_calculate_aircraft_lease_cost_and_immutability(
        self, sample_flight_logs_df
    ):
        flights_only = sample_flight_logs_df[sample_flight_logs_df["Type"] == "flight"]
        original_cols = list(flights_only.columns)

        hrs, cost = analytics.calculate_aircraft_lease_cost(flights_only, 1000.0)
        # 1.5 + 0.75 + 2.0 = 4.25 -> round(4.25, 1) == 4.2 (Python banker's rounding)
        assert hrs == round(1.5 + 0.75 + 2.0, 1)
        assert cost == round(hrs * 1000.0, 2)
        assert list(flights_only.columns) == original_cols

    def test_calculate_aircraft_lease_cost_empty_or_missing_column(self):
        assert analytics.calculate_aircraft_lease_cost(pd.DataFrame(), 500.0) == (
            0.0,
            0.0,
        )
        assert analytics.calculate_aircraft_lease_cost(
            pd.DataFrame([{"Other": 1}]), 500.0
        ) == (0.0, 0.0)

    def test_calculate_monthly_aircraft_fees(self, sample_aircraft_df):
        assert analytics.calculate_monthly_aircraft_fees(
            sample_aircraft_df
        ) == pytest.approx(59408.00)
        assert analytics.calculate_monthly_aircraft_fees(pd.DataFrame()) == 0.0
        assert (
            analytics.calculate_monthly_aircraft_fees(pd.DataFrame([{"Reg": "X"}]))
            == 0.0
        )

    def test_get_account_balance(self, sample_stats_df):
        assert analytics.get_account_balance(sample_stats_df) == pytest.approx(
            126104.96
        )
        assert analytics.get_account_balance(pd.DataFrame()) == 0.0
        assert analytics.get_account_balance(pd.DataFrame([{"Other": 99}])) == 0.0
