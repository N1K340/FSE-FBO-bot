# tests/test_fse_api.py
from pathlib import Path
from unittest.mock import MagicMock

import pandas as pd
import pytest
import requests

from fse_pipeline import fse_api

TEST_DATA_DIR = Path(__file__).parent / "test_data"

BULK_CONFIRM_FORM_HTML = (
    '<form action="userctl" method="post">'
    '<input type="hidden" name="event" value="confirmBulkFuel">'
    '<input type="hidden" name="id" value="16627">'
    '<input type="hidden" name="price" value="25000">'
    '<input type="hidden" name="daysOut" value="3">'
    "</form>"
)


class TestFetchCsvDatafeed:
    def test_success_returns_dataframe(self, monkeypatch, make_response):
        csv_body = "ColA,ColB\n1,2\n3,4\n"
        monkeypatch.setattr(fse_api.requests, "get", lambda url, timeout: make_response(csv_body))

        df = fse_api._fetch_csv_datafeed("https://example.invalid/feed", "Sample")
        assert list(df.columns) == ["ColA", "ColB"]
        assert len(df) == 2

    def test_empty_body_returns_empty_dataframe(self, monkeypatch, make_response):
        monkeypatch.setattr(fse_api.requests, "get", lambda url, timeout: make_response("   "))
        assert fse_api._fetch_csv_datafeed("https://example.invalid/feed", "Empty").empty

    def test_xml_error_raises_fse_api_error(self, monkeypatch, make_response):
        xml = '<?xml version="1.0"?><Error>Invalid key</Error>'
        monkeypatch.setattr(fse_api.requests, "get", lambda url, timeout: make_response(xml))

        with pytest.raises(fse_api.FSEAPIError, match="Invalid key"):
            fse_api._fetch_csv_datafeed("https://example.invalid/feed", "FBOs")

    def test_malformed_xml_raises_fse_api_error(self, monkeypatch, make_response):
        monkeypatch.setattr(
            fse_api.requests, "get", lambda url, timeout: make_response("<?xml broken")
        )
        with pytest.raises(fse_api.FSEAPIError, match="Malformed XML"):
            fse_api._fetch_csv_datafeed("https://example.invalid/feed", "FBOs")

    def test_network_error_redacts_api_keys(self, monkeypatch):
        def _boom(url, timeout):
            raise requests.ConnectionError(f"failed url={url}")

        monkeypatch.setattr(fse_api.requests, "get", _boom)
        secret_url = "https://server.fseconomy.net/data?userkey=TOPSECRET&readaccesskey=GRPSECRET"

        with pytest.raises(fse_api.FSENetworkError) as exc_info:
            fse_api._fetch_csv_datafeed(secret_url, "FBOs")

        assert "TOPSECRET" not in str(exc_info.value)
        assert "GRPSECRET" not in str(exc_info.value)
        assert "ConnectionError" in str(exc_info.value)

    def test_create_data_frame_builds_expected_url(self, monkeypatch, isolate_settings):
        captured = {}

        def _fake_fetch(url, label):
            captured["url"] = url
            captured["label"] = label
            return pd.DataFrame()

        monkeypatch.setattr(fse_api, "_fetch_csv_datafeed", _fake_fetch)
        fse_api.create_data_frame()

        assert "userkey=SECRET_USER_KEY" in captured["url"]
        assert "readaccesskey=SECRET_GROUP1_KEY" in captured["url"]
        assert "query=fbos" in captured["url"]
        assert captured["label"] == "FBOs By Key"


class TestCheckBulkFuelStatus:
    def test_available(self, make_response):
        session = MagicMock()
        session.get.return_value = make_response('<form action="buybulkfuelconfirm.jsp">')
        assert fse_api.check_bulk_fuel_status(session, 16627) == {
            "status": "available",
            "can_order": True,
            "eta": None,
        }

    def test_pending_delivery_parses_eta(self, make_response):
        html = (
            "You can only make bulk fuel requests once per 24 hours. "
            "Delivery is scheduled for 2027/01/05 14:30 GMT."
        )
        session = MagicMock()
        session.get.return_value = make_response(html)
        assert fse_api.check_bulk_fuel_status(session, 16627) == {
            "status": "pending_delivery",
            "can_order": False,
            "eta": "2027/01/05 14:30 GMT",
        }

    def test_cooldown_without_eta(self, make_response):
        session = MagicMock()
        session.get.return_value = make_response("You can only make bulk fuel requests.")
        assert fse_api.check_bulk_fuel_status(session, 16627) == {
            "status": "declined_cooldown",
            "can_order": False,
            "eta": None,
        }

    @pytest.mark.parametrize("marker", ["Not logged in", "Session expired"])
    def test_session_expired(self, make_response, marker):
        session = MagicMock()
        session.get.return_value = make_response(f"<html>{marker}</html>")
        assert fse_api.check_bulk_fuel_status(session, 16627)["status"] == "session_expired"

    def test_unknown_html(self, make_response):
        session = MagicMock()
        session.get.return_value = make_response("<html>unexpected page</html>")
        assert fse_api.check_bulk_fuel_status(session, 16627) == {
            "status": "unknown",
            "can_order": False,
            "eta": None,
        }

    def test_http_error(self, make_response):
        session = MagicMock()
        session.get.return_value = make_response(status_code=503)
        assert fse_api.check_bulk_fuel_status(session, 16627) == {
            "status": "error",
            "can_order": False,
            "eta": None,
        }


class TestOrderFseBulkFuel:
    @pytest.mark.parametrize(
        ("qty_100ll", "qty_jeta"),
        [(-5000, 0), (0, -5000), (55000, 0), (0, 55000), (7500, 0), (0, 12000)],
    )
    def test_rejects_invalid_quantities(self, qty_100ll, qty_jeta):
        session = MagicMock()
        result = fse_api.order_fse_bulk_fuel(
            session, 16627, "YBMA", amount_100ll=qty_100ll, amount_jeta=qty_jeta
        )
        assert result["status"] == "failed"
        assert "Invalid" in result["message"]
        session.get.assert_not_called()
        session.post.assert_not_called()

    def test_zero_quantities_skipped(self):
        session = MagicMock()
        result = fse_api.order_fse_bulk_fuel(session, 16627, "YBMA", 0, 0)
        assert result == {"icao": "YBMA", "status": "skipped", "message": "No fuel requested"}
        session.get.assert_not_called()

    @pytest.mark.parametrize(
        ("gate", "expected_fragment"),
        [
            (
                {"status": "pending_delivery", "can_order": False, "eta": "2027/01/05 14:30 GMT"},
                "Pending delivery (ETA: 2027/01/05 14:30 GMT)",
            ),
            ({"status": "declined_cooldown", "can_order": False, "eta": None}, "24h cooldown"),
            ({"status": "session_expired", "can_order": False, "eta": None}, "Blocked (session_expired)"),
        ],
    )
    def test_gate_blocked_skips_quote_post(self, monkeypatch, gate, expected_fragment):
        monkeypatch.setattr(fse_api, "check_bulk_fuel_status", lambda s, fid: gate)
        session = MagicMock()

        result = fse_api.order_fse_bulk_fuel(session, 16627, "YBMA", amount_jeta=15000)
        assert result["status"] == "skipped"
        assert expected_fragment in result["message"]
        session.post.assert_not_called()

    def test_dry_run_stops_after_gate(self, monkeypatch):
        monkeypatch.setattr(
            fse_api,
            "check_bulk_fuel_status",
            lambda s, fid: {"status": "available", "can_order": True, "eta": None},
        )
        session = MagicMock()

        result = fse_api.order_fse_bulk_fuel(
            session, 16627, "YBMA", amount_100ll=10000, amount_jeta=15000, dry_run=True
        )
        assert result["status"] == "dry_run"
        assert "10,000 kg 100LL" in result["message"]
        assert "15,000 kg JetA" in result["message"]
        session.post.assert_not_called()

    def test_quote_post_error_fails(self, monkeypatch, make_response):
        monkeypatch.setattr(
            fse_api,
            "check_bulk_fuel_status",
            lambda s, fid: {"status": "available", "can_order": True, "eta": None},
        )
        session = MagicMock()
        session.post.return_value = make_response(status_code=502)

        result = fse_api.order_fse_bulk_fuel(session, 16627, "YBMA", amount_jeta=15000)
        assert result["status"] == "failed"
        assert "Quote error:" in result["message"]

    def test_missing_confirm_form_fails(self, monkeypatch, make_response):
        monkeypatch.setattr(
            fse_api,
            "check_bulk_fuel_status",
            lambda s, fid: {"status": "available", "can_order": True, "eta": None},
        )
        session = MagicMock()
        session.post.return_value = make_response("<html>no hidden form</html>")

        result = fse_api.order_fse_bulk_fuel(session, 16627, "YBMA", amount_jeta=15000)
        assert result["status"] == "failed"
        assert "confirmBulkFuel" in result["message"]

    def test_insufficient_funds_skips_confirm_post(self, monkeypatch, make_response):
        monkeypatch.setattr(
            fse_api,
            "check_bulk_fuel_status",
            lambda s, fid: {"status": "available", "can_order": True, "eta": None},
        )
        session = MagicMock()
        session.post.return_value = make_response(BULK_CONFIRM_FORM_HTML)

        result = fse_api.order_fse_bulk_fuel(
            session, 16627, "YBMA", amount_jeta=15000, available_cash=24999.99
        )
        assert result["status"] == "skipped"
        assert "Insufficient funds" in result["message"]
        assert session.post.call_count == 1

    def test_confirm_post_http_error_caught_by_raise_for_status(self, monkeypatch, make_response):
        """Verifies resp2.raise_for_status() turns 4xx/5xx confirm responses into failures."""
        monkeypatch.setattr(
            fse_api,
            "check_bulk_fuel_status",
            lambda s, fid: {"status": "available", "can_order": True, "eta": None},
        )
        session = MagicMock()
        session.post.side_effect = [
            make_response(BULK_CONFIRM_FORM_HTML),
            make_response(text="Internal Server Error", status_code=500),
        ]

        result = fse_api.order_fse_bulk_fuel(
            session, 16627, "YBMA", amount_jeta=15000, available_cash=50000.0
        )
        assert result["status"] == "failed"
        assert "Confirm error:" in result["message"]
        assert "HTTP 500" in result["message"]

    def test_confirm_post_session_expired_and_fse_error(self, monkeypatch, make_response):
        monkeypatch.setattr(
            fse_api,
            "check_bulk_fuel_status",
            lambda s, fid: {"status": "available", "can_order": True, "eta": None},
        )
        session = MagicMock()
        session.post.side_effect = [
            make_response(BULK_CONFIRM_FORM_HTML),
            make_response("Session expired"),
        ]
        res_exp = fse_api.order_fse_bulk_fuel(session, 16627, "YBMA", amount_jeta=15000)
        assert res_exp == {"icao": "YBMA", "status": "failed", "message": "Session expired"}

        session.post.side_effect = [
            make_response(BULK_CONFIRM_FORM_HTML),
            make_response('<div class="content error">Not enough money</div>'),
        ]
        res_err = fse_api.order_fse_bulk_fuel(session, 16627, "YBMA", amount_jeta=15000)
        assert res_err["status"] == "failed"
        assert res_err["message"] == "FSE Error: Not enough money"

    def test_exact_cash_boundary_succeeds_and_returns_cost(self, monkeypatch, make_response):
        monkeypatch.setattr(
            fse_api,
            "check_bulk_fuel_status",
            lambda s, fid: {"status": "available", "can_order": True, "eta": None},
        )
        session = MagicMock()
        session.post.side_effect = [
            make_response(BULK_CONFIRM_FORM_HTML),
            make_response("<html>Order accepted</html>"),
        ]

        result = fse_api.order_fse_bulk_fuel(
            session,
            16627,
            "YBMA",
            amount_100ll=10000,
            amount_jeta=15000,
            available_cash=25000.00,
        )
        assert result["status"] == "ordered"
        assert result["cost"] == 25000
        assert "10,000 kg 100LL" in result["message"]
        assert "15,000 kg JetA" in result["message"]

        quote_call, confirm_call = session.post.call_args_list
        assert quote_call.args[0] == fse_api.BULK_FUEL_CONFIRM_URL
        assert quote_call.kwargs["data"] == {
            "id": "16627",
            "100LLAmount": "10000",
            "JetAAmount": "15000",
        }
        assert confirm_call.args[0] == fse_api.BASE_URL
        assert confirm_call.kwargs["data"]["event"] == "confirmBulkFuel"
        assert confirm_call.kwargs["data"]["price"] == "25000"


class TestBuyFseSupplies:
    def test_zero_amount_skipped(self):
        session = MagicMock()
        res = fse_api.buy_fse_supplies(session, "YCCY", 0, "2002")
        assert res["status"] == "skipped"
        assert res["cost"] == 0.0
        session.post.assert_not_called()

    def test_missing_group_id_failed(self):
        session = MagicMock()
        res = fse_api.buy_fse_supplies(session, "YCCY", 100, "")
        assert res["status"] == "failed"
        assert "FBO_ACC_ID" in res["message"]
        session.post.assert_not_called()

    def test_dry_run_estimates_cost_without_posting(self):
        session = MagicMock()
        res = fse_api.buy_fse_supplies(session, "YCCY", 100, "2002", dry_run=True)
        assert res["status"] == "dry_run"
        assert res["cost"] == 675.0
        session.post.assert_not_called()

    def test_success_posts_expected_payload(self, make_response):
        session = MagicMock()
        session.post.return_value = make_response("<html>Purchased</html>")

        res = fse_api.buy_fse_supplies(session, "yccy", 200, "2002")
        assert res["status"] == "ordered"
        assert res["cost"] == 1350.0
        assert session.post.call_args.args[0] == fse_api.BASE_URL
        assert session.post.call_args.kwargs["allow_redirects"] is True
        assert session.post.call_args.kwargs["data"] == {
            "amount": "200",
            "event": "buyGoods",
            "return": "airport.jsp",
            "account": "2002",
            "icao": "YCCY",
            "owner": "0",
            "type": "2",
            "returnpage": "/airport.jsp?icao=YCCY",
        }

    def test_session_expired_fse_error_and_http_error(self, make_response):
        session = MagicMock()
        session.post.return_value = make_response("Not logged in")
        assert fse_api.buy_fse_supplies(session, "YCCY", 50, "2002")["status"] == "failed"

        session.post.return_value = make_response('<div class="content error">Bad ICAO</div>')
        err = fse_api.buy_fse_supplies(session, "YCCY", 50, "2002")
        assert err["status"] == "failed"
        assert "Bad ICAO" in err["message"]

        session.post.return_value = make_response(status_code=500)
        http_err = fse_api.buy_fse_supplies(session, "YCCY", 50, "2002")
        assert http_err["status"] == "failed"
        assert "Order error:" in http_err["message"]


class TestSessionsAndTransfers:
    def test_login_success_and_failure_modes(self, make_response):
        session = MagicMock()
        session.headers = {}
        session.post.return_value = make_response('<html><a href="#">Log out</a></html>')
        assert fse_api.login_fse_session(session, "u", "p") is True

        session.post.return_value = make_response('<div class="content error">Banned</div>')
        assert fse_api.login_fse_session(session, "u", "p") is False

        session.post.return_value = make_response("<html>Invalid login</html>")
        assert fse_api.login_fse_session(session, "u", "p") is False

        session.post.side_effect = requests.Timeout("timed out")
        assert fse_api.login_fse_session(session, "u", "p") is False

    def test_logout_always_closes_session(self):
        session = MagicMock()
        session.get.side_effect = RuntimeError("drop")
        fse_api.logout_fse_session(session)
        session.close.assert_called_once()

    def test_bank_transfer_forces_one_dollar_in_test_mode(self, make_response):
        session = MagicMock()
        session.post.return_value = make_response("<html>OK</html>")

        ok = fse_api.send_fse_bank_transfer(
            session, "1001", "2002", "FBO Group", 9999.99, "Top-up", test=True
        )
        assert ok is True
        assert session.post.call_args.kwargs["data"]["amount"] == "1.00"

    def test_bank_transfer_live_mode_rounds_and_rejects_non_positive(self, make_response):
        session = MagicMock()
        session.post.return_value = make_response("<html>OK</html>")

        assert (
            fse_api.send_fse_bank_transfer(
                session, "1001", "2002", "FBO Group", 0, "Zero", test=False
            )
            is False
        )
        session.post.assert_not_called()

        ok = fse_api.send_fse_bank_transfer(
            session, "1001", "2002", "FBO Group", 1234.567, "Lease", test=False
        )
        assert ok is True
        assert session.post.call_args.kwargs["data"]["amount"] == "1234.57"

    def test_bank_transfer_error_responses(self, make_response):
        session = MagicMock()
        session.post.return_value = make_response("Session expired")
        assert (
            fse_api.send_fse_bank_transfer(session, "1", "2", "G", 50.0, "c", test=False)
            is False
        )

        session.post.return_value = make_response('<div class="content error">Low funds</div>')
        assert (
            fse_api.send_fse_bank_transfer(session, "1", "2", "G", 50.0, "c", test=False)
            is False
        )

        session.post.return_value = make_response(status_code=500)
        assert (
            fse_api.send_fse_bank_transfer(session, "1", "2", "G", 50.0, "c", test=False)
            is False
        )


class TestCredentialValidation:
    def test_check_single_key_pair_missing_key(self):
        with pytest.raises(fse_api.FSEAPIError, match="missing"):
            fse_api._check_single_key_pair("user_k", "", "Group 1 Key")

    def test_check_single_key_pair_valid_and_errors(self, monkeypatch, make_response):
        monkeypatch.setattr(
            fse_api.requests,
            "get",
            lambda url, timeout: make_response("<Statistics><Balance>1</Balance></Statistics>"),
        )
        fse_api._check_single_key_pair("u", "g", "Group 1 Key")

        monkeypatch.setattr(
            fse_api.requests,
            "get",
            lambda url, timeout: make_response("<Error>Bad key</Error>"),
        )
        with pytest.raises(fse_api.FSEAPIError, match="Bad key"):
            fse_api._check_single_key_pair("u", "g", "Group 1 Key")

        monkeypatch.setattr(
            fse_api.requests, "get", lambda url, timeout: make_response("<broken")
        )
        with pytest.raises(fse_api.FSEAPIError, match="malformed XML"):
            fse_api._check_single_key_pair("u", "g", "Group 1 Key")

        def _net_err(url, timeout):
            raise requests.ConnectionError(f"DNS fail for {url}")

        monkeypatch.setattr(fse_api.requests, "get", _net_err)
        with pytest.raises(fse_api.FSENetworkError) as exc_info:
            fse_api._check_single_key_pair("SECRET_U", "SECRET_G", "Group 1 Key")
        assert "SECRET_U" not in str(exc_info.value)
        assert "SECRET_G" not in str(exc_info.value)

    def test_validate_all_credentials_logs_out_on_login_failure(self, monkeypatch):
        monkeypatch.setattr(fse_api, "_check_single_key_pair", lambda *a, **kw: None)
        monkeypatch.setattr(fse_api, "login_fse_session", lambda *a, **kw: False)
        logout_mock = MagicMock()
        monkeypatch.setattr(fse_api, "logout_fse_session", logout_mock)

        with pytest.raises(fse_api.FSEAPIError, match="Web session login failed"):
            fse_api.validate_all_credentials("u", "g1", "g2", "user", "pw")
        logout_mock.assert_called_once()

    def test_test_all_credentials_permanent_error_does_not_retry(self, monkeypatch):
        calls = {"count": 0}
        alert_mock = MagicMock()
        sleep_mock = MagicMock()

        def _fail(*args):
            calls["count"] += 1
            raise fse_api.FSEAPIError("Bad key")

        monkeypatch.setattr(fse_api, "validate_all_credentials", _fail)
        monkeypatch.setattr(fse_api.notifications, "send_alert_embed", alert_mock)
        monkeypatch.setattr(fse_api.time, "sleep", sleep_mock)

        fse_api.test_all_credentials(max_attempts=5, retry_delay=10)
        assert calls["count"] == 1
        sleep_mock.assert_not_called()
        alert_mock.assert_called_once()

    def test_test_all_credentials_retries_transient_network_error_and_recovers(self, monkeypatch):
        calls = {"count": 0}
        alert_mock = MagicMock()
        sleep_mock = MagicMock()

        def _flaky(*args):
            calls["count"] += 1
            if calls["count"] < 2:
                raise fse_api.FSENetworkError("DNS blip")
            return True

        monkeypatch.setattr(fse_api, "validate_all_credentials", _flaky)
        monkeypatch.setattr(fse_api.notifications, "send_alert_embed", alert_mock)
        monkeypatch.setattr(fse_api.time, "sleep", sleep_mock)

        fse_api.test_all_credentials(max_attempts=3, retry_delay=5)
        assert calls["count"] == 2
        sleep_mock.assert_called_once_with(5)
        alert_mock.assert_not_called()

    def test_test_all_credentials_exhausts_retries_and_alerts(self, monkeypatch):
        alert_mock = MagicMock()
        sleep_mock = MagicMock()
        monkeypatch.setattr(
            fse_api,
            "validate_all_credentials",
            MagicMock(side_effect=fse_api.FSENetworkError("offline")),
        )
        monkeypatch.setattr(fse_api.notifications, "send_alert_embed", alert_mock)
        monkeypatch.setattr(fse_api.time, "sleep", sleep_mock)

        fse_api.test_all_credentials(max_attempts=3, retry_delay=1)
        assert sleep_mock.call_count == 2
        alert_mock.assert_called_once()


class TestFlightLogFilteringAndCsvFixtures:
    def test_fetch_aircraft_flight_logs_test_mode_supports_registration_and_aircraft_cols(
        self, tmp_path, monkeypatch
    ):
        csv_path = tmp_path / "logs.csv"
        pd.DataFrame(
            [
                {"Type": "maintenance", "Registration": "VH-NUO", "FlightTime": "0:00"},
                {"Type": "flight", "Registration": "VH-NUO", "FlightTime": "1:00"},
                {"Type": "flight", "Registration": "VH-FCZ", "FlightTime": "2:00"},
            ]
        ).to_csv(csv_path, index=False)
        monkeypatch.setattr(fse_api, "TEST_FLIGHT_LOGS_PATH", csv_path)

        res = fse_api.fetch_aircraft_flight_logs("VH-NUO", "01", "2027", test=True)
        assert len(res) == 1
        assert res["FlightTime"].iloc[0] == "1:00"

    def test_fetch_aircraft_flight_logs_live_filters_type_flight(self, monkeypatch):
        df = pd.DataFrame(
            [
                {"Type": "refuel", "FlightTime": "0:00"},
                {"Type": "flight", "FlightTime": "0:45"},
            ]
        )
        monkeypatch.setattr(fse_api, "_fetch_csv_datafeed", lambda url, label: df)

        res = fse_api.fetch_aircraft_flight_logs("VH-NUO", "01", "2027", test=False)
        assert len(res) == 1
        assert res["Type"].iloc[0] == "flight"

    @pytest.mark.integration
    def test_real_test_data_csvs_load_with_expected_schemas(self):
        if not (TEST_DATA_DIR / "FBOs By Key.csv").exists():
            pytest.skip("tests/test_data/ CSV fixtures not present")

        fbos = fse_api.create_test_data_frame()
        assert {"FboId", "Icao", "FuelJetAGal", "Fuel100LLGal", "SuppliedDays"}.issubset(
            fbos.columns
        )
        assert not fbos.empty

        aircraft = fse_api.fetch_aircraft_by_key(test=True)
        assert "MonthlyFee" in aircraft.columns

        stats = fse_api.fetch_statistics_by_key(test=True)
        assert "Personal_balance" in stats.columns

        logs = fse_api.fetch_aircraft_flight_logs("VH-NUO", "08", "2026", test=True)
        assert not logs.empty
        assert (logs["Type"] == "flight").all()
