# FSE-FBO-bot

Python bot designed to monitor FSEconomy FBO holdings, fuel inventory, automated monthly operations, and aircraft maintenance costs.

## Features

- **Startup API Validation**: Validates User Key and Group Keys against FSE Economy XML endpoints before entering execution loop. Aggregates and logs any failed keys on startup.
- **FBO Supply Monitoring**: Warns when FBO supply inventory falls below specified day threshold.
- **Fuel Inventory Checks**: Monitors JetA and Avgas levels against minimum thresholds for FBOs actively selling fuel (fuel price > $1).
- **Monthly Operations & Transfers**: Generates monthly FBO reports and automates configured fund transfers.
- **Aircraft Maintenance Tracking**: Tracks monthly aircraft flight hours and calculates amortized maintenance costs based on hourly rates.
- **Discord Webhooks**: Sends separate notifications for FBO operations and aircraft maintenance checks directly to Discord channels.

## Project Structure

```text
.
├── main.py                   # Entry point, task scheduler, and month-end transfer orchestration
├── fse_pipeline/
│   ├── __init__.py           # Package version metadata
│   ├── analytics.py          # FBO threshold evaluations, flight hour calculations, and fee logic
│   ├── config.py             # Pydantic settings and environment variable validation
│   ├── fse_api.py            # FSEconomy datafeed queries, startup validation, and web bank transfers
│   ├── notifications.py      # Discord webhook delivery helpers
│   └── reporters.py          # Discord embed builders for FBO, maintenance, and system alert reports
├── tests/
│   └── test_data/            # Sample CSV datafeeds used when TEST_MODE=True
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

# Execution Mode
TEST_MODE=False

# FSE Credentials & API Keys
FSE_USERNAME=""
FSEPASSWORD=""
FSE_USER_KEY=""
FSEGROUP1=""  # Primary FBO Group Access Key
FSEGROUP2=""  # Secondary/Aircraft Group Access Key

# Discord Webhooks
FBOHOOK="https://discord.com/api/webhooks/YOUR/FBO/HOOK"  # Daily FBO supply & fuel alerts
MXHOOK="https://discord.com/api/webhooks/YOUR/MX/HOOK"    # Monthly MX reports & system alerts

# Transfer Accounts (Numerical FSE Account IDs)
PERSONAL_ACC_ID=""       # Numerical Personal Account ID
AIRCRAFT_ACC_ID=""       # Numerical Aircraft Group ID
AIRCRAFT_ACC_NAME=""     # Display name for Aircraft Group
MAINT_ACC_ID=""          # Numerical Maintenance Group ID
MAINT_ACC_NAME=""        # Display name for Maintenance Group

# Financial Settings
MONTHLY_BUFFER=10000.00  # Must be in xxx.xx format with two decimals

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
