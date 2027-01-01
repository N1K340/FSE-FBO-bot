# tests/test_reporters.py
import pandas as pd

from fse_pipeline import reporters


def test_build_combined_fbo_embed_empty_healthy_state():
    empty = pd.DataFrame()
    embed = reporters.build_combined_fbo_embed(empty, empty, empty, test=False)
    assert "[TEST MODE]" not in embed.title
    assert "FSE FBO Daily Report" in embed.title
    assert len(embed.fields) == 1
    assert "healthy supplies" in embed.fields[0].value.lower()


def test_build_combined_fbo_embed_with_warnings_and_actions():
    supplies = pd.DataFrame(
        [{"Airport": "Cloncurry", "Icao": "YCCY", "SuppliedDays": 2}]
    )
    jeta = pd.DataFrame(
        [{"Airport": "Mt Isa", "Icao": "YBMA", "FuelJetA": 11469, "FuelJetAGal": 4267}]
    )
    avgas = pd.DataFrame(
        [
            {
                "Airport": "Normanton",
                "Icao": "YNTN",
                "Fuel100LL": 3134,
                "Fuel100LLGal": 1166,
            }
        ]
    )
    actions = [
        {"icao": "YBMA", "status": "ordered", "message": "Ordered 15,000 kg JetA"},
        {"icao": "YNTN", "status": "custom_unknown", "message": "Note"},
    ]

    embed = reporters.build_combined_fbo_embed(
        supplies, jeta, avgas, test=True, fuel_actions=actions
    )
    assert "[TEST MODE]" in embed.title
    field_names = [f.name for f in embed.fields]
    assert len(field_names) == 4
    assert any("Low Supplies" in n for n in field_names)
    assert any("Jet-A Below Threshold" in n for n in field_names)
    assert any("Avgas Below Threshold" in n for n in field_names)
    assert any("Automated Fuel Orders" in n for n in field_names)
    assert "(YCCY)" in embed.fields[0].value
    assert "(YBMA)" in embed.fields[1].value
    assert "11,469 kg" in embed.fields[1].value
    assert "4,267 gal" in embed.fields[1].value
    assert "(YNTN)" in embed.fields[2].value
    assert "3,134 kg" in embed.fields[2].value
    assert "1,166 gal" in embed.fields[2].value
    assert "YBMA" in embed.fields[3].value
    assert "YNTN" in embed.fields[3].value


def test_build_monthly_supplies_embed_empty_orders():
    plan = {
        "month_label": "01/2027",
        "days_in_month": 31,
        "buffer_days": 5,
        "target_days": 36,
        "orders": [],
        "total_order_cost": 0.0,
        "reserve_amount": 50000.0,
        "total_required_funds": 50000.0,
    }
    embed = reporters.build_monthly_supplies_embed(plan, 0.0, "Not Required", "", [])
    assert embed.color.value == 0x2ECC71
    assert "sufficient supplies" in embed.description.lower()
    assert len(embed.fields) == 0


def test_build_monthly_supplies_embed_marks_red_on_action_failure():
    plan = {
        "month_label": "01/2027",
        "days_in_month": 31,
        "buffer_days": 5,
        "target_days": 36,
        "orders": [
            {
                "icao": "YCCY",
                "current_kg": 10,
                "required_kg": 720,
                "order_kg": 710,
                "estimated_cost": 4792.50,
            }
        ],
        "total_order_cost": 4792.50,
        "reserve_amount": 50000.0,
        "total_required_funds": 54792.50,
    }
    embed = reporters.build_monthly_supplies_embed(
        plan,
        available_cash=60000.0,
        transfer_status="Not Required",
        transfer_notes="Sufficient balance",
        supply_actions=[{"icao": "YCCY", "status": "failed", "message": "HTTP 500"}],
        test=True,
    )
    assert "[TEST MODE]" in embed.title
    assert embed.color.value == 0xE74C3C
    assert len(embed.fields) == 3
    assert "YCCY" in embed.fields[0].value
    assert "$54,792.50" in embed.fields[1].value
    assert "Sufficient balance" in embed.fields[1].value
    assert "HTTP 500" in embed.fields[2].value


def test_build_monthly_mx_embed_success_and_failure_colors():
    summary = [{"rego": "VH-NUO", "hours": 4.2, "rate": 1000, "cost": 4200.0}]
    ok_embed = reporters.build_monthly_mx_embed(
        summary, "01", "2027", 59408.0, 10000.0, 80000.0, "Success", "Done", test=False
    )
    assert ok_embed.color.value == 0x2ECC71
    assert "$73,608.00" in ok_embed.fields[1].value  # 4200 + 59408 + 10000

    empty_fail = reporters.build_monthly_mx_embed(
        [], "01", "2027", 0.0, 0.0, 0.0, "Failed", "Auth failed", test=True
    )
    assert "[TEST MODE]" in empty_fail.title
    assert empty_fail.color.value == 0xE74C3C
    assert "No aircraft active" in empty_fail.description


def test_build_system_alert_embed_truncates_long_messages():
    long_msg = "x" * 5000
    embed = reporters.build_system_alert_embed("Boom", long_msg, test=True)
    assert "[TEST MODE]" in embed.title
    assert "Boom" in embed.title
    assert embed.color.value == 0xE74C3C
    # Wrapped in triple backticks -> 3900 + 6 chars
    assert len(embed.description) == 3906
