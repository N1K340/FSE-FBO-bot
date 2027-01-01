# FSE-FBO-bot

Python bot designed to monitor FSEconomy FBO holdings, fuel inventory, automated fuel and supplies purchasing, monthly operations, and aircraft maintenance costs.

## Features

- **Startup Verification**: Checks that your FSEconomy API keys and web login credentials work before starting scheduled tasks. Automatically retries up to 10 times (60 seconds apart) for temporary network or DNS errors, flags invalid credentials immediately, and posts failure alerts to the Maintenance Discord channel.
- **FBO Supply Monitoring**: Warns when FBO supply levels drop below the configured day threshold (default: 5 days).
- **Fuel Inventory Checks**: Monitors JetA and Avgas levels against minimum thresholds for FBOs actively selling fuel (fuel price > $0), with per-FBO tank-size presets (`10ft`, `20ft`, `40ft`) or raw US gallon overrides via `FBO_OVERRIDES`.
- **Automated Bulk Fuel Ordering**: Optional daily bulk fuel ordering (`AUTO_BUY_FUEL=True`) that sizes orders from `FBO_OVERRIDES` tank presets (falling back to global defaults), respects pending deliveries and 24-hour cooldowns, validates 5,000 kg increments (up to 50,000 kg), and tracks available `FSEGROUP1` funds across queued orders before placing each order.
- **Automated Monthly FBO Supplies**: Runs on the 1st of each month (20:00 UTC) to calculate each FBO's supply needs for the UTC month plus a safety buffer (estimated at $6.75/kg), tops up your FBO account to cover orders plus an operational cash reserve whenever the balance is short, and places one-shot supply orders automatically when `AUTO_BUY_SUPPLIES=True`.
- **Monthly Aircraft Lease & Transfers**: Runs on the last day of each month (20:00 UTC) to tally closing-month flight hours, calculate aircraft lease costs, fixed monthly fees, and the configured buffer, and execute bank transfers. Aborts before any transfers and sends a Discord alert if a datafeed fails.
- **Discord Webhooks**: Sends daily FBO alerts, automated fuel order results, and monthly supply reports to `FBOHOOK`, and monthly aircraft maintenance reports plus startup, datafeed, and scheduled-job failure alerts to `MXHOOK`.
- **UTC & Rotating File Logging**: Logs daily monitoring runs and unexpected job errors with UTC timestamps to both container stdout (`docker logs`) and a rotating log file (`fse_bot.log`, 2 MB max per file with 5 backups). Automatically falls back to console-only logging if the log directory isn't writable.
- **Fault-Tolerant Scheduler**: Runs scheduled tasks inside a safe wrapper so an unhandled exception in one job logs a full traceback and posts a Discord alert without stopping the scheduler loop.

## Project Structure

```text
.
├── main.py                  # Main entry point and task scheduler (20:00 UTC)
├── fse_pipeline/
│   ├── __init__.py          # Package version (v3.0.4)
│   ├── analytics.py         # Supply, fuel, lease, and balance calculations
│   ├── config.py            # Environment settings and tank override definitions
│   ├── fse_api.py           # FSEconomy datafeeds, web sessions, orders, and transfers
│   ├── logger.py            # UTC console and rotating file logging setup
│   ├── notifications.py     # Discord webhook delivery helpers
│   └── reporters.py         # Discord embed builders for reports and alerts
├── tests/
│   └── test_data/           # Sample CSV datafeeds used when TEST_MODE is enabled
├── Dockerfile               # Container image build instructions
├── compose.yaml             # Docker Compose service configuration
├── requirements.txt         # Python runtime dependencies
└── LICENSE                  # Project license
```

## Schedule (UTC)

All scheduled tasks trigger at **20:00 UTC**:

- **Daily**: `daily_fbo_check` (supply/fuel warnings and optional bulk fuel auto-buy)
- **1st of each month**: `run_fbo_supplies_monthly` (monthly supply plan, account top-up if short, and optional supply purchases)
- **Last day of each month**: `run_mx_monthly` (aircraft lease calculation, obligations check, and bank transfers)

## Setup and Deployment

This application is designed to run in a Docker container (e.g., via Docker Compose or Dockge).

### Environment Variables

Set the following variables in your `.env` file or container environment:

```bash
# ==========================================
# FSE-FBO-Bot Environment Configuration
# ==========================================

# Execution Mode & Automation Toggles
TEST_MODE=False
AUTO_BUY_FUEL=False
AUTO_BUY_SUPPLIES=False

# Bulk Fuel Order Defaults (kg, must be 5,000 kg increments up to 50,000)
DEFAULT_AVGAS_ORDER_KG=5000
DEFAULT_JET_ORDER_KG=10000

# Logging (Optional)
LOG_DIR="logs" # Directory for rotating fse_bot.log files

# FSE Credentials & API Keys
FSE_USERNAME=""
FSEPASSWORD=""
FSE_USER_KEY=""
FSEGROUP1="" # Primary FBO Group Access Key
FSEGROUP2="" # Secondary/Aircraft Group Access Key

# Discord Webhooks
FBOHOOK="[https://discord.com/api/webhooks/YOUR/FBO/HOOK](https://discord.com/api/webhooks/YOUR/FBO/HOOK)" # Daily FBO alerts, fuel/supply orders & monthly supply reports
MXHOOK="[https://discord.com/api/webhooks/YOUR/MX/HOOK](https://discord.com/api/webhooks/YOUR/MX/HOOK)" # Monthly MX reports & system alerts

# Transfer Accounts (Numerical FSE Account IDs)
PERSONAL_ACC_ID="" # Numerical Personal Account ID
FBO_ACC_ID="" # Numerical FBO Holding Group ID
FBO_ACC_NAME="" # Display name for FBO Holding Group
AIRCRAFT_ACC_ID="" # Numerical Aircraft Group ID
AIRCRAFT_ACC_NAME="" # Display name for Aircraft Group
MAINT_ACC_ID="" # Numerical Maintenance Group ID
MAINT_ACC_NAME="" # Display name for Maintenance Group

# Financial Settings
MONTHLY_BUFFER=10000.00 # Must be in xxx.xx format with two decimals
SUPPLIES_MONTHLY_RESERVE=50000.00 # Minimum cash reserve left in FBO account after supply orders

# Overrides & Aircraft Configuration (JSON or Python Dictionary Syntax as String)
AIRCRAFT="{'A62-001':700, 'VH-NUO':1000, 'VH-FCZ':115}"
FBO_OVERRIDES="{'YBMA': {'jet': '40ft', 'avgas': '20ft'}}"
```

API keys can be generated on the [FSEconomy Datafeeds page](https://server.fseconomy.net/datafeeds.jsp).

### Tank Size Presets (`FBO_OVERRIDES`)

Passing a tank size string in `FBO_OVERRIDES` configures both the low-fuel trigger threshold and the matching bulk order size:

| Preset | Trigger Threshold | Bulk Order Size |
| --- | --- | --- |
| `10ft` | `< 1,770 USG` | `5,000 kg` |
| `20ft` | `< 5,580 USG` | `10,000 kg` |
| `40ft` | `< 9,300 USG` | `15,000 kg` |

You can also pass a raw integer (in US gallons) to override only the trigger threshold; bulk order quantities will then fall back to `DEFAULT_JET_ORDER_KG` / `DEFAULT_AVGAS_ORDER_KG`.

### Test Mode Behavior

When `TEST_MODE=True`, the bot runs all three jobs once on startup using sample CSVs from `tests/test_data/` instead of starting the scheduler loop. Note that it still queries the live `FSEGROUP1` balance (read-only), executes bulk fuel and monthly supply orders as dry runs (no purchases), and **sends `$1.00` test bank transfers** if a transfer is required.

## Docker Compose Example

```yaml
services:
  fse_bot:
    build: .
    container_name: fse-fbo-bot
    restart: unless-stopped
    env_file:
      - .env
    # Optional: persist rotating log files (adjust container path to match Dockerfile WORKDIR)
    # volumes:
    #   - ./logs:/app/logs
```

## Changelog

### [3.0.4] - 2027-01-01

#### Added
- UTC-timestamped console output and rotating log files (`logs/fse_bot.log`, configurable via `LOG_DIR`) so past runs and issues are easier to review.
- Airport ICAO codes and US gallon amounts alongside kg in the daily Discord fuel report, matching the FSEconomy FBO Management view at a glance.

#### Changed
- Lowered bulk fuel reorder thresholds (`10ft`: 1,090 gal, `20ft`: 3,720 gal, `40ft`: 6,700 gal) to reduce unnecessary orders on borderline tanks and keep 5,000 kg top-ups within safe `10ft` tank capacity.
- Updated the daily Discord fuel report headings from "Orders Needed" to "Below Threshold" so they read cleanly alongside automated order results.
- Replaced remaining console print() calls across the bot with structured timestamped logging (with severity levels) routed to both stdout and logs/fse_bot.log.

#### Fixed
- Removed duplicate airport lookup messages from the console output during daily FBO checks.
- Updated the documentation to accurately note that fuel monitoring applies to any FBO with a pump price above $0 (previously listed as $1).


### [3.0.3] - 2026-12-20

#### Added
- Optional automated daily bulk fuel ordering that respects pending deliveries and 24-hour cooldowns, uses configurable default order sizes, and checks available account funds before placing an order.
- Automated monthly FBO supplies pipeline running on the 1st of each month (UTC) to calculate each FBO's supply needs for the month plus a safety buffer, top up the FBO account to maintain a minimum cash reserve, and place orders automatically when enabled (#25).
- Dedicated Discord reporting for automated fuel orders and monthly FBO supply summaries.

#### Removed
- Cleaned up legacy pre-v3.0 files, unused project metadata, and leftover code no longer needed by the bot (#20).

### [3.0.2] - 2026-12-05

#### Added
- Automatic startup retry logic (up to 10 attempts, 60 seconds apart) so the bot gracefully waits if the container boots before network or DNS services are ready, while still flagging invalid API keys or login credentials immediately.
- Discord alerts to the Maintenance channel if startup validation checks fail.

#### Changed
- Aligned the month-end run (at 20:00 UTC) to tally flight hours for the closing month so cash reserves are settled ahead of FSEconomy's 23:00 UTC monthly fee cycle.
- Removed hourly heartbeat messages from the terminal logs for cleaner console output, keeping only the initial startup confirmation.

#### Fixed
- Resolved an issue that prevented automated monthly aircraft lease calculations and cash transfers from triggering on the final day of the UTC month (Closes #19).
- Prevented API keys from being printed in console logs during network connection errors.

### [3.0.1] - 2026-11-10

#### Fixed
- Adjusted the monthly maintenance schedule check to run on the final day of the month in UTC, resolving time zone offset drift during local morning execution (Closes #16).

### [3.0.0] - 2026-10-02

#### Added
- Pre-flight credential validation on startup to verify the User Key and Group Keys against FSEconomy before starting scheduled tasks.
- Aggregated startup error reporting to flag all invalid API keys at once.
- Automated monthly FBO operations reporting and fund transfers.
- Detailed descriptions and breakdown metrics in monthly aircraft reports.

#### Changed
- Reorganized the internal application structure into dedicated modules for easier maintenance and reliability.
- Added pre-processing checks to catch FSEconomy API error messages before parsing flight and FBO data.
- Streamlined dependencies for lighter, faster Docker container builds.

#### Fixed
- Resolved application crashes caused by unexpected or malformed error responses from the FSEconomy server.
- Prevented background schedule loop failures during temporary DNS or network connection drops.

### [2.0.0] - 2024-08-14

#### Changed
- Combined FBO monitoring and monthly maintenance tracking into a single unified application.
- Restructured the application for containerized Docker deployment.

### [1.1.0]

#### Changed
- Switched notification delivery to direct Discord webhooks.

### [1.0.0]

#### Added
- Initial release.
