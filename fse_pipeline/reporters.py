# fse_pipeline/reporters.py
# fse_pipeline/reporters.py
from dataclasses import dataclass, field
import pandas as pd


@dataclass
class EmbedField:
    name: str
    value: str
    inline: bool = False


@dataclass
class Embed:
    title: str = ""
    color: int = 0
    description: str | None = None
    fields: list[EmbedField] = field(default_factory=list)

    def add_field(self, name: str, value: str, inline: bool = True) -> "Embed":
        self.fields.append(EmbedField(name=name, value=value, inline=inline))
        return self

    def to_dict(self) -> dict:
        payload: dict = {"title": self.title, "color": self.color}
        if self.description is not None:
            payload["description"] = self.description
        if self.fields:
            payload["fields"] = [
                {"name": f.name, "value": f.value, "inline": f.inline}
                for f in self.fields
            ]
        return payload


def build_combined_fbo_embed(
    supplies_df: pd.DataFrame,
    jeta_df: pd.DataFrame,
    avgas_df: pd.DataFrame,
    test: bool = False,
    fuel_actions: list[dict] | None = None,
) -> Embed:
    """Compiles all FBO checks into a single clean, readable Discord embed."""
    title_prefix = "🧪 [TEST MODE] " if test else ""

    embed = Embed(
        title=f"{title_prefix}✈️ FSE FBO Daily Report", color=0x3498DB  # Blue
    )

    # 1. Supplies Field
    if supplies_df.empty:
        embed.add_field(
            name="⚠️ Low Supplies Warning",
            value="✅ All airports have healthy supplies.",
            inline=False,
        )
    else:
        lines = []
        for _, row in supplies_df.iterrows():
            lines.append(
                f"• **{row['Airport']} ({row['Icao']})**: {row['SuppliedDays']} days remaining"
            )
        embed.add_field(
            name="⚠️ Low Supplies Warning", value="\n".join(lines), inline=False
        )

    # 2. Jet-A Field
    if not jeta_df.empty:
        lines = []
        for _, row in jeta_df.iterrows():
            lines.append(
                f"• **{row['Airport']} ({row['Icao']})**: "
                f"{row['FuelJetA']:,.0f} kg ({row['FuelJetAGal']:,.0f} gal) remaining"
            )
        embed.add_field(
            name="⛽ Jet-A Below Threshold", value="\n".join(lines), inline=False
        )

    # 3. Avgas Field
    if not avgas_df.empty:
        lines = []
        for _, row in avgas_df.iterrows():
            lines.append(
                f"• **{row['Airport']} ({row['Icao']})**: "
                f"{row['Fuel100LL']:,.0f} kg ({row['Fuel100LLGal']:,.0f} gal) remaining"
            )
        embed.add_field(
            name="⛽ Avgas Below Threshold", value="\n".join(lines), inline=False
        )

    # 4. Automated Fuel Actions (only shown when AUTO_BUY_FUEL is enabled)
    if fuel_actions:
        icons = {"ordered": "✅", "skipped": "⏭️", "dry_run": "🧪", "failed": "❌"}
        lines = [
            f"{icons.get(a['status'], 'ℹ️')} **{a['icao']}**: {a['message']}"
            for a in fuel_actions
        ]
        embed.add_field(
            name="🤖 Automated Fuel Orders", value="\n".join(lines), inline=False
        )

    return embed


def build_monthly_supplies_embed(
    plan: dict,
    available_cash: float,
    transfer_status: str,
    transfer_notes: str,
    supply_actions: list[dict],
    test: bool = False,
) -> Embed:
    """Builds a Discord embed detailing monthly FBO supplies calculations, funding, and orders."""
    has_failure = transfer_status == "Failed" or any(
        a["status"] == "failed" for a in supply_actions
    )
    color = 0xE74C3C if has_failure else 0x2ECC71
    title_prefix = "🧪 [TEST MODE] " if test else ""

    embed = Embed(
        title=f"{title_prefix}📦 Monthly FBO Supplies Report ({plan['month_label']})",
        color=color,
    )

    if not plan["orders"]:
        embed.description = (
            f"All FBOs already have sufficient supplies for "
            f"{plan['days_in_month']} days + {plan['buffer_days']} buffer days."
        )
        return embed

    req_lines = [
        f"• **{item['icao']}**: have {item['current_kg']:,} kg / need {item['required_kg']:,} kg "
        f"→ order **{item['order_kg']:,} kg** (${item['estimated_cost']:,.2f})"
        for item in plan["orders"]
    ]
    embed.add_field(
        name=f"Step 1: Supply Requirements ({plan['days_in_month']}d + {plan['buffer_days']}d buffer)",
        value="\n".join(req_lines),
        inline=False,
    )

    status_symbol = "✅" if transfer_status in ("Success", "Not Required") else "❌"
    funding_text = (
        f"• **Estimated Order Total**: ${plan['total_order_cost']:,.2f}\n"
        f"• **Operational Reserve**: ${plan['reserve_amount']:,.2f}\n"
        f"• **Total Required Funds**: **${plan['total_required_funds']:,.2f}**\n"
        f"• **FBO Account Balance**: ${available_cash:,.2f}\n"
        f"• **Transfer Status**: {status_symbol} {transfer_status}\n"
    )
    if transfer_notes:
        funding_text += f"• **Details**: {transfer_notes}"

    embed.add_field(
        name="Step 2: Funding & Auto-Transfer",
        value=funding_text,
        inline=False,
    )

    icons = {"ordered": "✅", "skipped": "⏭️", "dry_run": "🧪", "failed": "❌"}
    action_lines = [
        f"{icons.get(a['status'], 'ℹ️')} **{a['icao']}**: {a['message']}"
        for a in supply_actions
    ]
    embed.add_field(
        name="Step 3: Supply Orders",
        value="\n".join(action_lines) if action_lines else "No orders executed.",
        inline=False,
    )

    return embed


def build_monthly_mx_embed(
    aircraft_summary: list[dict],
    month: str,
    year: str,
    monthly_aircraft_cost: float = 0.0,
    buffer_cost: float = 0.0,
    account_b_balance: float = 0.0,
    transfer_status: str = "Success",
    transfer_notes: str = "",
    test: bool = False,
) -> Embed:
    """Builds a rich Discord embed detailing monthly lease usage, obligations, and cash transfers."""
    total_lease_cost = sum(item["cost"] for item in aircraft_summary)
    total_obligations = total_lease_cost + monthly_aircraft_cost + buffer_cost

    color = 0x2ECC71 if transfer_status == "Success" else 0xE74C3C  # Green or Red
    title_prefix = "🧪 [TEST MODE] " if test else ""

    embed = Embed(
        title=f"{title_prefix}📋 Monthly Aircraft Lease & Financial Report ({month}/{year})",
        color=color,
    )

    if not aircraft_summary:
        embed.description = "No aircraft active or logged for this period."
    else:
        lines = [
            f"• **{item['rego']}**: {item['hours']} hrs @ ${item['rate']}/hr = **${item['cost']:,.2f}**"
            for item in aircraft_summary
        ]
        embed.add_field(
            name="Step 1: Aircraft Usage Lease Costs",
            value="\n".join(lines),
            inline=False,
        )

    obligations_text = (
        f"• **Usage Lease Costs**: ${total_lease_cost:,.2f}\n"
        f"• **Aircraft Monthly Fees**: ${monthly_aircraft_cost:,.2f}\n"
        f"• **Buffer Amount**: ${buffer_cost:,.2f}\n"
        f"• **Total Required Obligations**: **${total_obligations:,.2f}**"
    )
    embed.add_field(
        name="Step 2: Monthly Financial Obligations",
        value=obligations_text,
        inline=False,
    )

    status_symbol = "✅" if transfer_status == "Success" else "❌"
    transfer_text = (
        f"• **Account B Cash Balance**: ${account_b_balance:,.2f}\n"
        f"• **Transfer Status**: {status_symbol} {transfer_status}\n"
    )
    if transfer_notes:
        transfer_text += f"• **Details**: {transfer_notes}"

    embed.add_field(
        name="Step 3: Account Balance & Transfer Status",
        value=transfer_text,
        inline=False,
    )

    return embed


def build_system_alert_embed(
    title: str, error_message: str, test: bool = False
) -> Embed:
    """Builds a red Discord alert embed for critical bot or startup errors."""
    title_prefix = "🧪 [TEST MODE] " if test else ""
    embed = Embed(
        title=f"{title_prefix}🚨 {title}",
        description=f"```{error_message[:3900]}```",
        color=0xE74C3C,  # Red
    )
    return embed
