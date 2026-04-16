import os
import time
import asyncio
import logging
import aiohttp
import discord
from discord import app_commands, ui

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("discord_bot")

DISCORD_TOKEN = os.environ.get("DISCORD_TOKEN")
HUB_URL = os.environ.get("HUB_URL", "http://localhost:8000")

SERVER_INVITE = os.environ.get("SERVER_INVITE", "https://discord.gg/example")
BOT_INVITE = os.environ.get("BOT_INVITE", "https://discord.com/oauth2/authorize?client_id=0")
WEBSITE_URL = os.environ.get("WEBSITE_URL", "https://example.com")

GREEN = 0x2ECC71
RED = 0xE74C3C
BLUE = 0x3498DB

START_TIME = time.time()
bypass_count_local = 0


class BotClient(discord.Client):
    def __init__(self):
        intents = discord.Intents.default()
        super().__init__(intents=intents)
        self.tree = app_commands.CommandTree(self)
        self.http_session: aiohttp.ClientSession | None = None

    async def setup_hook(self):
        self.http_session = aiohttp.ClientSession(
            timeout=aiohttp.ClientTimeout(total=35)
        )
        logger.info("Syncing slash commands globally...")
        await self.tree.sync()
        logger.info("Slash commands synced.")

    async def close(self):
        if self.http_session and not self.http_session.closed:
            await self.http_session.close()
        await super().close()


bot = BotClient()


def _uptime_str() -> str:
    elapsed = int(time.time() - START_TIME)
    hours, rem = divmod(elapsed, 3600)
    minutes, seconds = divmod(rem, 60)
    return f"{hours}h {minutes}m {seconds}s"


class BypassResultView(ui.View):
    def __init__(self, result_url: str | None):
        super().__init__(timeout=None)
        result_label = "📋 Result"
        result_btn = ui.Button(
            label=result_label,
            style=discord.ButtonStyle.secondary,
            disabled=True,
        )
        self.add_item(result_btn)
        self.add_item(ui.Button(
            label="🌐 Server",
            style=discord.ButtonStyle.link,
            url=SERVER_INVITE,
        ))
        self.add_item(ui.Button(
            label="🤖 Bot",
            style=discord.ButtonStyle.link,
            url=BOT_INVITE,
        ))
        self.add_item(ui.Button(
            label="💻 Website",
            style=discord.ButtonStyle.link,
            url=WEBSITE_URL,
        ))


def _build_bypass_success_embed(
    result: str,
    link_type: str,
    api_used: str,
    elapsed: float,
    user: discord.User | discord.Member,
) -> discord.Embed:
    embed = discord.Embed(color=GREEN)
    embed.set_author(
        name="✅ Bypass Success",
        icon_url="https://cdn.discordapp.com/emojis/1001234567890123456.png",
    )
    embed.add_field(name="Bypassed Link", value=f"```\n{result[:950]}\n```", inline=False)
    embed.add_field(name="Type", value=link_type.replace("_", " ").title(), inline=True)
    embed.add_field(name="API Node", value=api_used or "Unknown", inline=True)
    embed.set_footer(text=f"Requested by {user.display_name} • ⏱️ {elapsed:.2f}s")
    return embed


def _build_bypass_fail_embed(
    error: str,
    elapsed: float,
    user: discord.User | discord.Member,
) -> discord.Embed:
    embed = discord.Embed(color=RED)
    embed.set_author(name="❌ Bypass Failed")
    embed.add_field(name="Error", value=error or "Unknown error", inline=False)
    embed.set_footer(text=f"Requested by {user.display_name} • ⏱️ {elapsed:.2f}s")
    return embed


async def _call_hub_bypass(url: str) -> dict:
    if bot.http_session is None or bot.http_session.closed:
        bot.http_session = aiohttp.ClientSession(
            timeout=aiohttp.ClientTimeout(total=35)
        )
    try:
        async with bot.http_session.post(
            f"{HUB_URL}/bypass",
            json={"url": url},
            headers={"Content-Type": "application/json"},
        ) as resp:
            if resp.status == 200:
                return await resp.json()
            text = await resp.text()
            logger.warning("Hub returned %d: %s", resp.status, text[:200])
            return {"success": False, "error": f"Hub error {resp.status}", "elapsed": 0}
    except aiohttp.ClientError as exc:
        logger.error("Hub connection error: %s", exc)
        return {"success": False, "error": "Could not reach bypass hub.", "elapsed": 0}
    except Exception as exc:
        logger.exception("Unexpected hub error: %s", exc)
        return {"success": False, "error": str(exc), "elapsed": 0}


@bot.tree.command(name="bypass", description="Bypass an ad-link or locked link instantly.")
@app_commands.describe(link="The URL to bypass")
async def bypass_cmd(interaction: discord.Interaction, link: str):
    global bypass_count_local
    await interaction.response.defer(thinking=True)
    t0 = time.perf_counter()

    result_data = await _call_hub_bypass(link)

    elapsed = round(time.perf_counter() - t0, 2)
    if not result_data.get("elapsed"):
        result_data["elapsed"] = elapsed

    user = interaction.user
    if result_data.get("success"):
        bypass_count_local += 1
        embed = _build_bypass_success_embed(
            result=result_data["result"],
            link_type=result_data.get("link_type", "unknown"),
            api_used=result_data.get("api_used", "Unknown"),
            elapsed=result_data["elapsed"],
            user=user,
        )
        view = BypassResultView(result_url=result_data["result"])
        await interaction.followup.send(embed=embed, view=view)
    else:
        embed = _build_bypass_fail_embed(
            error=result_data.get("error", "Unknown error"),
            elapsed=elapsed,
            user=user,
        )
        await interaction.followup.send(embed=embed)


@bot.tree.command(name="stats", description="Show bot statistics and API node status.")
async def stats_cmd(interaction: discord.Interaction):
    await interaction.response.defer(thinking=True)

    hub_stats = {}
    hub_ok = False
    try:
        if bot.http_session and not bot.http_session.closed:
            async with bot.http_session.get(
                f"{HUB_URL}/stats",
                timeout=aiohttp.ClientTimeout(total=5),
            ) as resp:
                if resp.status == 200:
                    hub_stats = await resp.json()
                    hub_ok = True
    except Exception:
        pass

    embed = discord.Embed(title="📊 Bot Statistics", color=BLUE)
    embed.add_field(name="⏱️ Uptime", value=_uptime_str(), inline=True)
    embed.add_field(name="🔁 Bypasses (session)", value=str(bypass_count_local), inline=True)

    if hub_ok:
        embed.add_field(
            name="🌐 Hub Uptime",
            value=f"{int(hub_stats.get('uptime_seconds', 0))}s",
            inline=True,
        )
        embed.add_field(
            name="🔁 Bypasses (hub total)",
            value=str(hub_stats.get("bypasses_total", "N/A")),
            inline=True,
        )
        embed.add_field(
            name="📦 Queue Depth",
            value=str(hub_stats.get("queue_depth", 0)),
            inline=True,
        )
        embed.add_field(name="🌍 API Nodes", value="✅ Online", inline=True)
    else:
        embed.add_field(name="🌍 Hub Status", value="❌ Offline", inline=True)

    embed.set_footer(text="Bypass Hub | Render.com Deployment")
    await interaction.followup.send(embed=embed)


@bot.tree.command(name="services", description="List all supported bypass domains.")
async def services_cmd(interaction: discord.Interaction):
    await interaction.response.defer(thinking=True)

    services_list = [
        ("🔗 Linkvertise / Ad-Links (60+)", [
            "linkvertise.com", "link-to.net", "exe.io", "oke.io",
            "fc.lc", "sub2unlock.com", "sub2get.com", "sub4unlock.com",
            "shrinkme.io", "shrink.pe", "adf.ly", "bc.vc",
            "bit.ly", "tinyurl.com", "cutt.ly", "mgnet.me",
            "gplinks.co", "gplinks.in", "clk.ink", "adfoc.us",
            "+ 40 more ad-link domains...",
        ]),
        ("⚡ PlatoBoost / Delta", [
            "platoboost.com", "delta.rip", "deltax.cc",
            "getdelta.co", "deltaroblox.com", "deltaexecutor.cc",
        ]),
        ("💧 LootLabs / Hydrogen", [
            "lootlabs.gg", "loot.link", "hydrogen.sh",
            "hydrogenexploit.com", "gethydrogen.org",
        ]),
        ("📋 Paste Sites", [
            "pastebin.com", "paste-drop.com", "paster.so",
            "rentry.co", "pastehere.xyz", "paste.ee", "hastebin.com",
        ]),
        ("🔷 Valyse Services", [
            "valyse.gg", "valyse.best",
        ]),
    ]

    embed = discord.Embed(
        title="🛰️ Supported Services & Domains",
        description="Over **100+ domains** supported across all major bypass APIs.",
        color=GREEN,
    )
    for category, domains in services_list:
        embed.add_field(
            name=category,
            value="\n".join(f"• `{d}`" for d in domains),
            inline=False,
        )
    embed.set_footer(text="Use /bypass [link] to instantly bypass any supported link.")
    await interaction.followup.send(embed=embed)


@bot.tree.command(name="ping", description="Check latency between Discord, Render, and the Bypass Hub.")
async def ping_cmd(interaction: discord.Interaction):
    await interaction.response.defer(thinking=True)

    gateway_latency = round(bot.latency * 1000, 2)

    hub_latency = None
    hub_status = "❌ Offline"
    t0 = time.perf_counter()
    try:
        if bot.http_session and not bot.http_session.closed:
            async with bot.http_session.get(
                f"{HUB_URL}/health",
                timeout=aiohttp.ClientTimeout(total=5),
            ) as resp:
                if resp.status == 200:
                    hub_latency = round((time.perf_counter() - t0) * 1000, 2)
                    hub_status = "✅ Online"
    except Exception:
        pass

    embed = discord.Embed(title="🏓 Latency Check", color=GREEN)
    embed.add_field(
        name="🤖 Discord Gateway",
        value=f"`{gateway_latency} ms`",
        inline=True,
    )
    embed.add_field(
        name="⚙️ Bypass Hub",
        value=f"`{hub_latency} ms`" if hub_latency else f"{hub_status}",
        inline=True,
    )
    embed.add_field(
        name="🌐 Render Node",
        value="✅ Active",
        inline=True,
    )
    embed.set_footer(text="All latencies measured from the bot's Render.com instance.")
    await interaction.followup.send(embed=embed)


@bot.event
async def on_ready():
    logger.info("Logged in as %s (ID: %s)", bot.user, bot.user.id)
    await bot.change_presence(
        activity=discord.Activity(
            type=discord.ActivityType.watching,
            name="/bypass | Bypassing links 24/7",
        )
    )


if __name__ == "__main__":
    if not DISCORD_TOKEN:
        raise RuntimeError(
            "DISCORD_TOKEN environment variable is not set. "
            "Add it to your Render environment variables."
        )
    bot.run(DISCORD_TOKEN, log_level=logging.INFO)
