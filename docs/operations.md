# Single-instance production deployment

Use one Python poller per Telegram bot token. Long polling needs outbound HTTPS to Telegram, not a publicly exposed port. No container runtime or dependency install is required. Start with one private test chat.

## Preflight and releases

1. On the server, use a dedicated non-root account and clone the repository. Put its own BotFather token in an ignored, owner-only `.env` (`chmod 600 .env`). Never put it in shell history, a URL, or CI output.
2. Set `RADAR_ALLOWED_USERS` for a closed pilot, `RADAR_DEFAULT_LANGUAGE` for the fallback locale, and `RADAR_DB` to a file in a private persistent directory. Telegram SQLite data includes user IDs, chosen language, and saved state. Do not expose the database.
3. Run `./run.sh --check --no-prompt`. It calls `getMe` and `getWebhookInfo` without sending messages or printing the token. If a webhook already exists, deliberately decommission that integration before running long polling.
4. Run `./run.sh --no-prompt`, then test `/lang`, `/demo`, `/widget`, `/radar` and `/saved` on your target Telegram clients. The widget is private-chat only. Confirm at least one real source URL and an expired entry in a staging catalog.
5. Back up with SQLite's backup API or `.backup` (or stop the poller before copying its database plus any WAL files). Keep backups private. After a git update, restart the process and re-run the smoke checks.

## Linux service example

Save as a systemd user unit after changing the checkout path. The service runs as the account that owns the checkout; no root access is required. To start at boot on a server, use your host's supported user-service setup.

```ini
[Unit]
Description=Telegram Opportunity Radar
After=network-online.target

[Service]
Type=simple
WorkingDirectory=%h/telegram-opportunity-radar
ExecStart=%h/telegram-opportunity-radar/run.sh --no-prompt
Restart=on-failure
RestartSec=10
TimeoutStopSec=40
UMask=0077
NoNewPrivileges=true

[Install]
WantedBy=default.target
```

Logs go to stderr. For a user service use `journalctl --user -u telegram-opportunity-radar`. Treat Telegram 401 as a token/configuration problem, 409 as a competing poller or webhook, and repeated 429/transport errors as operational issues. The poller observes Telegram's retry delay and does not retry ambiguous outbound sends.

## Scope

SQLite and the persisted poll cursor are for one worker, not a distributed queue or an exactly-once guarantee. A network failure during sending can leave delivery uncertain; the bot avoids automatically replaying the message. This release intentionally has no scraping, broadcast campaigns, auto-apply, payment collection, or public admin service.
