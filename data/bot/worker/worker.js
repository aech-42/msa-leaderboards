// Route 666 slash commands: a tiny Cloudflare Worker.
// It only shows the /addtime form, checks the answers, and posts a message with the screenshot.
// The GitHub Action then reads the screenshot and adds the time, exactly like a captioned post.
// Settings (Worker > Settings > Variables and Secrets):
//   DISCORD_PUBLIC_KEY  (required)  from the Discord Developer Portal > General Information
//   ALLOWED_CHANNELS    (recommended) the same channel ID(s) as the CHANNEL_ID secret, comma separated

const TRACKS = ["Welcome to the Neighbourhood", "Bridge to Nowhere", "Off the Rails", "City Limits", "Dock of the Bay", "Baked", "Maul Rats", "Aces High", "Buena Vista", "Rubbernecking", "Credit Crunch", "Rising Damp", "Mile High Club", "Road Warriors", "Pier Pressure", "Ship Shape", "Wargames", "Waves of Mutilation", "Suburban Shakedown", "Terminal Velocity", "Retail Therapy", "End of the Line", "A Bridge Too Far", "Up in Smoke", "The End is Nigh", "Financial Ruin", "High Way", "Car Go", "Double-Decker", "Sea Spray", "Coach Party", "Mainlining", "Falling Down", "Jailhouse Rock", "Lunatics Unite"];
const VEHICLES = ["Dirt Bike", "Chopper", "Superbike", "ATV", "Buggy", "Supermini", "Rally Car", "Muscle Car", "Super Car", "Racing Truck", "Mudplugger", "Big Rig", "Monster Truck"];
const PREFIX = "📥 **Add time** — ";
const IMAGE_TYPES = ["image/png", "image/jpeg", "image/jpg", "image/webp"];
const MAX_BYTES = 12 * 1024 * 1024;
const EPHEMERAL = 64;

const norm = (s) => String(s).toLowerCase().replace(/[^a-z0-9]+/g, " ").trim();
const json = (o, status = 200) => new Response(JSON.stringify(o), { status, headers: { "content-type": "application/json" } });
const say = (content) => json({ type: 4, data: { content, flags: EPHEMERAL, allowed_mentions: { parse: [] } } });

function hexToBytes(h) {
  const out = new Uint8Array(h.length / 2);
  for (let i = 0; i < out.length; i++) out[i] = parseInt(h.substr(i * 2, 2), 16);
  return out;
}

async function verified(request, body, publicKey) {
  const sig = request.headers.get("x-signature-ed25519");
  const ts = request.headers.get("x-signature-timestamp");
  if (!sig || !ts || !publicKey) return false;
  const data = new TextEncoder().encode(ts + body);
  for (const alg of [{ name: "Ed25519" }, { name: "NODE-ED25519", namedCurve: "NODE-ED25519" }]) {
    try {
      const key = await crypto.subtle.importKey("raw", hexToBytes(publicKey), alg, false, ["verify"]);
      return await crypto.subtle.verify(alg.name, key, hexToBytes(sig), data);
    } catch (e) { /* try the other name */ }
  }
  return false;
}

function pickTrack(text) {
  const q = norm(text);
  if (!q) return null;
  const exact = TRACKS.find((t) => norm(t) === q);
  if (exact) return exact;
  const part = TRACKS.filter((t) => norm(t).includes(q));
  return part.length === 1 ? part[0] : null;
}

function tidyTime(text) {
  const m = /^\s*(\d{1,3}):([0-5]\d)[.,:](\d{2})\s*$/.exec(String(text));
  if (!m) return null;
  const cs = (+m[1]) * 6000 + (+m[2]) * 100 + (+m[3]);
  if (cs < 3000 || cs > 360000 || cs === 59999) return null;
  return `${+m[1]}:${m[2]}.${m[3]}`;
}

function tidyName(text) {
  const n = String(text || "").replace(/\s+/g, " ").trim();
  if (n.length < 2 || n.length > 40) return null;
  if (/[|@<>]|https?:|www\./i.test(n)) return null;
  return n;
}

function autocomplete(i) {
  const sub = (i.data.options || [])[0] || {};
  const focused = (sub.options || []).find((o) => o.focused);
  if (!focused || focused.name !== "track") return json({ type: 8, data: { choices: [] } });
  const words = norm(focused.value || "").split(" ").filter(Boolean);
  const hits = TRACKS.filter((t) => words.every((w) => norm(t).includes(w))).slice(0, 25);
  return json({ type: 8, data: { choices: hits.map((t) => ({ name: t, value: t })) } });
}

function command(i, env) {
  if (!i.guild_id) return say("Please use this in a server channel, not in a private message.");
  const allowed = String(env.ALLOWED_CHANNELS || "").split(/[\s,;]+/).filter(Boolean);
  if (allowed.length && !allowed.includes(i.channel_id)) {
    return say("Please use this command in " + allowed.map((c) => `<#${c}>`).join(" or ") + ".");
  }
  const sub = (i.data.options || [])[0];
  if (!sub || !["timeattack", "race", "hardcore"].includes(sub.name)) return say("I don't know that command.");
  const o = {};
  (sub.options || []).forEach((x) => { o[x.name] = x.value; });

  const att = (i.data.resolved && i.data.resolved.attachments || {})[o.screenshot];
  if (!att) return say("Attach your in-game screenshot in the **screenshot** box.");
  const ctype = String(att.content_type || "").split(";")[0].toLowerCase();
  if (!IMAGE_TYPES.includes(ctype)) return say("The screenshot must be a PNG, JPG or WEBP picture.");
  if ((att.size || 0) > MAX_BYTES) return say("That picture is too big (12 MB at most).");

  const driver = tidyName(o.driver);
  if (!driver) return say("The **driver** name must be 2 to 40 characters, with no links, @ or | in it.");
  const track = pickTrack(o.track);
  if (!track) return say("I don't know that track. Start typing in the **track** box and pick one from the list.");
  const time = tidyTime(o.time);
  if (!time) return say("The **time** must look like `0:52.43` (minutes:seconds.hundredths), between 0:30.00 and 60:00.00.");

  let caption;
  if (sub.name === "hardcore") {
    caption = [driver, track, "hardcore", time].join(" | ");
  } else {
    const vehicle = VEHICLES.find((v) => v === o.vehicle);
    if (!vehicle) return say("Pick a **vehicle** from the list.");
    if (sub.name === "race") {
      if (!["online", "offline"].includes(o.mode) || !["perks", "no perks"].includes(o.perks)) {
        return say("For a 3-lap race, choose **mode** (Online or Offline) and **perks** (With or Without).");
      }
      caption = [driver, track, vehicle, time, "race", o.mode, o.perks].join(" | ");
    } else {
      caption = [driver, track, vehicle, time].join(" | ");
    }
  }
  return json({
    type: 4,
    data: {
      content: PREFIX + caption + "\n⏳ Waiting to be checked. I look every few minutes, then I'll reply here.",
      embeds: [{ image: { url: att.url }, color: 0xff7a1a }],
      allowed_mentions: { parse: [] },
    },
  });
}

export default {
  async fetch(request, env) {
    if (request.method !== "POST") return new Response("Route 666 times bot: slash command endpoint", { status: 200 });
    const body = await request.text();
    if (!(await verified(request, body, env.DISCORD_PUBLIC_KEY))) return new Response("bad signature", { status: 401 });
    let i;
    try { i = JSON.parse(body); } catch (e) { return new Response("bad request", { status: 400 }); }
    if (i.type === 1) return json({ type: 1 });
    if (i.type === 4) return autocomplete(i);
    if (i.type === 2) return command(i, env);
    return new Response("unsupported", { status: 400 });
  },
};
