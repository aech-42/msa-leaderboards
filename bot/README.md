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

The bot only adds a time when it can see that exact time in the picture together with
the track name (or the RACE RESULTS title). The driver name you type does not have to
match the name on the screen. If it is not sure it adds nothing and says why. `!route666` or `!help` shows the instructions.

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
(`any_name` is the default; `strict` also needs the time on the typed name's row;
`time_only` accepts the time with no other check, not recommended), `TIMES_BOT_ENABLED=false` to switch it off.

## Slash commands (/addtime)

`/addtime` shows a form that asks for each thing in turn, so people don't have to remember the caption.
There are three versions: `/addtime timeattack`, `/addtime race` (also asks Online/Offline and perks)
and `/addtime hardcore` (no vehicle). The track box suggests names as you type.

Discord wants an answer within 3 seconds, which a GitHub Action can't give, so a tiny free
Cloudflare Worker (`bot/worker/worker.js`) shows the form and checks the answers. It then posts the
screenshot and details in the channel. The GitHub Action reads that post the same way as a normal
screenshot and replies, tagging the person. The Worker only needs the public key, never your bot token.

Setup (once):

1. **Invite link:** Developer Portal > OAuth2 > URL generator. Tick **bot** and **applications.commands**
   (plus the same permissions as before), open the link and authorize again for each server.
   This does not remove the bot.
2. **Worker:** make a free account at dash.cloudflare.com (no card). Workers & Pages > Create > Create Worker,
   give it a name, Deploy. Click **Edit code**, delete what's there, paste in all of `bot/worker/worker.js`,
   Deploy. Then Settings > Variables and Secrets > add `DISCORD_PUBLIC_KEY` (Developer Portal > General
   Information > Public Key) and `ALLOWED_CHANNELS` (the same channel ID(s) as your `CHANNEL_ID` secret),
   and Deploy again.
3. **Tell Discord where it is:** Developer Portal > General Information > Interactions Endpoint URL = your
   Worker address (like `https://name.yourname.workers.dev`) > Save Changes. Discord tests it; it must say saved.
4. **Register the command:** GitHub repo > Actions > **Register slash commands** > Run workflow.
5. In Discord type `/addtime` (restart Discord if it doesn't show up yet).

Notes: the command only works in the channel(s) in `ALLOWED_CHANNELS`. The result still arrives after the
normal 5 to 20 minute wait, and the post shows an hourglass until then. Captioned screenshots keep working.

## Faster, more reliable replies (optional, recommended)

GitHub's own 5-minute schedule is often very late, or skipped for a long time. The Worker can start the
bot itself instead:

1. GitHub > your profile picture > Settings > Developer settings > Personal access tokens > **Fine-grained tokens**
   > Generate new token. Resource owner: your organization (msroute666). Repository access: only the site repo.
   Permissions: **Actions: Read and write** (nothing else). Copy the token.
2. Cloudflare > your Worker > Settings > Variables and Secrets > add a **Secret** `GITHUB_TOKEN` (the token) and
   a **Text** variable `GITHUB_REPO` = `msroute666/msroute666.github.io`. Deploy.
3. Worker > Settings > Triggers > **Cron Triggers** > Add > `*/5 * * * *`.

Then every `/addtime` starts the bot straight away (a reply in about a minute), and the Worker also starts it
every 5 minutes for ordinary screenshot posts. Keep the token secret, and if it leaks, delete it in GitHub.
If your organization asks for approval of fine-grained tokens, approve it under the organization's settings.

## More than one server

Make a dedicated channel in each server and invite the bot to each one. Then put all the
channel IDs in the single `CHANNEL_ID` secret, separated by commas, for example
`111111111111111111,222222222222222222`. Replies go back to the channel where the screenshot
was posted. All servers share the same Route 666 data, and the hourly limit is per person.
If one channel can't be read (the bot was removed, or can't see it) the run shows a warning
for that channel and carries on with the others.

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

## Taking a time back (the 🗑️ button)

After the bot adds a time, its reply says "Wrong time? React with 🗑️ under this message to remove it", and the bot puts a 🗑️ on the reply for you to click. Only the person who posted the time can use it, and it removes only that one time (any earlier time of theirs stays).

One-off setup:
1. In Supabase open **SQL Editor > New query**, paste `bot/delete_times.sql`, change the phrase on the line marked CHANGE ME to a long random one, and press **Run**.
2. In GitHub add a repository secret called `DELETE_SECRET` with the same phrase (Settings > Secrets and variables > Actions).

If `DELETE_SECRET` isn't set, the bot works as before and offers no 🗑️. Keep the phrase private: anyone who has it can remove added times.

## Slash commands only

To accept times only through `/addtime` (and ignore plain screenshot posts), add a repository **variable** (not a secret) in GitHub: Settings > Secrets and variables > Actions > **Variables** tab > New repository variable, name `SLASH_ONLY`, value `true`. Set it to `false` or delete it to allow caption posts again. Posts ignored this way get no reply or reaction.

## Looking at leaderboards from Discord

Three more slash commands (register them with the **Register slash commands** workflow, and paste the new `worker.js`):
- `/leaderboard timeattack|race|hardcore` with a track (start typing), an optional vehicle, and Top 10 / 25 / 50 / Full.
- `/records` for a track (every vehicle's record, plus the 3-lap and hardcore records), a vehicle (its record on every track), or both.
- `/tierlist` for a vehicle tier list from the records, for one track or overall (time attack records, or online 3-lap race records with perks). The tier bands are the same as the Tiers tab on the site.
- `/driver <name>` for a player card: tier (Big Dog, Tyler or Mash), tracks completed, overall rank, records held, and best and weakest tracks. A partial name works if it matches one driver; otherwise it suggests close names.
- `/empty` for the 3-lap boards that have no time yet, and which vehicles are missing (online with perks is exact).

The Worker posts a "looking that up" message and the bot turns it into the answer within about a minute.

## Records board (one pinned message, edited weekly)

After each weekly data update, the bot edits a single pinned message in a dedicated channel. It shows:

- **Record of the week:** the newest overall track record, or a random one to chase if nothing new was set.
- **Newest class records:** the last five set, with the margin by which they beat the old record.
- **Oldest records standing:** the three oldest records on live boards, with how long they have stood and how far second place is behind.

How it works: the first run posts the message and pins it (it needs **Send Messages**, **Embed Links**, **Read Message History** and **Manage Messages** for the pin in that channel). After that it finds its own pinned message and edits it, so there is never a second copy. If it cannot pin, it still finds the message among the recent ones.

Setup: invite the bot to that server, then (optional) add the repository variable `RECORDS_CHANNEL_ID`. It defaults to the records channel you gave. Set the variable `RECORDS_ENABLED` to `false` to switch it off. To post or refresh it right now without waiting for a data update, run **Actions → Post the records board now → Run workflow** (tick *preview* to only print it in the log). To see it locally without posting: `PYTHONPATH=bot python -m msabot.records_board --new docs --dry-run`.

## Activity board (a second pinned message)

Posted and edited the same way as the records board, in the same channel unless you set `ACTIVITY_CHANNEL_ID`. It shows:

- **Hot boards:** the five tracks with the most uploads in the last 30 days.
- **Most improved this month:** the top three climbers, by places gained on the all-vehicle track boards (newcomers not counted).
- **Moved up the overall board:** drivers who climbed the overall ranking (the drivers with a time on all 35 tracks) since the start of the window, and anyone who just joined it.
- **Totals:** drivers on the boards, times on the class boards, and new drivers this month.

"Last 30 days" ends at the latest time on the boards, like the site's Start page. Set the variable `ACTIVITY_ENABLED` to `false` to switch it off. The manual workflow **Post the Discord boards now** posts all the messages.

## 3 laps board (a third pinned message)

Same channel and same way of working. Uses the online 3-lap boards with perks, the ones that have a board for every vehicle. It shows recent uploads, new records (with the margin over second place; boards that got their first time ever are counted apart), empty boards (the count, the emptiest track and a few to fill, the same few all week), and the most active drivers in the last 30 days. Each driver is on a board once with their best time, so an upload here means a time that is now that driver's best. Override the channel with `LAPS_CHANNEL_ID`; set `LAPS_ENABLED` to `false` to switch it off.

## Posting the boards in more than one channel

`RECORDS_CHANNEL_ID`, `ACTIVITY_CHANNEL_ID` and `LAPS_CHANNEL_ID` each accept one channel ID or several, separated by commas or spaces (for example `1588636703914983588, 1234567890123456789`). The bot keeps one copy of the message in each channel, pinned and edited in place. The bot has to be in each server with the permissions above. If one channel fails (missing permission, bot not in that server), the others still update, and the manual workflow shows red so you notice. If a channel is removed from the list, its old copy is left where it is and simply stops updating, so delete it by hand.

## Leaderboard update post

After the leaderboard data updates (monthly by default, or whatever `MSA_FREQUENCY` says), the bot posts a short summary in the channel: new track, vehicle, 3-lap and hardcore records, new top-10 entries, a new overall leader, and totals. Nothing is posted if nothing changed. It uses the `DISCORD_TOKEN` and `CHANNEL_ID` secrets you already have.

- To post in only one channel, add a repository **variable** (Variables tab) named `DIGEST_CHANNEL_ID` with that channel's ID (comma separated for several).
- To turn it off, add the variable `DIGEST_ENABLED` with the value `false`.
- A failure here never stops the data update.
