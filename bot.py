import asyncio
import logging
import os
from typing import Optional

import discord
from discord import app_commands
from discord.ui import View, button, Button
from dotenv import load_dotenv

from llm_client import LLMResponse, generate_snippet
from dynamic_exec import run_snippet
from risk import assess_risk


load_dotenv()

# Logging: console + file
logger = logging.getLogger("nldi-bot")
logger.setLevel(logging.INFO)
if not logger.handlers:
    ch = logging.StreamHandler()
    ch.setLevel(logging.INFO)
    ch.setFormatter(logging.Formatter("[%(asctime)s] %(levelname)s: %(message)s"))
    logger.addHandler(ch)

    os.makedirs("logs", exist_ok=True)
    fh = logging.FileHandler("logs/bot.log", encoding="utf-8")
    fh.setLevel(logging.INFO)
    fh.setFormatter(logging.Formatter("[%(asctime)s] %(levelname)s: %(message)s"))
    logger.addHandler(fh)


INTENTS = discord.Intents.default()
INTENTS.guilds = True
INTENTS.members = True
INTENTS.messages = True
INTENTS.message_content = True
INTENTS.reactions = True


class Bot(discord.Client):
    def __init__(self) -> None:
        super().__init__(intents=INTENTS)
        self.tree = app_commands.CommandTree(self)

    async def setup_hook(self) -> None:
        await self.tree.sync()
        logger.info("Slash commands synced ✨")


bot = Bot()


async def build_context_hint(interaction: discord.Interaction) -> str:
    parts: list[str] = []
    guild = interaction.guild
    channel = interaction.channel

    if guild is not None:
        parts.append(f"guild={guild.name} (id={guild.id})")
        # Provide a short role list to help LLM map names
        try:
            roles = sorted(guild.roles, key=lambda r: r.position, reverse=True)
            role_names = ", ".join([f"{r.name}:{r.id}" for r in roles[:10]])
            parts.append(f"roles(top10)=[{role_names}]")
        except Exception:  # noqa: BLE001
            pass

    if isinstance(channel, discord.abc.GuildChannel):
        parts.append(f"channel={channel.name} (id={channel.id})")

    # Include up to 2 recent messages for reference (no attachments bodies to keep small)
    try:
        msgs = []
        async for m in channel.history(limit=2):  # type: ignore[attr-defined]
            preview = m.content.replace("\n", " ")
            preview = preview[:200]
            msgs.append(f"msg:{m.id} by {getattr(m.author, 'display_name', m.author)} -> {preview}")
        if msgs:
            parts.append("recent=[" + " | ".join(msgs) + "]")
    except Exception:  # noqa: BLE001
        pass

    return " | ".join(parts)


def _can_post_in_channel(channel: discord.abc.GuildChannel, me: discord.Member) -> bool:
    perms = channel.permissions_for(me)
    if isinstance(channel, discord.Thread):
        return bool(perms.view_channel and perms.send_messages_in_threads)
    return bool(perms.view_channel and perms.send_messages)


async def _ensure_thread_join(channel: discord.abc.GuildChannel):
    if isinstance(channel, discord.Thread):
        try:
            if not channel.me:  # type: ignore[attr-defined]
                await channel.join()
        except Exception:  # noqa: BLE001
            try:
                await channel.join()
            except Exception:  # noqa: BLE001
                pass


class ConfirmView(View):
    def __init__(self, *, timeout: Optional[float] = 60.0):
        super().__init__(timeout=timeout)
        self.value: Optional[bool] = None

    @button(label="Confirm", style=discord.ButtonStyle.danger)
    async def confirm(self, interaction: discord.Interaction, _: Button):  # type: ignore[override]
        self.value = True
        for child in self.children:
            if isinstance(child, Button):
                child.disabled = True
        await interaction.response.edit_message(content="Confirmed. Running...", view=self)
        self.stop()

    @button(label="Cancel", style=discord.ButtonStyle.secondary)
    async def cancel(self, interaction: discord.Interaction, _: Button):  # type: ignore[override]
        self.value = False
        for child in self.children:
            if isinstance(child, Button):
                child.disabled = True
        await interaction.response.edit_message(content="Cancelled.", view=self)
        self.stop()


ALLOWED_USER_ID = 564497788755509271


@bot.tree.command(name="discord", description="Describe what you want the bot to do")
@app_commands.describe(instruction="A natural language instruction, e.g. 'kick users without reaction'")
async def discord_command(interaction: discord.Interaction, instruction: str):
    # Authorization check before any response/defer
    if interaction.user.id != ALLOWED_USER_ID:
        logger.warning("Unauthorized /discord attempt by %s (%s)", interaction.user, interaction.user.id)
        try:
            await interaction.response.send_message("❌ Not authorized.", ephemeral=True)
        except Exception:  # noqa: BLE001
            pass
        return

    await interaction.response.defer(ephemeral=True, thinking=True)

    # Create per-request log directory
    req_id = f"{interaction.id}"
    req_dir = os.path.join("logs", req_id)
    try:
        os.makedirs(req_dir, exist_ok=True)
    except Exception:  # noqa: BLE001
        pass

    # Build concise context for the LLM
    context_hint = await build_context_hint(interaction)
    logger.info("Instruction: %s", instruction)

    try:
        llm: LLMResponse = await generate_snippet(instruction, context_hint, request_dir=req_dir)
    except Exception as exc:  # noqa: BLE001
        logger.error("❌ LLM error: %s", exc)
        try:
            await interaction.edit_original_response(content="❌ Failed to contact LLM. Please try again later.")
        except Exception:
            pass
        return

    # Persist generated method for this request
    try:
        with open(os.path.join(req_dir, "method.py"), "w", encoding="utf-8") as f:
            f.write(llm.code or "")
    except Exception as exc:  # noqa: BLE001
        logger.error("❌ Failed writing method.py: %s", exc)

    requires_llm = bool(getattr(llm, "requires_confirmation", False))
    requires_heur, summary, hits = assess_risk(llm.plan, llm.code)
    requires = requires_llm or requires_heur

    if requires:
        view = ConfirmView(timeout=120.0)  # Increased timeout for complex operations
        plan_text = llm.plan or "No plan provided."
        risk_text = llm.risk or summary
        await interaction.edit_original_response(
            content=(
                "⚠️ **This action may be risky** ⚠️\n\n"
                f"📋 **Plan:** {plan_text}\n"
                f"⚡ **Risk:** {risk_text}\n"
                f"🔍 **Keywords:** {', '.join(hits) if hits else 'n/a'}\n\n"
                "Click **Confirm** to proceed or **Cancel** to abort.\n"
                "⏰ This dialog will timeout after 2 minutes."
            ),
            view=view,
        )
        timeout = await view.wait()
        if timeout:
            logger.info("Confirmation dialog timed out for interaction %s", interaction.id)
            try:
                await interaction.edit_original_response(
                    content="⏰ **Confirmation timed out** - operation cancelled for safety.",
                    view=None
                )
            except Exception:
                pass
            return
        if not view.value:
            logger.info("User cancelled risky operation for interaction %s", interaction.id)
            try:
                await interaction.edit_original_response(
                    content="❌ **Operation cancelled** by user.",
                    view=None
                )
            except Exception:
                pass
            return

    # Clear ephemeral status and indicate execution started
    try:
        await interaction.edit_original_response(content="Running...", view=None)
    except Exception:
        pass

    # Execute snippet in sandbox
    result = await run_snippet(llm.code, interaction, bot, timeout=30, log_id=req_id)

    # If Missing Access, add a short checklist hint
    if result.startswith("❌ Missing Access"):
        result += (
            "\n\nQuick checks:"\
            "\n- Bot role above target roles/users in hierarchy"\
            "\n- Channel permissions: View, Send, Read History, Add Reactions, Manage Messages"\
            "\n- Guild permissions: Manage Roles, Kick/Ban Members if applicable"\
            "\n- Intents enabled in Developer Portal (Server Members, Message Content)."
        )

    # Try to post the result to the same channel; if forbidden, fall back to editing original response
    try:
        if isinstance(interaction.channel, discord.abc.GuildChannel):
            me = interaction.guild.me if interaction.guild else None  # type: ignore[assignment]
            if me and _can_post_in_channel(interaction.channel, me):
                await _ensure_thread_join(interaction.channel)
                await interaction.channel.send(result)
            else:
                logger.warning("Missing send permissions in channel; falling back to ephemeral edit.")
                await interaction.edit_original_response(content=result)
        else:
            # DM or unknown channel type
            await interaction.edit_original_response(content=result)
    except discord.Forbidden as exc:
        logger.error("❌ Failed to post message to channel (Forbidden): %s", exc)
        try:
            await interaction.edit_original_response(content=result)
        except Exception:  # noqa: BLE001
            pass
    except discord.HTTPException as exc:
        logger.error("❌ Failed to post message to channel (HTTP): %s", exc)
        try:
            await interaction.edit_original_response(content=result)
        except Exception:  # noqa: BLE001
            pass

    # Finally, if we posted to channel, set ephemeral message to short notice if it's not already set
    try:
        current = await interaction.original_response()
        if current and current.content != "Done.":
            await interaction.edit_original_response(content="Done.")
    except Exception:
        pass


if __name__ == "__main__":
    token = os.getenv("DISCORD_BOT_TOKEN", "").strip()
    if not token:
        raise SystemExit("DISCORD_BOT_TOKEN is not set in environment.")

    # Prefer uvloop on linux for speed
    try:
        if os.name != "nt":
            import uvloop  # type: ignore

            uvloop.install()
    except Exception:  # noqa: BLE001
        pass

    logger.info("Starting bot...")
    bot.run(token)
