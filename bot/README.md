# Route 666 times bot (GitHub check version)

Reads screenshots posted in one Discord channel and adds the time to Route 666.
There is no server to run: a GitHub Action looks at the channel every few minutes,
reads any new screenshots and replies with a mini leaderboard.

## How people use it

Post a screenshot with a caption in the dedicated channel:

    YourName | Track | Vehicle | 0:52.43

For a 3-lap race, say so and give the mode (both are required):

    YourName | Track | Vehicle | 2:51.69 | race | online | perks
    YourName | Track | Vehicle | 2:51.69 | 3 laps | offline | no perks

For a hardcore time add `hardcore` (no vehicle needed):

    YourName | Track | hardcore | 2:29.93

The bot only adds a time when it can see that exact time in the picture, on the
right row (next to your name), on the right track. If it is not sure it adds
nothing and says why. `!route666` or `!help` shows the instructions.

What it reads: the in-game HUD "Vehicle Best", the Time Attack event list, and 3-lap
race results screens (a screenshot works best; a straight photo of the TV can work).
The vehicle comes from the caption, vehicle icons are not checked.

## Setup (once)

1. **Discord:** https://discord.com/developers/applications > New Application > Bot.
   Turn on **Message Content Intent**. Reset/copy the bot token and keep it private,
   never paste it in a chat or a file in the repo.
2. Invite the bot to your server (OAuth2 > URL generator > scope `bot`) with the
   permissions View Channels, Send Messages, Read Message History, Add Reactions.
3. Make a channel for it (for example `#add-times`), turn on Developer Mode in Discord
   settings, right-click the channel > Copy Channel ID.
4. Copy the `bot/` folder and `.github/workflows/times-bot.yml` into the root of the
   site repo (`msroute666.github.io`), commit and push.
5. Repo > Settings > Secrets and variables > Actions > **Secrets**, add:
   - `DISCORD_TOKEN` - the bot token
   - `CHANNEL_ID` - the channel ID
   - `SUPABASE_URL` and `SUPABASE_KEY` - the same two values as in `docs/config.json`
6. Actions tab > **Times bot** > Run workflow to test it. After that it runs by itself
   about every 5 minutes.

Optional repo **Variables**: `MAX_PER_HOUR` (default 6 per person), `VERIFY_MODE`
(`strict` is the default; `time_only` accepts the time without the track or name check,
not recommended), `TIMES_BOT_ENABLED=false` to switch it off.

## Good to know

- GitHub scheduled runs are often 5 to 20 minutes late, so replies are not instant.
- A run with nothing new to read finishes in seconds and installs nothing.
- While reading a message the bot puts an hourglass on it. If a run dies half way and
  the hourglass stays, remove it and the next run will try again.
  Ticks mean added, a cross means not added (the reply says why).
- GitHub switches off scheduled workflows in a public repo after 60 days with no
  commits. The site updater commits, so this normally never happens; if it does,
  re-enable the workflow in the Actions tab.
- Hardcore: before the first hardcore post, run this once in the Supabase SQL editor in case the table only
  accepts two kinds (harmless if it doesn't):
  `alter table added_times drop constraint if exists added_times_kind_check;`
- Posted times show on the site as "not on joban123's" until his board catches up.
- A time is only added if it beats that driver's current time on the same board.
- The reader was tuned on a small set of real screenshots and checked against wrong
  times, wrong names and wrong tracks. It will not accept everything. If it refuses a
  good screenshot, keep the picture; it can be used to improve it.

## Tests

    pip install -r requirements.txt
    apt install tesseract-ocr
    python3 tests/test_bot.py
