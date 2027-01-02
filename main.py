#!/usr/bin/env python3.9

import schedule
import datetime
import time
import requests

from fse_pipeline.config import settings
from fse_pipeline import (
    fse_api,
    analytics,
    reporters,
    notifications,
    jobs_collector,
    __version__,
)
from fse_pipeline.logger import logger, setup_logging

# FBO Daily Check


def daily_fbo_check(test: bool = False):
    logger.info(f"Running FBO Monitoring Check (test={test})...")

    try:
        df = fse_api.create_test_data_frame() if test else fse_api.create_data_frame()
    except Exception as e:
        logger.error(f"Error getting datafeed: {e}")
        return

    # 1. Analytics processing
    low_supplies = analytics.get_supply_warnings(df)
    low_jeta = analytics.get_jeta_warnings(df)
    low_avgas = analytics.get_avgas_warnings(df)
    logger.info(
        f"FBO check results: {len(low_supplies)} low supplies, "
        f"{len(low_jeta)} Jet-A below threshold, "
        f"{len(low_avgas)} Avgas below threshold"
    )

    # 2. Optional auto-buy execution
    fuel_actions = []
    if not settings.AUTO_BUY_FUEL:
        logger.info("AUTO_BUY_FUEL is disabled; skipping automated fuel orders.")
    elif low_jeta.empty and low_avgas.empty:
        logger.info("All fuel tanks are above threshold; no bulk fuel orders needed.")
    else:
        # Always pull live balance for FSEGROUP1 (read-only) so TEST_MODE verifies the real account
        try:
            stats_df = fse_api.fetch_statistics_by_key(
                test=False, target_acc=settings.fsegroup1
            )
            available_cash = analytics.get_account_balance(stats_df)
        except Exception as e:
            msg = f"Skipped auto-buy due to FSEGROUP1 balance feed error: {e}"
            logger.error(f"❌ {msg}")
            fuel_actions.append({"icao": "ALL", "status": "failed", "message": msg})
        else:
            logger.info(f"💰 FSEGROUP1 available balance: ${available_cash:,.2f}")

            orders_to_place = {}

            for _, row in low_jeta.iterrows():
                fbo_id = int(row["FboId"])
                icao = row["Icao"]
                entry = orders_to_place.setdefault(
                    fbo_id, {"icao": icao, "100ll": 0, "jeta": 0}
                )
                entry["jeta"] = analytics.resolve_order_kg(
                    icao, "jet", settings.DEFAULT_JET_ORDER_KG
                )

            for _, row in low_avgas.iterrows():
                fbo_id = int(row["FboId"])
                icao = row["Icao"]
                entry = orders_to_place.setdefault(
                    fbo_id, {"icao": icao, "100ll": 0, "jeta": 0}
                )
                entry["100ll"] = analytics.resolve_order_kg(
                    icao, "avgas", settings.DEFAULT_AVGAS_ORDER_KG
                )

            session = requests.Session()
            logged_in = False
            try:
                logged_in = fse_api.login_fse_session(session)
                if logged_in:
                    for fbo_id, order in orders_to_place.items():
                        logger.info(
                            f"Fuel order queued for {order['icao']}: "
                            f"{order['100ll']:,} kg 100LL / {order['jeta']:,} kg JetA"
                        )
                        result = fse_api.order_fse_bulk_fuel(
                            session=session,
                            fbo_id=fbo_id,
                            icao=order["icao"],
                            amount_100ll=order["100ll"],
                            amount_jeta=order["jeta"],
                            available_cash=available_cash,
                            dry_run=test,
                        )
                        fuel_actions.append(result)

                        # Deduct cost of any confirmed order from our running balance
                        if result.get("cost"):
                            available_cash -= result["cost"]
                else:
                    msg = "Failed to authenticate FSE session for bulk fuel ordering"
                    logger.error(f"❌ {msg}")
                    fuel_actions.append(
                        {
                            "icao": "ALL",
                            "status": "failed",
                            "message": msg,
                        }
                    )
            finally:
                if logged_in:
                    fse_api.logout_fse_session(session)

    # 3. Report Building & Discord Delivery
    report_embed = reporters.build_combined_fbo_embed(
        low_supplies,
        low_jeta,
        low_avgas,
        test=test,
        fuel_actions=fuel_actions or None,
    )
    notifications.send_fbo_embed(report_embed)
    logger.info("Daily FBO check completed.")


# Monthly Maint Calcs


def run_mx_monthly(test: bool = False):
    """Runs month-end operations checks for aircraft maintenance/lease and executes financial transfers."""
    today_utc = datetime.datetime.now(datetime.timezone.utc).date()
    is_last_day_of_month = (today_utc + datetime.timedelta(days=1)).day == 1
    if not test and not is_last_day_of_month:
        logger.info("Skipping monthly MX check, it is not the last day of the month.")
        return

    month, year = analytics.calc_target_date()
    logger.info(
        f"Running Monthly Aircraft Lease & Transfer Pipeline for {month}/{year} "
        f"(test={test}, aircraft={len(settings.aircraft)})..."
    )

    try:
        # Step 1: Calculate aircraft usage and lease costs
        aircraft_summary = []
        total_lease_cost = 0.0

        for ac_reg, rate in settings.aircraft.items():
            df = fse_api.fetch_aircraft_flight_logs(ac_reg, month, year, test=test)
            hrs, cost = analytics.calculate_aircraft_lease_cost(df, rate)
            total_lease_cost += cost
            aircraft_summary.append(
                {"rego": ac_reg, "hours": hrs, "rate": rate, "cost": cost}
            )
            logger.info(f"MX usage {ac_reg}: {hrs} hrs @ ${rate}/hr = ${cost:,.2f}")

        # Step 2: Determine total monthly obligations (Monthly Fees + Step 1 Leases + Buffer)
        ac_key_df = fse_api.fetch_aircraft_by_key(test=test)
        monthly_ac_costs = analytics.calculate_monthly_aircraft_fees(ac_key_df)
        buffer_cost = settings.monthly_buffer
        total_obligations = total_lease_cost + monthly_ac_costs + buffer_cost

        # Step 3: Verify Aircraft Holding Account balance
        stats_df = fse_api.fetch_statistics_by_key(
            test=test, target_acc=settings.fsegroup2
        )
        aircraft_account_balance = analytics.get_account_balance(stats_df)
        logger.info(
            f"MX obligations ({month}/{year}): leases=${total_lease_cost:,.2f}, "
            f"monthly_fees=${monthly_ac_costs:,.2f}, buffer=${buffer_cost:,.2f}, "
            f"total=${total_obligations:,.2f} | "
            f"Aircraft Holding balance=${aircraft_account_balance:,.2f}"
        )
    except Exception as e:
        msg = f"Aborted Monthly MX run before transfers due to datafeed error: {e}"
        logger.error(f"❌ {msg}")
        notifications.send_alert_embed(
            reporters.build_system_alert_embed(
                "Monthly MX Datafeed Error", msg, test=test
            )
        )
        return

    session = requests.Session()
    logged_in = False
    transfer_status = "Success"
    transfer_notes = ""

    try:
        # 3a. Check if Aircraft Holding Account needs funds from User Account
        if aircraft_account_balance < total_obligations:
            shortfall = total_obligations - aircraft_account_balance
            logger.warning(
                f"Insufficient funds in Aircraft Holding Account. "
                f"Shortfall: ${shortfall:,.2f}. Attempting transfer from User Account..."
            )

            logged_in = fse_api.login_fse_session(session)
            if not logged_in:
                transfer_status = "Failed"
                transfer_notes = (
                    "Failed to authenticate web session for "
                    "User Account -> Aircraft Holding Account transfer."
                )
                logger.error(f"❌ {transfer_notes}")
                embed = reporters.build_monthly_mx_embed(
                    aircraft_summary,
                    month,
                    year,
                    monthly_ac_costs,
                    buffer_cost,
                    aircraft_account_balance,
                    transfer_status,
                    transfer_notes,
                    test=test,
                )
                notifications.send_mx_embed(embed)
                return

            transfer_a_to_b = fse_api.send_fse_bank_transfer(
                session=session,
                source_id=settings.PERSONAL_ACC_ID,
                target_id=settings.AIRCRAFT_ACC_ID,
                target_name=settings.AIRCRAFT_ACC_NAME,
                amount=shortfall,
                comment=f"Monthly obligations top-up ({month}/{year})",
                test=test,
            )

            if not transfer_a_to_b:
                transfer_status = "Failed"
                transfer_notes = (
                    f"Transfer of ${shortfall:,.2f} from User Account to "
                    f"Aircraft Holding Account failed."
                )
                logger.error(f"❌ {transfer_notes}")
                embed = reporters.build_monthly_mx_embed(
                    aircraft_summary,
                    month,
                    year,
                    monthly_ac_costs,
                    buffer_cost,
                    aircraft_account_balance,
                    transfer_status,
                    transfer_notes,
                    test=test,
                )
                notifications.send_mx_embed(embed)
                return

            transfer_notes += (
                f"Transferred ${shortfall:,.2f} from User Account to "
                f"Aircraft Holding Account. "
            )
            aircraft_account_balance += shortfall if not test else 1.00
        else:
            logger.info(
                "Aircraft Holding Account meets obligations; no top-up transfer needed."
            )

        # 3b. Transfer lease fees from Aircraft Holding Account to Maintenance Fund
        if total_lease_cost > 0:
            if not logged_in:
                logged_in = fse_api.login_fse_session(session)
            if not logged_in:
                transfer_status = "Failed"
                transfer_notes += (
                    "Failed to authenticate web session for "
                    "Aircraft Holding Account -> Maintenance Fund lease transfer."
                )
                logger.error(f"❌ {transfer_notes}")
                embed = reporters.build_monthly_mx_embed(
                    aircraft_summary,
                    month,
                    year,
                    monthly_ac_costs,
                    buffer_cost,
                    aircraft_account_balance,
                    transfer_status,
                    transfer_notes,
                    test=test,
                )
                notifications.send_mx_embed(embed)
                return

            transfer_b_to_c = fse_api.send_fse_bank_transfer(
                session=session,
                source_id=settings.AIRCRAFT_ACC_ID,
                target_id=settings.MAINT_ACC_ID,
                target_name=settings.MAINT_ACC_NAME,
                amount=total_lease_cost,
                comment=f"Monthly aircraft lease payment ({month}/{year})",
                test=test,
            )

            if not transfer_b_to_c:
                transfer_status = "Failed"
                transfer_notes += (
                    f"Transfer of ${total_lease_cost:,.2f} lease fees from "
                    f"Aircraft Holding Account to Maintenance Fund failed."
                )
                logger.error(f"❌ {transfer_notes}")
                embed = reporters.build_monthly_mx_embed(
                    aircraft_summary,
                    month,
                    year,
                    monthly_ac_costs,
                    buffer_cost,
                    aircraft_account_balance,
                    transfer_status,
                    transfer_notes,
                    test=test,
                )
                notifications.send_mx_embed(embed)
                return

            aircraft_account_balance -= total_lease_cost if not test else 1.00
            transfer_notes += (
                f"Transferred ${total_lease_cost:,.2f} lease fees from "
                f"Aircraft Holding Account to Maintenance Fund."
            )
        else:
            logger.info("Total lease cost is $0.00; no lease transfer needed.")

    finally:
        if logged_in:
            fse_api.logout_fse_session(session)

    embed = reporters.build_monthly_mx_embed(
        aircraft_summary,
        month,
        year,
        monthly_ac_costs,
        buffer_cost,
        aircraft_account_balance,
        transfer_status,
        transfer_notes,
        test=test,
    )

    logger.info(
        f"Monthly MX run finished ({month}/{year}): status={transfer_status}, "
        f"title={embed.title!r}, notes={transfer_notes or 'none'}"
    )
    notifications.send_mx_embed(embed)


# Monthly FBO Supplies Order
def run_fbo_supplies_monthly(test: bool = False):
    """Runs on the 1st of the month to top up FBO funds and order monthly supplies."""
    today_utc = datetime.datetime.now(datetime.timezone.utc).date()
    is_first_of_month = today_utc.day == 1
    if not test and not is_first_of_month:
        logger.info(
            "Skipping monthly FBO supplies check, it is not the 1st of the month."
        )
        return

    logger.info(f"Running Monthly FBO Supplies Pipeline (test={test})...")

    try:
        df = fse_api.create_test_data_frame() if test else fse_api.create_data_frame()
    except Exception as e:
        logger.error(f"❌ Error getting FBO datafeed for monthly supplies: {e}")
        return

    plan = analytics.calculate_monthly_supplies_orders(df)
    logger.info(
        f"Supplies plan ({plan['month_label']}, {plan['days_in_month']}d + "
        f"{plan['buffer_days']}d buffer): {len(plan['orders'])} order(s), "
        f"est_cost=${plan['total_order_cost']:,.2f}, "
        f"reserve=${plan['reserve_amount']:,.2f}, "
        f"total_required=${plan['total_required_funds']:,.2f}"
    )

    if not plan["orders"]:
        logger.info(
            "All FBOs are sufficiently stocked; no monthly supplies orders needed."
        )
        embed = reporters.build_monthly_supplies_embed(
            plan=plan,
            available_cash=0.0,
            transfer_status="Not Required",
            transfer_notes="All FBOs sufficiently stocked.",
            supply_actions=[],
            test=test,
        )
        notifications.send_fbo_embed(embed)
        return

    # Pull live FSEGROUP1 balance (read-only) so TEST_MODE checks the real account
    try:
        stats_df = fse_api.fetch_statistics_by_key(
            test=False, target_acc=settings.fsegroup1
        )
        available_cash = analytics.get_account_balance(stats_df)
    except Exception as e:
        msg = f"Aborted Monthly FBO Supplies run due to balance feed error: {e}"
        logger.error(f"❌ {msg}")
        notifications.send_alert_embed(
            reporters.build_system_alert_embed(
                "Monthly Supplies Balance Error", msg, test=test
            )
        )
        return

    logger.info(f"💰 FSEGROUP1 available balance: ${available_cash:,.2f}")

    transfer_status = "Not Required"
    transfer_notes = ""
    supply_actions = []

    needs_transfer = available_cash < plan["total_required_funds"]
    needs_session = needs_transfer or settings.AUTO_BUY_SUPPLIES

    if not needs_session:
        logger.info(
            "Sufficient FSEGROUP1 balance and AUTO_BUY_SUPPLIES is false (report only)."
        )
        supply_actions.append(
            {
                "icao": "ALL",
                "status": "skipped",
                "message": "AUTO_BUY_SUPPLIES is false (report only)",
                "cost": 0.0,
            }
        )
        embed = reporters.build_monthly_supplies_embed(
            plan,
            available_cash,
            transfer_status,
            transfer_notes,
            supply_actions,
            test=test,
        )
        notifications.send_fbo_embed(embed)
        return

    session = requests.Session()
    logged_in = False
    try:
        logged_in = fse_api.login_fse_session(session)
        if not logged_in:
            transfer_status = "Failed" if needs_transfer else "Not Required"
            transfer_notes = "Failed to authenticate FSE session."
            logger.error(f"❌ Monthly supplies: {transfer_notes}")
            supply_actions.append(
                {
                    "icao": "ALL",
                    "status": "failed",
                    "message": "Failed to authenticate FSE session",
                    "cost": 0.0,
                }
            )
        else:
            # Step 2: Automated transfer if below (orders + reserve)
            if needs_transfer:
                shortfall = plan["total_required_funds"] - available_cash
                if not (
                    settings.PERSONAL_ACC_ID
                    and settings.FBO_ACC_ID
                    and settings.FBO_ACC_NAME
                ):
                    transfer_status = "Failed"
                    transfer_notes = (
                        "Missing PERSONAL_ACC_ID, FBO_ACC_ID, or FBO_ACC_NAME in .env."
                    )
                    logger.error(
                        f"❌ Monthly supplies transfer aborted: {transfer_notes}"
                    )
                else:
                    logger.warning(
                        f"FSEGROUP1 shortfall of ${shortfall:,.2f}; "
                        f"attempting transfer to {settings.FBO_ACC_NAME}..."
                    )
                    ok = fse_api.send_fse_bank_transfer(
                        session=session,
                        source_id=settings.PERSONAL_ACC_ID,
                        target_id=settings.FBO_ACC_ID,
                        target_name=settings.FBO_ACC_NAME,
                        amount=shortfall,
                        comment=f"Monthly FBO supplies top-up ({plan['month_label']})",
                        test=test,
                    )
                    if ok:
                        transfer_status = "Success"
                        transfer_notes = (
                            f"Transferred ${shortfall:,.2f} to {settings.FBO_ACC_NAME}."
                        )
                        available_cash += shortfall if not test else 1.00
                    else:
                        transfer_status = "Failed"
                        transfer_notes = (
                            f"Transfer of ${shortfall:,.2f} to "
                            f"{settings.FBO_ACC_NAME} failed."
                        )
                        logger.error(f"❌ {transfer_notes}")
            else:
                logger.info(
                    "FSEGROUP1 balance covers required funds; no top-up transfer needed."
                )

            # Step 3: Place one-shot orders (only if AUTO_BUY_SUPPLIES is enabled and transfer didn't fail)
            if settings.AUTO_BUY_SUPPLIES and transfer_status != "Failed":
                for item in plan["orders"]:
                    logger.info(
                        f"Supply order queued for {item['icao']}: "
                        f"{item['order_kg']:,} kg (~${item['estimated_cost']:,.2f})"
                    )
                    res = fse_api.buy_fse_supplies(
                        session=session,
                        icao=item["icao"],
                        amount_kg=item["order_kg"],
                        group_id=settings.FBO_ACC_ID,
                        dry_run=test,
                    )
                    supply_actions.append(res)
            elif settings.AUTO_BUY_SUPPLIES and transfer_status == "Failed":
                logger.warning(
                    "Skipping monthly supply orders because account top-up failed."
                )
            elif not settings.AUTO_BUY_SUPPLIES:
                logger.info("AUTO_BUY_SUPPLIES is false; skipping supply orders.")
                supply_actions.append(
                    {
                        "icao": "ALL",
                        "status": "skipped",
                        "message": "AUTO_BUY_SUPPLIES is false (report only)",
                        "cost": 0.0,
                    }
                )
    finally:
        if logged_in:
            fse_api.logout_fse_session(session)

    embed = reporters.build_monthly_supplies_embed(
        plan, available_cash, transfer_status, transfer_notes, supply_actions, test=test
    )
    logger.info(
        f"Monthly FBO supplies run finished ({plan['month_label']}): "
        f"transfer={transfer_status}, actions={len(supply_actions)}, title={embed.title!r}"
    )
    notifications.send_fbo_embed(embed)


def run_heartbeat():
    """Logs a message confirming the bot process is still operating."""
    logger.info(f"fse-bot still running {__version__}")


def safe_run(job_func, *args, **kwargs):
    """Runs a scheduled job without letting unhandled exceptions kill the scheduler loop."""
    try:
        job_func(*args, **kwargs)
    except Exception as e:
        msg = f"Unhandled error in {job_func.__name__}: {e}"
        logger.exception(f"❌ {msg}")
        notifications.send_alert_embed(
            reporters.build_system_alert_embed("Scheduled Job Failure", msg)
        )


def daily_jobs_snapshot(test: bool = False):
    """Pulls daily Australia jobs snapshot, deduplicates by Id, and prunes >30d rows."""
    logger.info(f"Running Daily Jobs Snapshot Collector (test={test})...")
    result = jobs_collector.collect_daily_jobs(test=test)
    logger.info(
        f"Daily jobs snapshot completed: fetched={result['fetched']}, "
        f"added={result['added']}, pruned={result['pruned']}, "
        f"active={result['total_active']}"
    )


# Task scheduling - Times in UTC for Docker
schedule.every().day.at("00:00").do(safe_run, daily_jobs_snapshot)
schedule.every().day.at("20:00").do(safe_run, daily_fbo_check)
schedule.every().day.at("20:00").do(safe_run, run_mx_monthly)
schedule.every().day.at("00:00").do(safe_run, run_fbo_supplies_monthly)
schedule.every().hour.do(
    safe_run, run_heartbeat
)  # Optional: currently only runs once at startup


if __name__ == "__main__":
    setup_logging()
    logger.info(
        f"Starting FSE-Bot Schedule {__version__} "
        f"(TEST_MODE={settings.TEST_MODE}, "
        f"AUTO_BUY_FUEL={settings.AUTO_BUY_FUEL}, "
        f"AUTO_BUY_SUPPLIES={settings.AUTO_BUY_SUPPLIES})"
    )
    if not settings.TEST_MODE:
        fse_api.test_all_credentials()
        run_heartbeat()
        while True:
            schedule.run_pending()
            time.sleep(1)
    else:
        logger.info("TEST MODE ENABLED")
        daily_fbo_check(settings.TEST_MODE)
        run_mx_monthly(settings.TEST_MODE)
        run_fbo_supplies_monthly(settings.TEST_MODE)
