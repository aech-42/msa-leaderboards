"""Registers the slash commands (/addtime, /leaderboard, /records, /empty, /tierlist, /driver) with Discord. Run once (the 'Register slash commands'
workflow does it), and again only if the command itself changes."""
import json
import sys

import requests

from .config import Config
from .discord_api import API

CMD = "addtime"


def _opt(name, desc, type_, required=True, **extra):
    o = {"name": name, "description": desc, "type": type_, "required": required}
    o.update(extra)
    return o


def build(vehicles):
    shot = _opt("screenshot", "Your in-game screenshot (the time must be visible)", 11)
    driver = _opt("driver", "Your driver name, as it should appear on Route 666", 3, min_length=2, max_length=40)
    track = _opt("track", "Start typing the track name", 3, autocomplete=True)
    veh = _opt("vehicle", "The vehicle you drove", 3, choices=[{"name": v, "value": v} for v in vehicles])
    time_ = _opt("time", "Your time, like 0:52.43 or 52.43", 3, min_length=4, max_length=9)
    mode = _opt("mode", "Online or offline race (default: online)", 3, required=False, choices=[{"name": "Online", "value": "online"},
                                                              {"name": "Offline", "value": "offline"}])
    perks = _opt("perks", "With or without perks (default: with perks)", 3, required=False, choices=[{"name": "With perks", "value": "perks"},
                                                                {"name": "Without perks", "value": "no perks"}])
    size = _opt("size", "How many rows (default: top 10)", 4, required=False,
                choices=[{"name": "Top 10", "value": 10}, {"name": "Top 25", "value": 25},
                         {"name": "Top 50", "value": 50}, {"name": "Full leaderboard", "value": 0}])
    veh_opt = _opt("vehicle", "A vehicle (leave out for any vehicle)", 3, required=False,
                   choices=[{"name": v, "value": v} for v in vehicles])
    track_opt = _opt("track", "Start typing the track name", 3, autocomplete=True)
    track_any = _opt("track", "A track (leave out for every track)", 3, required=False, autocomplete=True)
    commands = [{
        "name": CMD, "type": 1,
        "description": "Add a time to Route 666 from a screenshot",
        "dm_permission": False,
        "options": [
            {"name": "timeattack", "description": "Add a time attack time", "type": 1,
             "options": [shot, driver, track, veh, time_]},
            {"name": "race", "description": "Add a 3-lap race time", "type": 1,
             "options": [shot, driver, track, veh, time_, mode, perks]},
            {"name": "hardcore", "description": "Add a hardcore time", "type": 1,
             "options": [shot, driver, track, time_]},
        ],
    }, {
        "name": "leaderboard", "type": 1, "dm_permission": False,
        "description": "Show a Route 666 leaderboard",
        "options": [
            {"name": "timeattack", "description": "A time attack leaderboard", "type": 1,
             "options": [track_opt, veh_opt, size]},
            {"name": "race", "description": "A 3-lap race leaderboard", "type": 1,
             "options": [track_opt, veh_opt, mode, perks, size]},
            {"name": "hardcore", "description": "A hardcore leaderboard", "type": 1,
             "options": [track_opt, size]},
        ],
    }, {
        "name": "records", "type": 1, "dm_permission": False,
        "description": "Show the records for a track, a vehicle, or both",
        "options": [track_any, veh_opt],
    }, {
        "name": "empty", "type": 1, "dm_permission": False,
        "description": "Show which 3-lap leaderboards have no time yet, and for which vehicles",
        "options": [mode, perks, track_any],
    }, {
        "name": "tierlist", "type": 1, "dm_permission": False,
        "description": "Vehicle tier list from the records, for a track or overall",
        "options": [track_any, _opt("mode", "Which records to use (default: time attack)", 3, required=False,
                                    choices=[{"name": "Time attack records", "value": "timeattack"},
                                             {"name": "Online 3-lap race records (with perks)", "value": "race"}])],
    }, {
        "name": "driver", "type": 1, "dm_permission": False,
        "description": "A driver's card: tier, records held, best and weakest tracks",
        "options": [_opt("name", "The driver's name as it appears on the leaderboards", 3, min_length=2, max_length=40)],
    }]
    return commands


def main():
    cfg = Config()
    if not cfg.token or not cfg.site_url:
        raise SystemExit("Missing settings: DISCORD_TOKEN, SITE_URL")
    core = requests.get(cfg.site_url + "/core.json", timeout=30).json()
    headers = {"Authorization": "Bot " + cfg.token, "User-Agent": "DiscordBot (route666, 1.0)"}
    app = requests.get(API + "/applications/@me", headers=headers, timeout=30)
    app.raise_for_status()
    app_id = app.json()["id"]
    r = requests.put("%s/applications/%s/commands" % (API, app_id), headers=headers,
                     json=build(core["vehicles"]), timeout=30)
    if r.status_code >= 400:
        raise SystemExit("Discord refused the command list (%s): %s" % (r.status_code, r.text[:300]))
    print("Registered:", ", ".join("/" + c["name"] for c in r.json()))


if __name__ == "__main__":
    main()
