# Lighthouse link

[Lighthouse](https://raxxla.app) keeps a list of systems your squad wants. The **Lighthouse** page here fetches that
list, shows what you have on each, and sends one system when you press Send. It can also fill in your profile there,
and your combat bond claims for jobs you are flying on. Code: [lighthouse.py](../lighthouse.py).

## What it does and doesn't do

- Nothing happens by itself, except news of your squad's faction, updates of its systems, sightings of its contacts and your own place for distances, each if you switch that on (below), and looking for the answer after you ask to join a squad. One button press is at most one
  request, except Connect, which also checks for orders, and **Illuminate**, which checks and then sends each thing that is new.
- **Joining a squad** needs no account. You enter the squad's code (from a raxxla.app/join link), see which squad it is and what goes, and press **Ask to Join**:
  your commander name and squadron as the game's journals have them, and this computer's name. Its leader or a co-leader accepts you or not. While Hunter is open
  it asks every 5 minutes what they said. Once you're in, **Finish Joining** opens a page to make your login. It works for 24 hours and only the newest one
  counts. For 15 minutes after that press Hunter looks every 10 seconds, and connects as soon as you have your login. **Take Back** withdraws the request.
- Checking says nothing about where you have been. The comparison is made on this computer.
- You see everything that would go before it goes, unless you press **Illuminate**: that sends without asking, and lists each thing as it goes.
- Never sent: other systems, contacts who are not on your squad's list, chat, credits, raw journals, or your notes on a system (`notes.py`).
- For your squad's faction, only systems where that faction is, or just was: influence, states, wars, who is in control, the powers and how hard they fight for it,
  and when you were there. You press Send or **Illuminate**, or tick **Send automatically**. That starts off, goes off when you change squad,
  and leaves the site alone for 15 minutes after a try that failed.
- **Squad systems** stay up to date. Your visit to a system on the list (the last 60 days, and only if nobody in the squad was there later) says who controls it, influence,
  states, wars, the powers, and when you were there. You press Send or **Illuminate**, or tick **Keep them updated as I fly**: then Hunter sends visits, and your scans
  whenever you know more than you sent, at most once a minute and once in 10 minutes for each system, and asks for the list every 30 minutes. That starts off,
  goes off when you change squad, and leaves the site alone for 15 minutes after a try that failed. A system you delivered on a survey contract never sends its scans by itself.
- **Show distances from me** tells Lighthouse which system you are in as you fly, at most once a minute. Only you can see it there. That starts off, and switching it off,
  or disconnecting your last Hunter, deletes it.
- **Contacts** is your squad's list of commanders: squad, ally, track or wanted. For tracked and wanted ones a report says when and in which system
  you came across them, how (a ship you targeted, a message of theirs in system chat, a fight, or a place you logged by hand on the Contacts page), and from a scan their ship, squadron tag, legal status and
  bounty. It looks back 30 days for a new name. Moments less than an hour apart in one system are one encounter. You press Send, or tick **Watch for them and
  report**: then, while the game runs, Hunter asks for the list every 5 minutes and reports at most once a minute. That starts off, goes off when you change
  squad, and rests for 15 minutes after a try that failed. **Illuminate** sends sightings only while it is on. See `contact_watch.py`.
- For a job, only the cash-ins you tick go (with **Illuminate**, all from that war and system), for that job's faction and with the war you last saw there. Bonds you still hold are shown here only.
- **Pushes** are your squad leader's calls to action. **I'm In** and **I'm Out** tell your squad, and nothing else does. Illuminate never joins one.
- A push for a power counts merits. Once you're in, **Send merits** or **Illuminate** sends your merits in that one system since you joined, the power
  they're for, and who held the system when you last saw it (not if that is over 14 days ago). Never your rank, your total or merits from another system.
  The game doesn't log where merits were earned, so Hunter goes by the system you were in when they arrived.
- A push for a faction (a war, an election, influence or a retreat) counts what you did for that faction in that one system since you joined: combat bonds
  cashed in there, conflict zones fought in, missions and their influence, bounties, trade profit and exploration data at its stations, with a total for each
  day. With it goes how you last saw that system (not if that is over 14 days ago). Bonds you still hold are shown here only. See `faction_work.py`.
- Your profile gets your ship, carrier name and callsign, ranks and career totals. Verified commanders see it.
- Sent only when ticked, and every tick starts off (**Illuminate** goes by what you ticked the last time you sent that thing): where you are, where your carrier is, body notes (`body_notes.py`) and exact deposit locations.
- It refuses to connect or send while `host` lets other computers open this app.
- The key is stored in `lighthouse.json` in your user config folder. **Disconnect** deletes it here and switches it off
  on the website. If a computer is lost, disconnect it at raxxla.app/hunter.
- To switch the whole thing off, add `[providers.lighthouse]` with `enabled = false` to `config.toml`.

## Messages

Every request is `POST https://raxxla.app/api/hunter` with a JSON body holding `v: 1`, `app` (Hunter's own version) and
`action`. A refusal is a 4xx or 5xx with `{error}` in plain words. 426 means this Hunter is too old for Lighthouse: the page then
offers the update, and everything outside Lighthouse goes on working. The oldest one it takes is `OLDEST` in Lighthouse's `api/hunter.js`. The key is only ever in the body, never in the address.

| action | sends | gets |
|---|---|---|
| `connect` | `code`, `commander`, `label` (this computer's name) | `{key, commander}` |
| `squad` | `squad` (its join code) | `{name, handle, game_squadron}` |
| `ask` | `squad`, `commander`, `squadron`, `label` | `{key, name}` |
| `asked` | `key` | `{status}`: `asked`, `in`, `declined`, `connected` or `gone` |
| `welcome` | `key` | `{token}`, for `raxxla.app/welcome#<token>` |
| `take_back` | `key` | `{}` |
| `orders` | `key`, `commander`, `squadron` if you are in one | `{orders: [{id, for, who, system, needs[], note, sent_at, seen_at, in_contract}], jobs: [{id, ref, title, system, side, target, posted_at, war_from, closed_at, rate, rates {any} or {ship, foot}, station, used[], progress {mine, approved, all, goal}}], faction: {squad, name, power, seen: {system: when}}, pushes: [{id, system, title, note, ends_on, started_by, pilots, joined, posts, merits, work}], chat: {all, staff, talks}, board: {jobs: [{id, ref, title, system, side, target, station, ends_on, joined, work: [{kind, item, rate}]}], hidden}}` |
| `send` | `key`, `commander`, `order`, `data` | `{sent_at}` |
| `bonds` | `key`, `commander`, `job`, `data` | `{sent_at}` |
| `faction` | `key`, `commander`, `data` | `{sent_at}` |
| `visits` | `key`, `commander`, `data` | `{sent_at}` |
| `place` | `key`, `commander`, `data`: `{system, position}`, or null to delete it | `{sent_at}` |
| `contacts` | `key`, `commander`, and `data` if there is something to report | `{contacts: {squad, list: [{name, mark, reason, sent}]}}`, and `sent_at` |
| `join` | `key`, `commander`, `push`, `in` (true or false) | `{joined, merits, work}` |
| `merits` | `key`, `commander`, `push`, `data` | `{sent_at, merits}` |
| `work` | `key`, `commander`, `push`, `data` | `{sent_at, work}` |
| `profile` | `key`, `commander`, `data` | `{sent_at}` |
| `disconnect` | `key` | `{}` |

The key from `ask` can do nothing but the three after it. When its owner has a login, `asked` says `connected`, and from then on it is an ordinary key.
The leader's `squadron` in `orders` becomes the squad's in-game name if it has none yet.

`for` is `squad`. Orders with any other value are left out, so Lighthouse can add kinds without breaking this version.
`needs` holds any of `scan`, `map`, `life`, `rings`.

`board` is for the galaxy map: jobs the commander is on (`joined`) and open jobs of their own squad or that it is hired for. `hidden` counts
the other open jobs, whose system only the pilots let in may know.

In `pushes`, only the open ones: `pilots` is how many are in, `posts` how many messages its thread has, and `ends_on` a date or null. The thread
itself stays on the website. A push another squad shared with yours is in the list too, with that squad's name behind `started_by`.

`merits` is only there in a push for a power: `{power, target, total, mine, seen_at, joined_at}`. `total` is what counts toward `target` (or null), `mine` what
you sent, `seen_at` when anyone last saw the system, and `joined_at` when you came in, or null. The `data` that answers it is `raxxla-hunter/merits`,
version 1: `system`, `since`, `merits`, `power` (null if you aren't pledged) and `seen`, which is null or `{seen_at, power, state, progress, reinforced, undermined}`.
A new number replaces the old one.

`work` is only there in a push for a faction: `{faction, counts_in, target, total, mine, seen_at, joined_at}`. `counts_in` is `bonds` for a war and `inf`
otherwise, `mine` your last counts. The `data` that answers it is `raxxla-hunter/work`, version 1: `system`, `faction`, `since`, the counts `bonds`, `ship`, `foot`,
`zones`, `bounties`, `missions`, `inf`, `trade` and `data`, `days` (`[{day, amount}]` of what counts, at most 31) and `seen`, which is null or one system
as `faction` sends it. New counts replace the old ones.

`chat` is how many messages are unread in each room of the squad's chat that you can see, counted up to 100, or null without a squad.
`talks` is the same for talks with other squads, plus the squads that wait for an answer, for a leader or co-leader.
The messages themselves are never sent here.

In a job, every cash-in after `posted_at` counts. One from `war_from` on counts too if it was for the same war: cashed in in the
job's system while that war, against the job's `target`, was running. `rates` is what it pays for each credit of combat bonds: `any`, or `ship` and `foot` (or only one of them), or empty if it does not. `rate` is the same as `rates.any`, for older versions. With a `station`, only bonds cashed in there count. `used` are the times of cash-ins
you already sent, for this job or another. `progress` is in credits of bonds: yours that count, yours the client approved, everyone's, and how many are
wanted or null.

## The system document

`format` is `raxxla-hunter/system-survey`, `version` 1. Anything not known is left out.

- `system`: `name`, `address` (text: too long for a number in a browser), `position`, `from_sol_ly`, `region`, `body_count`, `all_found`,
  `population` (0 when nobody lives there, null when the game never said), `economy`, `government`, `allegiance`, `security`,
  `stations[] {name, type, distance_ls, economy, pads {S, M, L}}`: those you docked at, without when, and never carriers;
  and `colony {score, reasons[] {label, points}, best[] {body, note}, economies[], warnings[]}`: the rating of the colony
  finder ([colonisation_finder.py](../colonisation_finder.py)), or null before a planet was scanned
- `bodies[]`: `id`, `name`, `kind` (`star` or `planet`), `type`, `parent`, `distance_ls`, `gravity_g`, `temperature_k`,
  `pressure_atm`, `radius_m`, `mass` (solar or Earth masses), `landable`, `atmosphere`, `volcanism`, `terraform`, `reserve`,
  `life_signals`, `geo_signals`, `mining_locations`, `value_cr`, `mapped`, `first_discovered`, `first_mapped`, `footfall`,
  `rings[] {name, type, probed, hotspots[] {mineral, count}}`, `life[] {name, status, value_cr}` (`sampled`, `seen` or
  `probe`), `materials[] {name, percent, grade}`, `finds[]`, and `note` when ticked
- `sites[]`: places you landed near, `{body, label, lat, lon}`
- `deposits[]`, when ticked: `{body, name, lat, lon, mineral}`, and since 0.16.1 `location_no`, `span_m`, `area_m2`,
  `rigs[]` (where each rig goes, `[lat, lon]`) and `outline` `{origin, points[], holes[], rigs[], doubts[]}` in metres east and north of `origin`, or null,
  and `fit` `{spacing_m, margin_m, certain}`: how far apart those rigs are at least, and how much further they could be. What you mined there, your survey notes and your verdict stay here
- `pins[]`, up to 2000: `{body, kind, name, lat, lon, ship}`: settlements, biology and geology with coordinates, and where you landed (`landing`, with `ship` true),
  without when. A landing within 3 km of a saved deposit stays out unless the deposits are ticked. See [body_globe.py](../body_globe.py). Lighthouse shows pins to the squad only.

Renaming a field or changing its meaning needs a new `version`, and Lighthouse has to accept it first.

## The commander document

`format` is `raxxla-hunter/commander`, `version` 1. Anything not known is left out. Sending it replaces what was there.

- `about`: `ship`, `ship_name`, `ship_ident`, `carrier_name`, `carrier_callsign`, and when ticked `system`, `carrier_system`
- `ranks`: the journal's rank numbers for `combat`, `trade`, `explore`, `exobiologist`, `soldier`, `cqc`, `federation`, `empire`
- `stats`: `hours`, `systems`, `jumps`, `light_years`, `first_discoveries`, `first_footfalls`, `bio_samples`, `bounties`,
  `combat_bonds`, `tons_mined`. All but `first_discoveries` are the game's own lifetime totals; that one is counted from
  the journals on this computer.

## The bonds document

`format` is `raxxla-hunter/bonds`, `version` 1. It counts on the job at once and becomes a claim there. The client
decides about the pay. Sending more adds to the claim while the client has not looked at it. Code: [bond_ledger.py](../bond_ledger.py).

- `faction`: the side the job is for
- `cash_ins[]`, up to 200: `at` (the game's time, whole seconds, `Z`), `amount`, `system`, `station`, `bonds` (kills since the
  last cash-in), `on_foot` (how many of them), `ship` (how much of `amount` was earned in a ship: all or
  nothing, or an estimate from what the kills were worth when there were both; null when no kill was logged) and `war` as you last saw it before that moment, or null
- `war`: the same as you last saw it: `type` (`war`, `civilwar`, `election`), `status` (`pending`, `active`, `over`), `against`,
  `ours` and `theirs` (days won), `seen_at`, and `final`, which is false when the war was gone before you saw how it ended

With no cash-ins it only tells the job how the war stands.

## The sightings document

`format` is `raxxla-hunter/sightings`, `version` 1, with the `squad` it is for and up to 100 `sightings[]`: `name`, `seen_at` (the last moment of it), `system`, `how`
(`scan`, `chat`, `fight` or `logged`; Lighthouse knows the last one since its file 0035), `ship`, `squadron`, `legal`, `bounty`. The list is in the answer to `orders` too, as `contacts`: null without a squad. `mark` is `squad`,
`ally`, `track` or `wanted`, and `sent` the newest sighting Lighthouse has from this commander. Lighthouse drops anyone who is not tracked or wanted.

## The faction document

`format` is `raxxla-hunter/faction`, `version` 1, with the `faction` it is about and up to 100 `systems[]`. Code:
[faction_watch.py](../faction_watch.py). `faction` in the answer to `orders` is null when the squad has none; `seen` is when
anyone in the squad last saw each system, so only news is sent.

- `system`, `seen_at` (the game's time, up to 90 days ago), `control`, `power`, `power_state`, `powers[]`
- `factions[]`, up to 20: `name`, `influence` (0 to 1), `government`, `allegiance`, and the states `active[]`, `pending[]`, `recovering[]`
- `conflicts[]`: `type` (`war`, `civilwar`, `election`), `status` (`pending`, `active`, `over`), and two `sides[]` with `name`, `won`, `stake`

## The visits document

`format` is `raxxla-hunter/visits`, `version` 1, with up to 100 `systems[]` as in the faction document. `factions[]` is empty where nobody lives, and `position`
`[x, y, z]` is added when known. Only systems from `orders` are in it, and Lighthouse drops any other. `seen_at` in an order is when anyone in the squad was last there,
or null; a Lighthouse without that key takes no visits.

## Trying both apps on one computer

Set `RAXXLA_LIGHTHOUSE_URL` to an address on this computer. Any other address is ignored. The link then goes in
`lighthouse-test.json`, so your real one stays as it is.
