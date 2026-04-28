# Twitch Tracker Messaging Bot

This bot connects to Twitch chat using a specific Twitch account, watches for messages from a target chatter, and sends one configured response per day.

## What it does

- Logs into Twitch IRC with your bot account
- Joins the channel you choose
- Watches all incoming chat messages
- If `TWITCH_TARGET_USERNAME` sends a message, the bot replies with `TWITCH_RESPONSE_MESSAGE`
- Stores cooldown state in a local JSON file so it only replies once per day

## Files

- `chatReceiver.py`: main bot implementation
- `chatter.py`: simple entry point
- `.env.example`: sample configuration

## Setup

1. Make sure you have Python 3.11 or newer.
2. Copy `.env.example` to `.env` or set the variables in your shell.
3. Fill in these values:

- `TWITCH_BOT_USERNAME`: the Twitch account that should send the chat message
- `TWITCH_BOT_OAUTH_TOKEN`: the chat OAuth token for that account, including the `oauth:` prefix
- `TWITCH_CHANNEL`: the channel to join
- `TWITCH_TARGET_USERNAME`: the chatter that should trigger the response
- `TWITCH_RESPONSE_MESSAGE`: the exact message the bot should send
- `TWITCH_COOLDOWN_RESET_HOUR`: hour of day for the cooldown reset in local time, from `0` to `23`
- `TWITCH_COOLDOWN_RESET_MINUTE`: minute of the hour for the cooldown reset in local time, from `0` to `59`

## Running

If you create a local `.env` file, the bot loads it automatically.

PowerShell:

```powershell
python chatter.py
```

## Getting a user token

If you already created a Twitch application, you can capture a user token locally:

1. Add your app's client ID to `.env`:

```env
TWITCH_CLIENT_ID=your_client_id_here
```

2. Make sure your Twitch app has `http://localhost:3000` registered as a redirect URI.
3. Run:

```powershell
python get_twitch_user_token.py
```

4. Log in with the Twitch account you want the bot to post as and approve the request.
5. The script prints the token in the `oauth:...` format expected by the bot.

## Stopping the bot

If the bot is running in your terminal, press `Ctrl+C`. The process catches that and shuts down cleanly.

## Notes

- The cooldown uses your local machine time.
- By default, the cooldown resets at `00:00`.
- You can change the reset time with `TWITCH_COOLDOWN_RESET_HOUR` and `TWITCH_COOLDOWN_RESET_MINUTE`.
- The bot reconnects automatically if the connection drops.
- The cooldown state is stored in `cooldown_state.json` by default.
- If you want more conditions later, the easiest place to extend is `_handle_chat_message()` in `chatReceiver.py`.
