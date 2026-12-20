# FSE-FBO-bot

Python bot designed to monitor FSEconomy FBO holdings, fuel inventory, automated fuel and supplies purchasing, monthly operations, and aircraft maintenance costs.

## Features

- **Startup Verification**: Checks that your FSEconomy API keys and login credentials work before starting scheduled tasks, and flags any invalid keys right away.
- **FBO Supply Monitoring**: Warns when FBO supply levels drop below the configured day threshold.
- **Fuel Inventory Checks**: Monitors JetA and Avgas levels against minimum thresholds for FBOs actively selling fuel (fuel price > $1).
- **Automated Bulk Fuel Ordering**: Optional daily bulk fuel ordering that checks for pending deliveries or 24-hour cooldowns and confirms enough funds are available in your FBO account before placing an order.
- **Automated Monthly FBO Supplies**: Runs on the 1st of each month (UTC) to work out how many supplies each FBO needs for the month plus a safety buffer, tops up your FBO account to keep an operational cash reserve, and orders the required supplies automatically when enabled.
- **Monthly Operations & Transfers**: Generates monthly FBO reports and automates configured fund transfers.
- **Aircraft Maintenance Tracking**: Tracks monthly aircraft flight hours and calculates amortized maintenance costs based on hourly rates.
- **Discord Webhooks**: Sends separate notifications for FBO operations and aircraft maintenance checks directly to Discord channels.

## Project Structure

```text
.
├── main.py                   # Main entry point and task scheduler
├── fse_pipeline/             # Core application modules (API, calculations, settings, and Discord alerts)
├── tests/
│   └── test_data/            # Sample CSV datafeeds used when test mode is enabled
├── Dockerfile                # Container image build instructions
├── compose.yaml              # Docker Compose service configuration
└── requirements.txt          # Python runtime dependencies
```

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

# FSE Credentials & API Keys
FSE_USERNAME=""
FSEPASSWORD=""
FSE_USER_KEY=""
FSEGROUP1=""  # Primary FBO Group Access Key
FSEGROUP2=""  # Secondary/Aircraft Group Access Key

# Discord Webhooks
FBOHOOK="[https://discord.com/api/webhooks/YOUR/FBO/HOOK](https://discord.com/api/webhooks/YOUR/FBO/HOOK)"  # Daily FBO alerts, fuel/supply orders & monthly supply reports
MXHOOK="[https://discord.com/api/webhooks/YOUR/MX/HOOK](https://discord.com/api/webhooks/YOUR/MX/HOOK)"    # Monthly MX reports & system alerts

# Transfer Accounts (Numerical FSE Account IDs)
PERSONAL_ACC_ID=""       # Numerical Personal Account ID
FBO_ACC_ID=""            # Numerical FBO Holding Group ID
FBO_ACC_NAME=""          # Display name for FBO Holding Group
AIRCRAFT_ACC_ID=""       # Numerical Aircraft Group ID
AIRCRAFT_ACC_NAME=""     # Display name for Aircraft Group
MAINT_ACC_ID=""          # Numerical Maintenance Group ID
MAINT_ACC_NAME=""        # Display name for Maintenance Group

# Financial Settings
MONTHLY_BUFFER=10000.00           # Must be in xxx.xx format with two decimals
SUPPLIES_MONTHLY_RESERVE=50000.00 # Minimum cash reserve left in FBO account after supply orders

# Overrides & Aircraft Configuration (Python Dictionary Syntax formatted as String)
AIRCRAFT="{'A62-001':700, 'VH-NUO':1000, 'VH-FCZ':115}"
FBO_OVERRIDES="{'YBMA': {'jet': '40ft', 'avgas': '20ft'}}"
```

API keys can be generated on the [FSEconomy Datafeeds page](https://server.fseconomy.net/datafeeds.jsp).

## Docker Compose Example

```yaml
services:
  fse_bot:
    build: .
    container_name: fse-fbo-bot
    restart: unless-stopped
    env_file:
      - .env
```

## Changelog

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
