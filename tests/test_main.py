# tests/test_main.py
from unittest.mock import MagicMock

import pandas as pd
import pytest

import main
from fse_pipeline import analytics


class TestDailyFboCheck:
    def test_datafeed_error_aborts_without_sending_embed(self, monkeypatch):
        send_mock = MagicMock()
        monkeypatch.setattr(
            main.fse_api,
            "create_data_frame",
            MagicMock(side_effect=RuntimeError("API down")),
        )
        monkeypatch.setattr(main.notifications, "send_fbo_embed", send_mock)

        main.daily_fbo_check(test=False)
        send_mock.assert_not_called()

    def test_auto_buy_disabled_sends_report_without_login(
        self, monkeypatch, isolate_settings, sample_fbo_df
    ):
        isolate_settings.AUTO_BUY_FUEL = False
        login_mock = MagicMock()
        embed_mock = MagicMock(return_value="embed")
        send_mock = MagicMock()

        monkeypatch.setattr(main.fse_api, "create_data_frame", lambda: sample_fbo_df)
        monkeypatch.setattr(main.fse_api, "login_fse_session", login_mock)
        monkeypatch.setattr(main.reporters, "build_combined_fbo_embed", embed_mock)
        monkeypatch.setattr(main.notifications, "send_fbo_embed", send_mock)

        main.daily_fbo_check(test=False)
        login_mock.assert_not_called()
        assert embed_mock.call_args.kwargs["fuel_actions"] is None
        send_mock.assert_called_once_with("embed")

    def test_per_tank_order_sizing_and_running_balance_deduction(
        self, monkeypatch, isolate_settings, sample_fbo_df, sample_stats_df
    ):
        """YBMA (40ft jet / 20ft avgas) orders 15k/10k in one call; YNTN falls back to defaults 10k/5k."""
        isolate_settings.AUTO_BUY_FUEL = True
        isolate_settings.fbo_overrides = {"YBMA": {"jet": "40ft", "avgas": "20ft"}}

        df = sample_fbo_df[sample_fbo_df["Icao"].isin(["YBMA", "YNTN", "YTMO"])].copy()
        # Lower YNTN below updated defaults (20ft jet: 3720, 10ft avgas: 1090)
        df.loc[df["Icao"] == "YNTN", ["FuelJetAGal", "Fuel100LLGal"]] = [3500, 1000]

        stats_mock = MagicMock(return_value=sample_stats_df)  # 126104.96
        order_calls = []

        def _fake_order(
            session, fbo_id, icao, amount_100ll, amount_jeta, available_cash, dry_run
        ):
            order_calls.append(
                {
                    "fbo_id": fbo_id,
                    "icao": icao,
                    "100ll": amount_100ll,
                    "jeta": amount_jeta,
                    "available_cash": available_cash,
                    "dry_run": dry_run,
                }
            )
            return {
                "icao": icao,
                "status": "ordered",
                "message": "ok",
                "cost": 20000 if icao == "YBMA" else 10000,
            }

        logout_mock = MagicMock()
        monkeypatch.setattr(main.fse_api, "create_test_data_frame", lambda: df)
        monkeypatch.setattr(main.fse_api, "fetch_statistics_by_key", stats_mock)
        monkeypatch.setattr(main.fse_api, "login_fse_session", lambda s: True)
        monkeypatch.setattr(main.fse_api, "logout_fse_session", logout_mock)
        monkeypatch.setattr(main.fse_api, "order_fse_bulk_fuel", _fake_order)
        monkeypatch.setattr(main.notifications, "send_fbo_embed", MagicMock())

        main.daily_fbo_check(test=True)

        # Balance check always reads live FSEGROUP1 (test=False)
        stats_mock.assert_called_once_with(
            test=False, target_acc=isolate_settings.fsegroup1
        )
        logout_mock.assert_called_once()

        assert len(order_calls) == 2
        by_icao = {c["icao"]: c for c in order_calls}
        assert by_icao["YBMA"]["jeta"] == 15000
        assert by_icao["YBMA"]["100ll"] == 10000
        assert by_icao["YBMA"]["dry_run"] is True
        assert by_icao["YNTN"]["jeta"] == 10000
        assert by_icao["YNTN"]["100ll"] == 5000

        # Running balance deducted after the first order
        assert order_calls[0]["available_cash"] == pytest.approx(126104.96)
        assert order_calls[1]["available_cash"] == pytest.approx(106104.96)

    def test_balance_feed_error_skips_orders_and_reports_failure(
        self, monkeypatch, isolate_settings, sample_fbo_df
    ):
        isolate_settings.AUTO_BUY_FUEL = True
        login_mock = MagicMock()
        embed_mock = MagicMock(return_value="embed")

        monkeypatch.setattr(main.fse_api, "create_data_frame", lambda: sample_fbo_df)
        monkeypatch.setattr(
            main.fse_api,
            "fetch_statistics_by_key",
            MagicMock(side_effect=RuntimeError("Stats error")),
        )
        monkeypatch.setattr(main.fse_api, "login_fse_session", login_mock)
        monkeypatch.setattr(main.reporters, "build_combined_fbo_embed", embed_mock)
        monkeypatch.setattr(main.notifications, "send_fbo_embed", MagicMock())

        main.daily_fbo_check(test=False)
        login_mock.assert_not_called()
        actions = embed_mock.call_args.kwargs["fuel_actions"]
        assert len(actions) == 1
        assert actions[0]["icao"] == "ALL"
        assert actions[0]["status"] == "failed"

    def test_login_failure_records_all_failed_and_skips_logout(
        self, monkeypatch, isolate_settings, sample_fbo_df, sample_stats_df
    ):
        isolate_settings.AUTO_BUY_FUEL = True
        logout_mock = MagicMock()
        embed_mock = MagicMock(return_value="embed")

        monkeypatch.setattr(main.fse_api, "create_data_frame", lambda: sample_fbo_df)
        monkeypatch.setattr(
            main.fse_api, "fetch_statistics_by_key", lambda **kw: sample_stats_df
        )
        monkeypatch.setattr(main.fse_api, "login_fse_session", lambda s: False)
        monkeypatch.setattr(main.fse_api, "logout_fse_session", logout_mock)
        monkeypatch.setattr(main.reporters, "build_combined_fbo_embed", embed_mock)
        monkeypatch.setattr(main.notifications, "send_fbo_embed", MagicMock())

        main.daily_fbo_check(test=False)
        logout_mock.assert_not_called()
        actions = embed_mock.call_args.kwargs["fuel_actions"]
        assert actions[0]["icao"] == "ALL"
        assert actions[0]["status"] == "failed"

    def test_logout_called_even_if_order_raises(
        self, monkeypatch, isolate_settings, sample_fbo_df, sample_stats_df
    ):
        isolate_settings.AUTO_BUY_FUEL = True
        logout_mock = MagicMock()

        monkeypatch.setattr(main.fse_api, "create_data_frame", lambda: sample_fbo_df)
        monkeypatch.setattr(
            main.fse_api, "fetch_statistics_by_key", lambda **kw: sample_stats_df
        )
        monkeypatch.setattr(main.fse_api, "login_fse_session", lambda s: True)
        monkeypatch.setattr(main.fse_api, "logout_fse_session", logout_mock)
        monkeypatch.setattr(
            main.fse_api,
            "order_fse_bulk_fuel",
            MagicMock(side_effect=RuntimeError("boom")),
        )

        with pytest.raises(RuntimeError, match="boom"):
            main.daily_fbo_check(test=False)
        logout_mock.assert_called_once()


class TestRunMxMonthly:
    def test_skips_when_not_last_day_of_month_in_live_mode(
        self, monkeypatch, fake_utc_module
    ):
        monkeypatch.setattr(main, "datetime", fake_utc_module(2027, 1, 15))
        fetch_mock = MagicMock()
        monkeypatch.setattr(main.fse_api, "fetch_aircraft_by_key", fetch_mock)

        main.run_mx_monthly(test=False)
        fetch_mock.assert_not_called()

    @pytest.mark.parametrize(
        "date_tuple", [(2027, 2, 28), (2024, 2, 29), (2027, 12, 31)]
    )
    def test_runs_on_last_day_of_month_without_transfers_when_funded_and_zero_lease(
        self, monkeypatch, fake_utc_module, isolate_settings, date_tuple
    ):
        frozen = fake_utc_module(*date_tuple)
        monkeypatch.setattr(main, "datetime", frozen)
        monkeypatch.setattr(analytics, "datetime", frozen)
        isolate_settings.aircraft = {}
        isolate_settings.monthly_buffer = 10000.0

        monkeypatch.setattr(
            main.fse_api,
            "fetch_aircraft_by_key",
            lambda test: pd.DataFrame([{"MonthlyFee": 5000.0}]),
        )
        monkeypatch.setattr(
            main.fse_api,
            "fetch_statistics_by_key",
            lambda test, target_acc: pd.DataFrame([{"Personal_balance": 20000.0}]),
        )
        login_mock = MagicMock()
        send_mock = MagicMock()
        monkeypatch.setattr(main.fse_api, "login_fse_session", login_mock)
        monkeypatch.setattr(main.notifications, "send_mx_embed", send_mock)

        main.run_mx_monthly(test=False)
        login_mock.assert_not_called()
        send_mock.assert_called_once()

    def test_datafeed_error_sends_alert_and_aborts(self, monkeypatch, isolate_settings):
        isolate_settings.aircraft = {"VH-NUO": 1000}
        alert_mock = MagicMock()
        monkeypatch.setattr(
            main.fse_api,
            "fetch_aircraft_flight_logs",
            MagicMock(side_effect=RuntimeError("feed broken")),
        )
        monkeypatch.setattr(main.notifications, "send_alert_embed", alert_mock)

        main.run_mx_monthly(test=True)
        alert_mock.assert_called_once()

    def test_shortfall_and_lease_execute_both_transfers_in_single_session(
        self, monkeypatch, fake_utc_module, isolate_settings
    ):
        frozen = fake_utc_module(2027, 1, 31)
        monkeypatch.setattr(main, "datetime", frozen)
        monkeypatch.setattr(analytics, "datetime", frozen)
        isolate_settings.aircraft = {"VH-NUO": 1000}
        isolate_settings.monthly_buffer = 10000.0

        monkeypatch.setattr(
            main.fse_api,
            "fetch_aircraft_flight_logs",
            lambda reg, m, y, test: pd.DataFrame(
                [{"Type": "flight", "FlightTime": "2:00"}]
            ),
        )
        monkeypatch.setattr(
            main.fse_api,
            "fetch_aircraft_by_key",
            lambda test: pd.DataFrame([{"MonthlyFee": 5000.0}]),
        )
        # Obligations = 2000 (lease) + 5000 (fees) + 10000 (buffer) = 17000; balance = 12000 -> shortfall 5000
        monkeypatch.setattr(
            main.fse_api,
            "fetch_statistics_by_key",
            lambda test, target_acc: pd.DataFrame([{"Personal_balance": 12000.0}]),
        )
        login_mock = MagicMock(return_value=True)
        logout_mock = MagicMock()
        transfer_mock = MagicMock(return_value=True)
        embed_builder = MagicMock(return_value=MagicMock(title="MX", fields=[]))

        monkeypatch.setattr(main.fse_api, "login_fse_session", login_mock)
        monkeypatch.setattr(main.fse_api, "logout_fse_session", logout_mock)
        monkeypatch.setattr(main.fse_api, "send_fse_bank_transfer", transfer_mock)
        monkeypatch.setattr(main.reporters, "build_monthly_mx_embed", embed_builder)
        monkeypatch.setattr(main.notifications, "send_mx_embed", MagicMock())

        main.run_mx_monthly(test=False)

        login_mock.assert_called_once()
        logout_mock.assert_called_once()
        assert transfer_mock.call_count == 2
        first, second = transfer_mock.call_args_list
        assert first.kwargs["source_id"] == "1001"
        assert first.kwargs["target_id"] == "3003"
        assert first.kwargs["amount"] == pytest.approx(5000.0)
        assert second.kwargs["source_id"] == "3003"
        assert second.kwargs["target_id"] == "4004"
        assert second.kwargs["amount"] == pytest.approx(2000.0)
        assert embed_builder.call_args.args[5] == pytest.approx(15000.0)
        assert embed_builder.call_args.args[6] == "Success"

    def test_first_transfer_failure_aborts_second_transfer_and_logs_out(
        self, monkeypatch, fake_utc_module, isolate_settings
    ):
        frozen = fake_utc_module(2027, 1, 31)
        monkeypatch.setattr(main, "datetime", frozen)
        monkeypatch.setattr(analytics, "datetime", frozen)
        isolate_settings.aircraft = {"VH-NUO": 1000}
        isolate_settings.monthly_buffer = 10000.0
        monkeypatch.setattr(
            main.fse_api,
            "fetch_aircraft_flight_logs",
            lambda reg, m, y, test: pd.DataFrame(
                [{"Type": "flight", "FlightTime": "2:00"}]
            ),
        )
        monkeypatch.setattr(
            main.fse_api,
            "fetch_aircraft_by_key",
            lambda test: pd.DataFrame([{"MonthlyFee": 5000.0}]),
        )
        monkeypatch.setattr(
            main.fse_api,
            "fetch_statistics_by_key",
            lambda test, target_acc: pd.DataFrame([{"Personal_balance": 1000.0}]),
        )
        transfer_mock = MagicMock(return_value=False)
        logout_mock = MagicMock()
        embed_builder = MagicMock(return_value=MagicMock(title="MX", fields=[]))

        monkeypatch.setattr(main.fse_api, "login_fse_session", lambda s: True)
        monkeypatch.setattr(main.fse_api, "logout_fse_session", logout_mock)
        monkeypatch.setattr(main.fse_api, "send_fse_bank_transfer", transfer_mock)
        monkeypatch.setattr(main.reporters, "build_monthly_mx_embed", embed_builder)
        monkeypatch.setattr(main.notifications, "send_mx_embed", MagicMock())

        main.run_mx_monthly(test=False)
        assert transfer_mock.call_count == 1
        logout_mock.assert_called_once()
        assert embed_builder.call_args.args[6] == "Failed"


class TestRunFboSuppliesMonthly:
    def test_skips_when_not_first_of_month(self, monkeypatch, fake_utc_module):
        monkeypatch.setattr(main, "datetime", fake_utc_module(2027, 1, 2))
        fetch_mock = MagicMock()
        monkeypatch.setattr(main.fse_api, "create_data_frame", fetch_mock)

        main.run_fbo_supplies_monthly(test=False)
        fetch_mock.assert_not_called()

    def test_no_orders_needed_skips_balance_and_login(
        self, monkeypatch, fake_utc_module
    ):
        frozen = fake_utc_module(2027, 1, 1)
        monkeypatch.setattr(main, "datetime", frozen)
        monkeypatch.setattr(analytics, "datetime", frozen)
        full_df = pd.DataFrame(
            [
                {
                    "Icao": "YCCY",
                    "Airport": "Cloncurry",
                    "SuppliesPerDay": 10,
                    "Supplies": 10000,
                }
            ]
        )
        stats_mock = MagicMock()
        login_mock = MagicMock()
        embed_builder = MagicMock(return_value=MagicMock(title="Sup", fields=[]))

        monkeypatch.setattr(main.fse_api, "create_data_frame", lambda: full_df)
        monkeypatch.setattr(main.fse_api, "fetch_statistics_by_key", stats_mock)
        monkeypatch.setattr(main.fse_api, "login_fse_session", login_mock)
        monkeypatch.setattr(
            main.reporters, "build_monthly_supplies_embed", embed_builder
        )
        monkeypatch.setattr(main.notifications, "send_fbo_embed", MagicMock())

        main.run_fbo_supplies_monthly(test=False)
        stats_mock.assert_not_called()
        login_mock.assert_not_called()
        assert embed_builder.call_args.kwargs["transfer_status"] == "Not Required"

    def test_failed_transfer_prevents_supply_orders(
        self, monkeypatch, fake_utc_module, isolate_settings
    ):
        frozen = fake_utc_module(2027, 1, 1)
        monkeypatch.setattr(main, "datetime", frozen)
        monkeypatch.setattr(analytics, "datetime", frozen)
        isolate_settings.AUTO_BUY_SUPPLIES = True
        isolate_settings.supplies_monthly_reserve = 50000.0

        df = pd.DataFrame(
            [
                {
                    "Icao": "YCCY",
                    "Airport": "Cloncurry",
                    "SuppliesPerDay": 20,
                    "Supplies": 0,
                }
            ]
        )
        buy_mock = MagicMock()
        logout_mock = MagicMock()
        embed_builder = MagicMock(return_value=MagicMock(title="Sup", fields=[]))

        monkeypatch.setattr(main.fse_api, "create_data_frame", lambda: df)
        monkeypatch.setattr(
            main.fse_api,
            "fetch_statistics_by_key",
            lambda test, target_acc: pd.DataFrame([{"Personal_balance": 1000.0}]),
        )
        monkeypatch.setattr(main.fse_api, "login_fse_session", lambda s: True)
        monkeypatch.setattr(main.fse_api, "logout_fse_session", logout_mock)
        monkeypatch.setattr(main.fse_api, "send_fse_bank_transfer", lambda **kw: False)
        monkeypatch.setattr(main.fse_api, "buy_fse_supplies", buy_mock)
        monkeypatch.setattr(
            main.reporters, "build_monthly_supplies_embed", embed_builder
        )
        monkeypatch.setattr(main.notifications, "send_fbo_embed", MagicMock())

        main.run_fbo_supplies_monthly(test=False)
        buy_mock.assert_not_called()
        logout_mock.assert_called_once()
        assert embed_builder.call_args.args[2] == "Failed"

    def test_shortfall_transfer_and_auto_buy_succeed(
        self, monkeypatch, fake_utc_module, isolate_settings
    ):
        frozen = fake_utc_module(2027, 1, 1)
        monkeypatch.setattr(main, "datetime", frozen)
        monkeypatch.setattr(analytics, "datetime", frozen)
        isolate_settings.AUTO_BUY_SUPPLIES = True
        isolate_settings.supplies_monthly_reserve = 50000.0

        df = pd.DataFrame(
            [
                {
                    "Icao": "YCCY",
                    "Airport": "Cloncurry",
                    "SuppliesPerDay": 20,
                    "Supplies": 0,
                }
            ]
        )
        # Jan 2027 = 31d + 5d buffer = 36d * 20 = 720 kg * 6.75 = 4860.00; total = 54860.00
        transfer_mock = MagicMock(return_value=True)
        buy_mock = MagicMock(
            return_value={
                "icao": "YCCY",
                "status": "ordered",
                "message": "ok",
                "cost": 4860.0,
            }
        )
        logout_mock = MagicMock()
        embed_builder = MagicMock(return_value=MagicMock(title="Sup", fields=[]))

        monkeypatch.setattr(main.fse_api, "create_data_frame", lambda: df)
        monkeypatch.setattr(
            main.fse_api,
            "fetch_statistics_by_key",
            lambda test, target_acc: pd.DataFrame([{"Personal_balance": 50000.0}]),
        )
        monkeypatch.setattr(main.fse_api, "login_fse_session", lambda s: True)
        monkeypatch.setattr(main.fse_api, "logout_fse_session", logout_mock)
        monkeypatch.setattr(main.fse_api, "send_fse_bank_transfer", transfer_mock)
        monkeypatch.setattr(main.fse_api, "buy_fse_supplies", buy_mock)
        monkeypatch.setattr(
            main.reporters, "build_monthly_supplies_embed", embed_builder
        )
        monkeypatch.setattr(main.notifications, "send_fbo_embed", MagicMock())

        main.run_fbo_supplies_monthly(test=False)

        assert transfer_mock.call_args.kwargs["amount"] == pytest.approx(4860.0)
        assert buy_mock.call_args.kwargs["icao"] == "YCCY"
        assert buy_mock.call_args.kwargs["amount_kg"] == 720
        assert buy_mock.call_args.kwargs["group_id"] == "2002"
        logout_mock.assert_called_once()
        assert embed_builder.call_args.args[1] == pytest.approx(54860.0)
        assert embed_builder.call_args.args[2] == "Success"

    def test_missing_account_env_vars_marks_transfer_failed(
        self, monkeypatch, fake_utc_module, isolate_settings
    ):
        frozen = fake_utc_module(2027, 1, 1)
        monkeypatch.setattr(main, "datetime", frozen)
        monkeypatch.setattr(analytics, "datetime", frozen)
        isolate_settings.AUTO_BUY_SUPPLIES = True
        isolate_settings.FBO_ACC_ID = ""

        df = pd.DataFrame(
            [
                {
                    "Icao": "YCCY",
                    "Airport": "Cloncurry",
                    "SuppliesPerDay": 20,
                    "Supplies": 0,
                }
            ]
        )
        buy_mock = MagicMock()
        embed_builder = MagicMock(return_value=MagicMock(title="Sup", fields=[]))

        monkeypatch.setattr(main.fse_api, "create_data_frame", lambda: df)
        monkeypatch.setattr(
            main.fse_api,
            "fetch_statistics_by_key",
            lambda test, target_acc: pd.DataFrame([{"Personal_balance": 0.0}]),
        )
        monkeypatch.setattr(main.fse_api, "login_fse_session", lambda s: True)
        monkeypatch.setattr(main.fse_api, "logout_fse_session", MagicMock())
        monkeypatch.setattr(main.fse_api, "buy_fse_supplies", buy_mock)
        monkeypatch.setattr(
            main.reporters, "build_monthly_supplies_embed", embed_builder
        )
        monkeypatch.setattr(main.notifications, "send_fbo_embed", MagicMock())

        main.run_fbo_supplies_monthly(test=False)
        buy_mock.assert_not_called()
        assert embed_builder.call_args.args[2] == "Failed"
        assert "Missing" in embed_builder.call_args.args[3]


class TestSafeRunAndHeartbeat:
    def test_run_heartbeat_logs_version(self, monkeypatch):
        info_mock = MagicMock()
        monkeypatch.setattr(main.logger, "info", info_mock)

        main.run_heartbeat()
        info_mock.assert_called_once()
        logged_msg = info_mock.call_args.args[0]
        assert "fse-bot still running" in logged_msg
        assert main.__version__ in logged_msg

    def test_safe_run_passes_args_and_swallows_exceptions(self, monkeypatch):
        received = {}

        def _ok(a, b=None):
            received["a"] = a
            received["b"] = b

        main.safe_run(_ok, 1, b="two")
        assert received == {"a": 1, "b": "two"}

        alert_mock = MagicMock()
        log_exc_mock = MagicMock()
        monkeypatch.setattr(main.notifications, "send_alert_embed", alert_mock)
        monkeypatch.setattr(main.logger, "exception", log_exc_mock)

        def _explode():
            raise ValueError("unexpected failure")

        main.safe_run(_explode)
        log_exc_mock.assert_called_once()
        alert_mock.assert_called_once()
