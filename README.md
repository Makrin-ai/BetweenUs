![BetweenUs — One photo, one wish, every day.](docs/betweenus.png)

# BetweenUs

![Python 3.12](https://img.shields.io/badge/Python-3.12-174738)
![aiogram 3](https://img.shields.io/badge/aiogram-3-247990)
![SQLAlchemy 2](https://img.shields.io/badge/SQLAlchemy-2-943d32)
![APScheduler](https://img.shields.io/badge/APScheduler-3-174738)
![Docker Compose](https://img.shields.io/badge/Docker-Compose-247990)

**A Telegram bot that turns a collection of photos into a gift that opens one day at a time.** A sender pairs each photo with a personal note, chooses a time zone and shares an invitation. The recipient gets a reminder without a photo preview, so the surprise stays inside the chat until they tap **Open**.

[Quick start](#quick-start) · [Architecture](#architecture) · [Privacy](#privacy) · [Инструкция на русском](docs/README.ru.md)

## A calendar in three steps

![Illustrative Telegram screens showing gift creation, the daily card and the archive](docs/demo.png)

*Interface mockups with sample data. The bot speaks Russian. The artwork and captions are illustrative.*

1. **Create.** Pick 1–365 days and one of eight frames. Send each photo with its caption, save progress and replace upcoming cards.
2. **Invite.** Share a link or QR code privately. The recipient requests access. The sender checks their Telegram ID and approves the request, invalidating the link.
3. **Open.** Each day, the recipient can reveal a new card. Missed cards remain available separately from the archive of opened cards.

A single account can send and receive multiple gifts. Each calendar has its own schedule, recipient and retention period.

## Architecture

```mermaid
flowchart TD
    TG["Telegram Bot API"] <-->|Long polling and replies| B["bot.py · aiogram"]
    B --> F["flow.py · Conversations and permissions"]
    F --> S["storage.py · SQLAlchemy"]
    A["APScheduler · Every minute"] --> D["Check local date and release next card"]
    D --> S
    D -->|Reminder| B
    B -->|Render in memory| P["design.py · Pillow and QR codes"]
    S --> DB[("SQLite or PostgreSQL")]
```

**Release, delivery and opening are separate events.** A calendar advances at most once per local date. If Telegram rejects a reminder, the current card is already available in the bot. The scheduler can retry the reminder after five minutes. A card enters the archive once Telegram accepts the photo after an open request. This records delivery, not a read receipt.

After downtime the scheduler releases at most one new card on its next eligible check. It never sends a backlog of daily reminders all at once.

## Quick start

Use Python 3.12 and a dedicated bot token from [BotFather](https://t.me/BotFather). The commands below target macOS and Linux.

```bash
git clone https://github.com/Makrin-ai/BetweenUs.git
cd BetweenUs
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python setup_bot.py
```

Open the generated `.env` locally. Set `BOT_TOKEN` and keep the generated `DATA_KEY`. Back up the key separately from the database. The setup script leaves an existing file untouched.

| Variable | Purpose |
| --- | --- |
| `BOT_TOKEN` | Authenticates the bot with Telegram |
| `DATA_KEY` | Fernet key used to encrypt selected database fields |
| `ADMIN_ID` | Optional Telegram ID for aggregate statistics via `/admin` |
| `DATABASE_URL` | Defaults to `sqlite:///data/public.sqlite3`. PostgreSQL uses the `postgresql+psycopg` driver. |

```bash
python -m unittest -v
python bot.py
```

Open the bot in Telegram and send `/start`. To test the full flow, use two accounts and a sample photo. Enter the start date, time and IANA time zone in one message, for example `24.12.2027 09:00 Europe/Moscow`. For an immediate test, use today’s date and a time that has already passed in that zone. Approve the recipient and wait for the next minute check.

### Commands

| Command | Action |
| --- | --- |
| `/start` or `/cancel` | Return to the main menu |
| `/id` | Display your own Telegram ID |
| `/pending` or `/archive` | Choose a received calendar, then select pending or opened cards |
| `/privacy` | Review storage and deletion rules |
| `/delete` | Request account deletion and confirm removal of linked calendars |
| `/admin` | View aggregate counters if authorized |

### Docker Compose

After creating the local `.env`, stop any running copy before starting the container.

```bash
docker compose up -d --build
docker compose logs --tail=30 bot
```

The Compose service mounts a named volume at `/app/data`. It starts with a separate database unless you migrate existing data. Stop it with `docker compose stop`. Run one process per token and database. GitHub hosts the source code only.

## Privacy

- **Access.** Private chats only. The bot checks calendar ownership and recipient identity before serving cards. Invitation tokens are stored as hashes.
- **Storage.** Gift names, captions and Telegram photo IDs are encrypted with Fernet. Account IDs, schedules and delivery states remain readable in the database. Images are rendered in memory.
- **Limits.** Telegram bot chats lack end-to-end encryption. The running service can access decrypted content. Telegram’s forwarding restrictions cannot prevent all copying.
- **Retention.** Inactive drafts and unclaimed invitations expire after 90 days. Activated calendars expire 1, 7, 30 or 90 days after the final release. Paused calendars can be deleted manually. Either participant can remove a shared gift for both users. Database cleanup does not erase Telegram history or external backups.

Never commit `.env`, live databases, personal photographs, invitation links or logs.

## Tests and roadmap

The [test suite](test_public.py) uses temporary SQLite databases and mocked Telegram calls. It covers authorization, invitation replacement, scheduling, archive access, draft recovery, rendering, delivery, account deletion and bot identity checks.

Potential improvements for a larger deployment:

- [ ] Run integration tests against a live PostgreSQL test instance in CI.
- [ ] Add an English interface alongside Russian.
- [ ] Move large notification batches to a persistent delivery queue.
