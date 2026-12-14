# Opportunity Radar

A Python Telegram bot for curated internship and project listings. Each opportunity gets a small decision card instead of a pile of chat messages.

```text
[ Review ] ───→ [ Decide ] ───→ [ Follow up ]
   Details        Save / Skip      Official source
```

## Try it

Requires Python 3.11 or newer. There are no third-party Python dependencies.

```bash
./run.sh --preview --language hi
python3 -m unittest discover -s tests -v
```

The preview emits the actual Rich Message payload, the inline-keyboard fallback and the initial widget state. It uses a clearly labeled demo, makes no network calls and needs no bot token.

## Interactive browser demo (no token)

```bash
python3 -m radar.preview
```

Open [http://127.0.0.1:8768](http://127.0.0.1:8768/) and tap **Details → Save** or switch the language. The browser renders the same widget code sent to Telegram and calls the real Python workflow via an in-memory Telegram adapter. No Telegram traffic is sent, and demo state disappears when you stop the server. This helper listens only on loopback and is not a public web deployment.

## Run in Telegram

1. Create your bot in [@BotFather](https://t.me/BotFather).
2. Run `cp .env.example .env`. Set `TELEGRAM_BOT_TOKEN` in that ignored file. For a private pilot, set `RADAR_ALLOWED_USERS` to your numeric Telegram user ID or a comma-separated list.
3. Start the single long-polling process:

   ```bash
   ./run.sh --check    # Checks BotFather token and webhook state; does not send.
   ./run.sh            # Starts polling.
   ```

4. Open the bot's private chat and send `/lang`, then `/demo` and `/widget`.

Already cloned? Run `git pull --ff-only && ./run.sh` from the repository.

| Command | Result |
|---|---|
| `/demo` | Rich Message with embedded blue, green and red actions. Tap to edit that message in place. |
| `/widget` | In-bubble interactive flowchart in a private bot chat, if Telegram supports it. Other chats get a Rich Message card. |
| `/radar` | Up to three current opportunities from your curated catalog. |
| `/saved` | Your saved real opportunities, visible only in a private bot chat. |
| `/lang` | Private-chat language picker, or type `/lang en`, `/lang hi`, or `/lang hinglish`. |
| `/help` | Command list. |

If Telegram rejects Rich Messages, the bot tries a regular inline keyboard with colored buttons, then the same keyboard without styles. It does not switch formats after an ambiguous network error, which could duplicate a message. The flowchart itself uses lightweight, sandboxed HTML/SVG and redraws when the bot writes new state. No Mini App hosting is needed.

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

## Feed real opportunities

Copy `opportunities.example.json` to `opportunities.json`. Add entries with the fields below. The example file is empty on purpose: no synthetic listing is presented as open or verified. Check each employer's or organizer's page yourself before adding a listing. The bot validates the catalog and filters expired entries; it does not scrape, verify listings automatically, or submit applications.

| Field | Meaning |
|---|---|
| `id` | Unique lowercase slug, up to 32 characters. |
| `title` | Role or event name. |
| `organizer` | Employer or organizer. |
| `summary` | Useful eligibility, schedule, and location details. |
| `source` | HTTPS link to the organizer's official listing. |
| `deadline` | ISO 8601 including the timezone, or empty if you could not verify it. |

Restart the bot after editing the catalog. Pass `--catalog path/to/catalog.json` to use another file.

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
