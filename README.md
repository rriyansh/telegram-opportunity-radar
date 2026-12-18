# QR & Video Toolbox for Telegram

A Python Telegram bot for QR code generation, public direct X/Reddit MP4 links, and social-profile shortcuts. Use [@PowerToolRobot](https://t.me/PowerToolRobot) or run your own copy. Curated opportunity cards remain available through `/radar`.

```text
[ Review ] ───→ [ Decide ] ───→ [ Follow up ]
   Details        Save / Skip      Official source
```

## Try it

Requires Python 3.11 or newer. Radar and profile/video commands use the standard library. QR generation uses the optional dependencies below. For the real Telegram bot:

```bash
git clone https://github.com/rriyansh/telegram-opportunity-radar.git
cd telegram-opportunity-radar
./run.sh --prompt-token
```

At `Enter your Telegram bot token (hidden):`, paste a fresh token from [@BotFather](https://t.me/BotFather) and press Enter. The terminal does not show what you paste. The token is not saved to a file, passed in the process arguments or added to shell history. Keep the terminal open, then send your bot `/start` and `/demo` in Telegram. Send `/widget` for the interactive flowchart.

Already cloned? Run `git pull --ff-only && ./run.sh --prompt-token` from the repository. Plain `./run.sh` uses a configured environment token first, or prompts if no token is set in an interactive Terminal. On a server set `TELEGRAM_BOT_TOKEN` as a runtime secret and use `./run.sh --no-prompt`. Rotate any token previously exposed in chat or logs.

Optional check without starting the bot: `./run.sh --check --prompt-token`. The browser preview (`python3 -m radar.preview`) is for development only and not needed for Telegram.

| Command | Result |
|---|---|
| `/demo` | Rich Message with embedded blue, green and red actions. Tap to edit that message in place. |
| `/widget` | In-bubble interactive flowchart in a private bot chat, if Telegram supports it. Other chats get a Rich Message card. |
| `/radar [page]` | Up to three current opportunities per page in catalog order. Use `/radar 2` for the next set. |
| `/saved [page]` | Saved opportunities in private chat, newest saves first. Use `/saved 2` for older bookmarks. Pages hold up to 10 whole entries, with long pages split between entries so links stay intact. |
| `/lang` | Private-chat language picker, or type `/lang en`, `/lang hi`, or `/lang hinglish`. |
| `/help` | Command list. |

If Telegram rejects Rich Messages, the bot tries a regular inline keyboard with colored buttons, then the same keyboard without styles. It does not switch formats after an ambiguous network error, which could duplicate a message. The flowchart itself uses lightweight, sandboxed HTML/SVG and redraws when the bot writes new state. No Mini App hosting is needed.

If polling shows `code 0`, the line after it gives a DNS, TLS, timeout, or response-format hint. Run `./run.sh --check --prompt-token` to check the connection without sending a message. Never include your token in a bug report.

### Check one bot without sending a chat message

Use `./run.sh --check --prompt-token` before starting a poller. The check calls **getMe** and **getWebhookInfo**: the first confirms which bot the token belongs to, and the second detects a configured webhook. It does not reply to a chat or remove the webhook. If the check succeeds but polling later reports **409**, look for an existing process using that same bot rather than starting another copy. See [operating the bot](docs/operations.md) for the one-poller and database-backup guidance.

## Media tools in Telegram

Open the private chat and send `/start` or `/tools` for tappable Video, QR and Profile buttons. Tap a tool and reply to its prompt. You can also paste a direct MP4 link or send an `@username` without a command. Unrelated plain chat text is ignored.

| Command | Result |
|---|---|
| `/qr https://example.com` | QR PNG for text or a link. The payload is rendered locally in memory; the image is sent to that Telegram chat. |
| `/video <direct MP4 URL>` | Telegram fetches a public MP4 from `video.twimg.com` or `v.redd.it`. Use only videos you are authorized to save. A Reddit DASH video may not include audio. |
| `/profile @username` | Buttons open possible X, Reddit and Instagram profiles. No account or identity verification is implied. |

Social post pages, story harvesting, private accounts, cookies, and arbitrary download URLs are not supported. The bot doesn't open the provided media URL on your machine; Telegram fetches it subject to its own limits.

Enable QR on your Mac:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-media.txt
PYTHON_BIN="$PWD/.venv/bin/python" ./run.sh --prompt-token
```

### Publish the Telegram bot profile

The profile setup applies the display name, an original toolbox avatar, descriptions, and Telegram's command menu. It keeps the existing @handle. Run `.venv/bin/python watch.py --publish-profile PowerToolRobot` to publish once and start the watcher, or `.venv/bin/python -m radar.profile --expect PowerToolRobot` to update the profile without starting a poller. For your own fork, substitute the expected username. The tool checks the token's bot identity before sending any write requests.

### Keep the running bot on main

Run `.venv/bin/python watch.py --check` first to verify your local branch, origin, and tracked edits. It does not ask for a token, fetch, or start the bot.

After installing the media requirements, run `.venv/bin/python watch.py` from a clean `main` checkout of the official repo. This is opt-in: the watcher fetches official `main` every 30 seconds, fast-forwards only, installs changed media requirements, and restarts the bot when it picks up a new commit. It refuses to overwrite tracked edits or divergent history. The token is prompted once and passed through the bot process environment, not put in a command or written to disk. Keep the terminal open; stop with Ctrl+C. Other bot configuration, including the private tester allowlist, is still loaded from your local .env.

QR PNGs use dark violet-to-blue modules on a white quiet zone, rendered locally.

## What replies look like

English, हिन्दी and Hinglish are supported. Your selection persists in SQLite. Before you choose, the bot uses Telegram's English/Hindi device language when recognized, then falls back to `RADAR_DEFAULT_LANGUAGE`. The interface is translated; listing titles and descriptions remain in the source's wording.

Example after `/lang hi` and `/demo`:

```text
इंटर्नशिप का नमूना
[जाँचें] → निर्णय लें → अगला कदम
समीक्षा के लिए तैयार
सिर्फ़ डेमो। यह असली इंटर्नशिप या आवेदन लिंक नहीं है।

[विवरण]  [सेव करें]  [छोड़ें]
```

Tap **सेव करें** and the same card shows **सेव हो गया**. Tap **Details** to see the decision step. To see another language without a token, run `./run.sh --preview --language hinglish`.

Choose one mode per launch: `--preview` prints demo payloads without Telegram access, `--check` checks the configured bot without sending a message, `--once` processes one poll and exits, and `--validate-catalog` checks the catalog offline. Combining these modes is a usage error (exit 2).

## Feed real opportunities

Copy `opportunities.example.json` to `opportunities.json`. Add entries with the fields below. The example file is empty on purpose: no synthetic listing is presented as open or verified. Check each employer's or organizer's page yourself before adding a listing. The bot validates the catalog and filters expired entries; it does not scrape, verify listings automatically, or submit applications.

| Field | Meaning |
|---|---|
| `id` | Stable, unique lowercase slug, up to 32 characters. Keep it when correcting a listing; never reuse it for another opportunity. |
| `title` | Role or event name. |
| `organizer` | Employer or organizer. |
| `summary` | Useful eligibility, schedule, and location details. |
| `source` | HTTPS link to the organizer's official listing. |
| `deadline` | ISO 8601 including the timezone, or empty if you could not verify it. |

To try the validator on a fresh clone without a token, run
`./run.sh --validate-catalog --catalog opportunities.example.json`. The example
should report zero entries, zero current, and zero expired. A successful empty
catalog confirms the file is valid; it does not imply there are live listings.

Saved opportunities remain in `/saved` as bookmarks after their deadlines.
Expired entries are marked so they are not mistaken for current listings.
After a catalog update, saved results use the latest title, link and deadline
for the same ID. If an entry is removed from the catalog, the original
bookmark stays available.

Validate edits before restarting the bot:

```sh
./run.sh --validate-catalog --catalog opportunities.json
```

This uses the same parser and deadline filter as the bot, reports current and expired counts,
and exits 2 for a missing or malformed file. Invalid entries report their 1-based row number
and the field to fix without echoing the supplied value. It does not need a Telegram token, open the
database, contact the network, or verify the linked listings. Restart the bot after validation
to load the changes. An explicitly supplied `--catalog` must exist even in
bot mode, so a typo cannot silently start an empty radar.

## How it works

```text
Telegram update → long-poll client → command / button router
                                           ↓
                                    SQLite card state
                                           ↓
                           edit same Rich Message or widget
```

Each card belongs to its requester. Button handling checks the sender, chat and message before changing state. A group action does not expose the requester's saved list. SQLite retains card state and the polling cursor across restarts. Keep the token and database private; do not run two pollers against the same bot or leave a webhook enabled when starting polling.

See Telegram's [Rich Message API](https://core.telegram.org/bots/api#sendrichmessage), [button fields](https://core.telegram.org/bots/api#richmessagebutton) and [widget guide](https://core.telegram.org/bots/widgets). The test suite covers HTTP requests against a local mock, state persistence, access checks and fallbacks. A real Telegram device smoke test requires your BotFather token and a private test chat.

Deployment, backup, and troubleshooting: [Operations guide](docs/operations.md).

Built by [Reyansh Dixit](https://github.com/rriyansh).
