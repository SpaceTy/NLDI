# NLDI Discord Bot (PoC)

Minimal PoC Discord bot with `/discord` command that asks an LLM (via OpenRouter) to generate a temporary Python snippet to perform the requested action, optionally asking for confirmation for risky operations, then executes it in a small sandbox.

## Setup

1. Python 3.11+
2. Install deps:

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

3. Copy env and fill values:

```bash
cp env.example .env
# Fill DISCORD_BOT_TOKEN and OPENROUTER_API_KEY
```

- `OPENROUTER_MODEL` can be changed; defaults to `anthropic/claude-3.5-sonnet`.
- You may keep `OPENROUTER_BASE_URL` default.

## Run

```bash
python bot.py
```

Invite your bot to your server with the appropriate scopes and permissions (applications.commands, bot). The bot needs permissions to read messages, read message history, manage roles, kick/ban members if you intend to use such actions, and add reactions as needed.

## Usage

- In any channel where the bot has access, use:

```
/discord <instruction>
```

Example:

```
/discord kick all players with @interviewpending role if they haven't reacted to the message above
```

If the action appears risky (e.g., kicking/banning many members, deleting many messages), the bot will summarize and ask for confirmation before running. The generated code is executed in-memory and is not persisted.

## Notes

- This is a PoC. The sandbox is minimal and not a security boundary. Do not expose to untrusted users or servers without additional hardening.
- Logs use light emojis; errors are prefixed with ❌.
