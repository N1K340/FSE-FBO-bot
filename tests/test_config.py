# tests/test_config.py
import pytest

from fse_pipeline.config import Settings


class TestTankMappings:
    def test_default_tank_thresholds_and_order_sizes(self):
        cfg = Settings(_env_file=None)
        assert cfg.TANK_THRESHOLDS == {
            "10ft": 1090,
            "20ft": 3720,
            "40ft": 6700,
        }
        assert cfg.DEFAULT_AVGAS_THRESHOLD == 1090
        assert cfg.DEFAULT_JET_THRESHOLD == 3720
        assert cfg.TANK_ORDER_KG == {
            "10ft": 5000,
            "20ft": 10000,
            "40ft": 15000,
        }
        assert cfg.DEFAULT_AVGAS_ORDER_KG == 5000
        assert cfg.DEFAULT_JET_ORDER_KG == 10000

    def test_env_aliases_override_defaults(self, monkeypatch):
        monkeypatch.setenv("TEST_MODE", "true")
        monkeypatch.setenv("AUTO_BUY_FUEL", "true")
        monkeypatch.setenv("DEFAULT_AVGAS_ORDER_KG", "10000")
        monkeypatch.setenv("DEFAULT_JET_ORDER_KG", "15000")
        monkeypatch.setenv("SUPPLIES_MONTHLY_RESERVE", "75000.50")
        monkeypatch.setenv("MONTHLY_BUFFER", "12500.25")
        monkeypatch.setenv(
            "FBO_OVERRIDES", "{'YBMA': {'jet': '40ft', 'avgas': '20ft'}}"
        )
        monkeypatch.setenv("AIRCRAFT", '{"VH-NUO": 1000, "A62-001": 700}')

        cfg = Settings(_env_file=None)
        assert cfg.TEST_MODE is True
        assert cfg.AUTO_BUY_FUEL is True
        assert cfg.DEFAULT_AVGAS_ORDER_KG == 10000
        assert cfg.DEFAULT_JET_ORDER_KG == 15000
        assert cfg.supplies_monthly_reserve == 75000.50
        assert cfg.monthly_buffer == 12500.25
        assert cfg.fbo_overrides == {"YBMA": {"jet": "40ft", "avgas": "20ft"}}
        assert cfg.aircraft == {"VH-NUO": 1000, "A62-001": 700}


class TestParseDictString:
    def test_json_string(self):
        result = Settings.parse_dict_string('{"YBMA": {"jet": "40ft"}}')
        assert result == {"YBMA": {"jet": "40ft"}}

    def test_python_literal_string(self):
        result = Settings.parse_dict_string(
            "{'YBMA': {'jet': '40ft', 'avgas': '20ft'}}"
        )
        assert result == {"YBMA": {"jet": "40ft", "avgas": "20ft"}}

    @pytest.mark.parametrize("raw", ["", "   ", "\t\n"])
    def test_empty_or_whitespace_string_returns_empty_dict(self, raw):
        assert Settings.parse_dict_string(raw) == {}

    def test_dict_input_returned_as_is(self):
        data = {"VH-NUO": 1000}
        assert Settings.parse_dict_string(data) == data

    @pytest.mark.parametrize("raw", [None, 123, ["a", "b"]])
    def test_non_dict_non_string_returns_empty_dict(self, raw):
        assert Settings.parse_dict_string(raw) == {}

    def test_invalid_string_raises_value_error(self):
        with pytest.raises(ValueError, match="Invalid dictionary string"):
            Settings.parse_dict_string("{not valid dict")

    @pytest.mark.parametrize("raw", ['["a", "b"]', "[1, 2, 3]", '"just a string"'])
    def test_valid_non_dict_literal_raises_value_error(self, raw):
        with pytest.raises(ValueError, match="Expected a dict"):
            Settings.parse_dict_string(raw)
