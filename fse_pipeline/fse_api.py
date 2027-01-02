# fse_pipeline/fse_api.py
import re
import sys
import requests
import time
import io
import pandas as pd
import xml.etree.ElementTree as ET

from pathlib import Path
from typing import Optional
from fse_pipeline.config import settings
from fse_pipeline import reporters, notifications
from fse_pipeline.logger import logger

TEST_DATA_DIR = Path(__file__).parent.parent / "tests" / "test_data"
TEST_FLIGHT_LOGS_PATH = TEST_DATA_DIR / "Flight Logs by Reg.csv"
TEST_AIRCRAFT_PATH = TEST_DATA_DIR / "Aircraft By Key.csv"
TEST_STATS_PATH = TEST_DATA_DIR / "Statistics By Key.csv"

BASE_URL = "https://server.fseconomy.net/userctl"
BULK_FUEL_PAGE_URL = "https://server.fseconomy.net/buybulkfuel.jsp"
BULK_FUEL_CONFIRM_URL = "https://server.fseconomy.net/buybulkfuelconfirm.jsp"


def fetch_jobs_from_icaos(
    icaos: list[str],
    test: bool = False,
) -> pd.DataFrame:
    """Fetches jobsfrom CSV datafeed for a list of ICAOs in a single request."""
    if test:
        logger.info(f"[TEST MODE] Skipping live jobsfrom fetch for {len(icaos)} ICAOs.")
        return pd.DataFrame()

    clean_icaos = [c.strip().upper() for c in icaos if c and c.strip()]
    if not clean_icaos:
        return pd.DataFrame()

    icao_param = "-".join(clean_icaos)
    url = (
        f"https://server.fseconomy.net/data?userkey={settings.fse_user_key}"
        f"&format=csv&query=icao&search=jobsfrom&icaos={icao_param}"
    )
    return _fetch_csv_datafeed(url, f"Jobs From ({len(clean_icaos)} ICAOs)")


# FBO Data Feeds
def _fetch_csv_datafeed(url: str, label: str) -> pd.DataFrame:
    """Fetches an FSE CSV datafeed with a timeout, error checking, and key-safe errors."""
    try:
        resp = requests.get(url, timeout=15)
        resp.raise_for_status()
    except requests.RequestException as e:
        raise FSENetworkError(f"Failed to fetch {label}: {type(e).__name__}") from e

    body = resp.text.strip()
    if body.startswith("<?xml") or body.startswith("<Error>"):
        try:
            root = ET.fromstring(body)
            if root.tag == "Error":
                msg = root.text.strip() if root.text else "Unknown FSE error"
                raise FSEAPIError(f"FSE API error for {label}: {msg}")
        except ET.ParseError as e:
            raise FSEAPIError(f"Malformed XML response for {label}") from e

    if not body:
        logger.warning(f"⚠️ FSE datafeed '{label}' returned an empty body.")
        return pd.DataFrame()
    return pd.read_csv(io.StringIO(body))


def create_test_data_frame():
    script_dir = Path(__file__).resolve().parent.parent
    return pd.read_csv(script_dir / "tests" / "test_data" / "FBOs By Key.csv")


def create_data_frame():
    url = (
        f"https://server.fseconomy.net/data?userkey={settings.fse_user_key}"
        f"&format=csv&query=fbos&search=key&readaccesskey={settings.fsegroup1}"
    )
    return _fetch_csv_datafeed(url, "FBOs By Key")


# FBO Consumables Functions
def check_bulk_fuel_status(session: requests.Session, fbo_id: int | str) -> dict:
    """
    Read-only GET check against buybulkfuel.jsp.
    Returns dict with keys: status, can_order, eta.
    """
    try:
        resp = session.get(BULK_FUEL_PAGE_URL, params={"id": str(fbo_id)}, timeout=10)
        resp.raise_for_status()
        html = resp.text
    except Exception as e:
        logger.error(f"❌ Error checking bulk fuel status for FboId {fbo_id}: {e}")
        return {"status": "error", "can_order": False, "eta": None}

    if "Not logged in" in html or "Session expired" in html:
        logger.error(f"❌ Bulk fuel status check for FboId {fbo_id}: session expired.")
        return {"status": "session_expired", "can_order": False, "eta": None}

    if "You can only make bulk fuel requests" in html:
        eta_match = re.search(
            r"Delivery is scheduled for\s+(\d{4}/\d{2}/\d{2}\s+\d{2}:\d{2}\s+GMT)",
            html,
        )
        if eta_match:
            return {
                "status": "pending_delivery",
                "can_order": False,
                "eta": eta_match.group(1),
            }
        text_snippet = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).strip()
        idx = text_snippet.find("You can only make bulk fuel requests")
        logger.info(
            f"Bulk fuel cooldown text for FboId {fbo_id} (no ETA matched): "
            f"{text_snippet[idx:idx + 180]}"
        )
        return {"status": "declined_cooldown", "can_order": False, "eta": None}

    if "buybulkfuelconfirm.jsp" in html:
        return {"status": "available", "can_order": True, "eta": None}

    snippet = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).strip()[:200]
    logger.warning(
        f"⚠️ Unexpected buybulkfuel.jsp HTML for FboId {fbo_id}: {snippet!r}"
    )
    return {"status": "unknown", "can_order": False, "eta": None}


def order_fse_bulk_fuel(
    session: requests.Session,
    fbo_id: int | str,
    icao: str,
    amount_100ll: int = 0,
    amount_jeta: int = 0,
    available_cash: Optional[float] = None,
    dry_run: bool = False,
) -> dict:
    """
    Checks status via buybulkfuel.jsp, fetches the quote form from
    buybulkfuelconfirm.jsp, and posts confirmBulkFuel to userctl.
    """
    for label, qty in (("100LL", amount_100ll), ("JetA", amount_jeta)):
        if qty < 0 or qty > 50000 or qty % 5000 != 0:
            msg = f"Invalid {label} qty ({qty} kg)"
            logger.error(f"❌ {icao}: {msg}")
            return {
                "icao": icao,
                "status": "failed",
                "message": msg,
            }

    if amount_100ll == 0 and amount_jeta == 0:
        logger.info(f"⏭️ {icao}: No fuel requested")
        return {"icao": icao, "status": "skipped", "message": "No fuel requested"}

    # 1. Read-only lockout check before touching the quote page
    gate = check_bulk_fuel_status(session, fbo_id)
    if not gate["can_order"]:
        if gate["status"] == "pending_delivery":
            msg = f"Pending delivery (ETA: {gate['eta']})"
        elif gate["status"] == "declined_cooldown":
            msg = "24h cooldown active"
        else:
            msg = f"Blocked ({gate['status']})"
        logger.info(f"⏭️ {icao}: {msg}")
        return {"icao": icao, "status": "skipped", "message": msg}

    # 2. In dry_run / test mode, stop right after confirming the page is open
    if dry_run:
        msg = (
            f"[DRY RUN] Would order {amount_100ll:,} kg 100LL / {amount_jeta:,} kg JetA"
        )
        logger.info(f"🧪 {icao}: {msg}")
        return {"icao": icao, "status": "dry_run", "message": msg}

    # 3. Request server-generated quote & hidden confirmation inputs
    try:
        resp1 = session.post(
            BULK_FUEL_CONFIRM_URL,
            data={
                "id": str(fbo_id),
                "100LLAmount": str(amount_100ll),
                "JetAAmount": str(amount_jeta),
            },
            timeout=10,
        )
        resp1.raise_for_status()
        html = resp1.text
    except Exception as e:
        msg = f"Quote error: {e}"
        logger.error(f"❌ {icao}: {msg}")
        return {"icao": icao, "status": "failed", "message": msg}

    hidden_inputs = dict(
        re.findall(
            r'<input[^>]+type=["\']hidden["\'][^>]+name=["\']([^"\']+)["\'][^>]+value=["\']([^"\']*)["\']',
            html,
            re.IGNORECASE,
        )
    )
    if hidden_inputs.get("event") != "confirmBulkFuel":
        msg = "Could not parse confirmBulkFuel form"
        logger.error(f"❌ {icao}: {msg}")
        return {
            "icao": icao,
            "status": "failed",
            "message": msg,
        }

    quoted_price = int(hidden_inputs.get("price", 0))
    days_out = hidden_inputs.get("daysOut", "?")

    # Balance guard before submitting confirmBulkFuel
    if available_cash is not None and quoted_price > available_cash:
        msg = (
            f"Insufficient funds (need ${quoted_price:,}, "
            f"have ${available_cash:,.2f})"
        )
        logger.warning(f"🛑 {icao}: {msg}")
        return {"icao": icao, "status": "skipped", "message": msg}

    # 4. Submit final order to userctl
    try:
        resp2 = session.post(BASE_URL, data=hidden_inputs, timeout=10)
        resp2.raise_for_status()
        res_text = resp2.text

        if "Not logged in" in res_text or "Session expired" in res_text:
            msg = "Session expired"
            logger.error(f"❌ {icao}: Bulk fuel confirm failed - {msg}")
            return {"icao": icao, "status": "failed", "message": msg}

        error_match = re.search(
            r'<div\s+class=["\']content error["\']>\s*"?([^<"\n]+)"?',
            res_text,
            re.IGNORECASE,
        )
        if error_match:
            msg = f"FSE Error: {error_match.group(1).strip()}"
            logger.error(f"❌ {icao}: {msg}")
            return {
                "icao": icao,
                "status": "failed",
                "message": msg,
            }

        msg = (
            f"Ordered {amount_100ll:,} kg 100LL / {amount_jeta:,} kg JetA "
            f"(${quoted_price:,}, ~{days_out}d)"
        )
        logger.info(f"✅ {icao}: {msg}")
        return {
            "icao": icao,
            "status": "ordered",
            "message": msg,
            "cost": quoted_price,
        }
    except Exception as e:
        msg = f"Confirm error: {e}"
        logger.error(f"❌ {icao}: {msg}")
        return {"icao": icao, "status": "failed", "message": msg}


def buy_fse_supplies(
    session: requests.Session,
    icao: str,
    amount_kg: int,
    group_id: str,
    dry_run: bool = False,
) -> dict:
    """Places a one-shot supplies order via userctl (event=buyGoods)."""
    if amount_kg <= 0:
        logger.info(f"⏭️ {icao}: No supplies needed")
        return {
            "icao": icao,
            "status": "skipped",
            "message": "No supplies needed",
            "cost": 0.0,
        }

    if not group_id:
        msg = "Missing FBO_ACC_ID configuration"
        logger.error(f"❌ {icao}: {msg}")
        return {
            "icao": icao,
            "status": "failed",
            "message": msg,
            "cost": 0.0,
        }

    estimated_cost = round(amount_kg * settings.SUPPLIES_PRICE_PER_KG, 2)
    if dry_run:
        msg = f"[DRY RUN] Would buy {amount_kg:,} kg supplies (~${estimated_cost:,.2f})"
        logger.info(f"🧪 {icao}: {msg}")
        return {
            "icao": icao,
            "status": "dry_run",
            "message": msg,
            "cost": estimated_cost,
        }

    payload = {
        "amount": str(int(amount_kg)),
        "event": "buyGoods",
        "return": "airport.jsp",
        "account": str(group_id),
        "icao": icao.upper(),
        "owner": "0",
        "type": "2",
        "returnpage": f"/airport.jsp?icao={icao.upper()}",
    }

    try:
        resp = session.post(BASE_URL, data=payload, allow_redirects=True, timeout=10)
        resp.raise_for_status()
        res_text = resp.text

        if "Not logged in" in res_text or "Session expired" in res_text:
            msg = "Session expired"
            logger.error(f"❌ {icao}: Supplies order failed - {msg}")
            return {
                "icao": icao,
                "status": "failed",
                "message": msg,
                "cost": 0.0,
            }

        error_match = re.search(
            r'<div\s+class=["\']content error["\']>\s*"?([^<"\n]+)"?',
            res_text,
            re.IGNORECASE,
        )
        if error_match:
            msg = f"FSE Error: {error_match.group(1).strip()}"
            logger.error(f"❌ {icao}: {msg}")
            return {
                "icao": icao,
                "status": "failed",
                "message": msg,
                "cost": 0.0,
            }

        msg = f"Purchased {amount_kg:,} kg supplies (~${estimated_cost:,.2f})"
        logger.info(f"✅ {icao}: {msg}")
        return {
            "icao": icao,
            "status": "ordered",
            "message": msg,
            "cost": estimated_cost,
        }
    except Exception as e:
        msg = f"Order error: {e}"
        logger.error(f"❌ {icao}: {msg}")
        return {
            "icao": icao,
            "status": "failed",
            "message": msg,
            "cost": 0.0,
        }


# Aircraft & Statistics Data Feeds


def fetch_aircraft_flight_logs(
    ac_reg: str, month: str, year: str, test: bool = False
) -> pd.DataFrame:
    """Fetches flight log data for a specific aircraft registration."""
    if test:
        try:
            df = pd.read_csv(TEST_FLIGHT_LOGS_PATH)
            if not df.empty:
                reg_col = (
                    "Registration"
                    if "Registration" in df.columns
                    else "Aircraft" if "Aircraft" in df.columns else None
                )
                if reg_col:
                    return df[(df["Type"] == "flight") & (df[reg_col] == ac_reg)]
                return df[df["Type"] == "flight"]
            return pd.DataFrame()
        except Exception as e:
            logger.error(f"❌ Error reading test flight log CSV: {e}")
            return pd.DataFrame()

    url = (
        f"https://server.fseconomy.net/data?userkey={settings.fse_user_key}"
        f"&format=csv&query=flightlogs&search=monthyear"
        f"&aircraftreg={ac_reg}&month={month}&year={year}"
    )
    df = _fetch_csv_datafeed(url, f"Flight Logs ({ac_reg})")
    if not df.empty and "Type" in df.columns:
        return df[df["Type"] == "flight"]
    return pd.DataFrame()


def fetch_aircraft_by_key(test: bool = False) -> pd.DataFrame:
    """Fetches aircraft list by key to evaluate fixed monthly costs."""
    if test:
        try:
            return pd.read_csv(TEST_AIRCRAFT_PATH)
        except Exception as e:
            logger.error(f"❌ Error loading test aircraft CSV: {e}")
            return pd.DataFrame()

    url = (
        f"https://server.fseconomy.net/data?userkey={settings.fse_user_key}"
        f"&format=csv&query=aircraft&search=key&readaccesskey={settings.fsegroup2}"
    )
    return _fetch_csv_datafeed(url, "Aircraft By Key")


def fetch_statistics_by_key(test: bool = False, target_acc: str = "") -> pd.DataFrame:
    """Fetches group statistics by key to inspect balances."""
    if test:
        try:
            return pd.read_csv(TEST_STATS_PATH)
        except Exception as e:
            logger.error(f"❌ Error loading test statistics CSV: {e}")
            return pd.DataFrame()

    url = (
        f"https://server.fseconomy.net/data?userkey={settings.fse_user_key}"
        f"&format=csv&query=statistics&search=key&readaccesskey={target_acc}"
    )
    return _fetch_csv_datafeed(url, "Statistics By Key")


# Web Session & Financial Transfer Functions


def login_fse_session(
    session: requests.Session,
    username: Optional[str] = None,
    password: Optional[str] = None,
) -> bool:
    """Authenticates the web session against FSE userctl."""
    user = username or settings.fse_username
    pwd = password or settings.fsepassword

    session.headers.update(
        {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
            "Referer": "https://server.fseconomy.net/index.jsp",
        }
    )

    login_payload = {
        "user": user,
        "password": pwd,
        "event": "Agree & Log in",
    }

    logger.info("🔐 Authenticating FSE session...")
    try:
        response = session.post(BASE_URL, data=login_payload, timeout=10)
        response.raise_for_status()
        res_text = response.text

        error_match = re.search(
            r'<div\s+class=["\']content error["\']>\s*"?([^<"\n]+)"?',
            res_text,
            re.IGNORECASE,
        )

        if error_match:
            clean_msg = error_match.group(1).strip()
            logger.error(f"❌ Login failed [FSE Error]: {clean_msg}")
            return False

        if "Log out" not in res_text:
            logger.error("❌ Login failed: Invalid credentials or session rejected.")
            return False
        logger.info("✅ Login successful! Session established.")
        return True
    except Exception as e:
        logger.error(f"❌ Session login request failed: {e}")
        return False


def logout_fse_session(session: requests.Session) -> None:
    """Safely logs out and terminates the FSE web session."""
    logger.info("🔒 Logging out of FSE...")
    try:
        session.get(f"{BASE_URL}?event=Log+out", timeout=5)
    except Exception as e:
        logger.warning(f"⚠️ Warning during logout: {e}")
    finally:
        session.close()


def send_fse_bank_transfer(
    session: requests.Session,
    source_id: str,
    target_id: str,
    target_name: str,
    amount: float,
    comment: str,
    test: bool = True,
) -> bool:
    """Executes a bank transfer POST request using an active web session."""
    transfer_amount_val = 1.00 if test else round(float(amount), 2)
    if transfer_amount_val <= 0:
        logger.error(
            f"❌ Transfer aborted: invalid amount (${transfer_amount_val:.2f})."
        )
        return False

    transfer_amount_str = f"{transfer_amount_val:.2f}"

    transfer_payload = {
        "event": "bankTransfer",
        "returnpage": "/banksummary.jsp",
        "id": source_id,
        "accountname": target_name,
        "account": target_id,
        "comment": comment,
        "amount": transfer_amount_str,
    }

    mode_label = (
        f"[TEST MODE ${transfer_amount_str}]" if test else f"[${transfer_amount_str}]"
    )
    logger.info(
        f"💸 Executing transfer {mode_label} to '{target_name}' (ID: {target_id})..."
    )

    try:
        response = session.post(BASE_URL, data=transfer_payload, timeout=10)
        response.raise_for_status()
        res_text = response.text

        if "Not logged in" in res_text or "Session expired" in res_text:
            logger.error("❌ Transfer failed: Session expired or invalid.")
            return False

        error_match = re.search(
            r'<div\s+class=["\']content error["\']>\s*"?([^<"\n]+)"?',
            res_text,
            re.IGNORECASE,
        )

        if error_match:
            clean_msg = error_match.group(1).strip()
            logger.error(f"❌ Transfer failed [FSE Error]: {clean_msg}")
            return False

        logger.info(f"✅ Transfer of ${transfer_amount_str} executed successfully!")
        return True
    except Exception as e:
        logger.error(f"❌ Error sending bank transfer request: {e}")
        return False


# API and Login Validation checks
class FSEAPIError(Exception):
    """Raised when FSE API credentials or queries are invalid (non-retryable)."""

    pass


class FSENetworkError(Exception):
    """Raised on transient DNS, timeout, or connection failures (retryable)."""

    pass


def _check_single_key_pair(user_key: str, group_key: str, label: str) -> None:
    if not group_key:
        raise FSEAPIError(
            f"Configuration Error: {label} is missing from environment variables."
        )

    url = (
        f"https://server.fseconomy.net/data"
        f"?userkey={user_key}"
        f"&format=xml"
        f"&query=statistics"
        f"&search=key"
        f"&readaccesskey={group_key}"
    )

    try:
        response = requests.get(url, timeout=10)
        response.raise_for_status()
        root = ET.fromstring(response.text.strip())

        if root.tag == "Error":
            fse_message = root.text.strip() if root.text else "Unknown FSE error"
            raise FSEAPIError(f"Validation failed {label}: {fse_message}")

    except ET.ParseError:
        raise FSEAPIError(f"Received malformed XML response while testing {label}.")
    except requests.RequestException as e:
        # Sanitize URL query params out of the error message so API keys aren't logged in plain text
        raise FSENetworkError(
            f"Network/DNS error while validating {label}: {type(e).__name__}"
        )


def validate_all_credentials(
    user_key: str, group_key_1: str, group_key_2: str, username: str, password: str
) -> bool:
    logger.info("Validating FSE API keys against FSEconomy...")

    if not user_key:
        raise FSEAPIError(
            "Configuration Error: FSE_USER_KEY is missing from environment variables."
        )

    _check_single_key_pair(user_key, group_key_1, "Group 1 Key")
    _check_single_key_pair(user_key, group_key_2, "Group 2 Key")

    logger.info("All API keys validated successfully!")
    logger.info("Attempting to create logged in session...")

    session = requests.Session()
    try:
        if not login_fse_session(session, username, password):
            raise FSEAPIError(
                "Web session login failed: check FSE_USERNAME and FSEPASSWORD."
            )
    finally:
        logout_fse_session(session)

    return True


def test_all_credentials(max_attempts: int = 10, retry_delay: int = 60) -> None:
    for attempt in range(1, max_attempts + 1):
        try:
            validate_all_credentials(
                settings.fse_user_key,
                settings.fsegroup1,
                settings.fsegroup2,
                settings.fse_username,
                settings.fsepassword,
            )
            if attempt > 1:
                logger.info(
                    f"✅ Startup validation succeeded on attempt {attempt}/{max_attempts}."
                )
            return

        except FSEAPIError as err:
            # Permanent config/credential error: alert immediately, don't retry
            msg = f"CRITICAL STARTUP FAILURE (Config/Auth):\n{err}"
            logger.critical(msg)
            embed = reporters.build_system_alert_embed(
                "FSE-Bot Startup Credential Error", str(err)
            )
            notifications.send_alert_embed(embed)
            return

        except FSENetworkError as err:
            logger.warning(
                f"⚠️ Startup network check failed (attempt {attempt}/{max_attempts}): {err}"
            )
            if attempt < max_attempts:
                logger.info(f"Waiting {retry_delay}s before retrying...")
                time.sleep(retry_delay)
            else:
                msg = (
                    f"Startup validation failed after {max_attempts} attempts due to "
                    f"network/DNS errors. Continuing to scheduler..."
                )
                logger.error(f"❌ {msg}")
                embed = reporters.build_system_alert_embed(
                    "FSE-Bot Startup Network Failure", f"{msg}\nLast error: {err}"
                )
                notifications.send_alert_embed(embed)
                return
