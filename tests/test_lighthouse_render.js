// The Lighthouse page (static/app.js: lighthouseHtml).
//
// Run via ./run_tests.sh, or directly:  node tests/test_lighthouse_render.js

const fs = require("fs");
const path = require("path");
const escSrc = require("./app_escape.js");
const src = fs.readFileSync(path.join(__dirname, "..", "static", "app.js"), "utf8");
const a = src.indexOf("const LH_NEEDS"), b = src.indexOf("async function loadLighthouse()", a);
if (a < 0 || b < 0) { console.error("could not locate lighthouseHtml in static/app.js"); process.exit(1); }
const { draw, lhState, lhNews, lhPlan, lhLitRows, lhLitEnd } = new Function(`${escSrc}; const tsShort = (s) => s, ctAgo = (s) => "ago " + s; const UPDATE_BUSY = ["checking", "downloading", "installing"]; const RANK_ORDER = ["Explore", "Combat"], RANK_LABEL = { Explore: "Exploration", Combat: "Combat" }, rankName = (k, i) => "rank " + i; ${src.slice(a, b)} return { draw: lighthouseHtml, lhState, lhNews, lhPlan, lhLitRows, lhLitEnd };`)();

let pass = 0, fail = 0;
function check(name, cond) { if (cond) { pass++; } else { fail++; console.log("  FAIL: " + name); } }
const st = (over) => ({ ...lhState, ...over });
const bad = '<img src=x onerror="1">';
const order = { id: "o1", who: bad, system: bad, note: bad, needs: ["scan", "life"], sent_at: null, newer: false, in_contract: false,
  have: { scan: [3, 3], map: [0, 2], life: [0, 0], rings: [0, 0] } };
const page = (over = {}, o = [order]) => ({ connected: true, commander: bad, blocked: null, checked_at: "now", site: "https://raxxla.app", orders: o, ...over });
const doc = { system: { stations: [{}], colony: { score: 41.5 } }, bodies: [{ name: bad, mapped: true }], sites: [], note: bad };

check("asks for a code when not connected", draw(page({ connected: false }), st()).includes('id="lh-code"'));
check("says why when it can't connect", !draw(page({ connected: false, blocked: "Because." }), st()).includes("lh-code"));

const joins = (ask, more) => draw(page({ connected: false, commander: bad, ask }), st(more));
const asked = (status) => ({ squad: bad, commander: bad, squadron: bad, status, asked_at: "then" });
check("a squad's code finds the squad before anything goes", joins(null).includes('id="lh-squad"') && joins(null).includes('data-lh="squad"') && !joins(null).includes('data-lh="ask"'));
const seen = joins(null, { found: { name: bad, handle: "DEMO", commander: "Testcmdr", squadron: "" } });
check("asking shows what goes", seen.includes('data-lh="ask"') && seen.includes("CMDR Testcmdr") && seen.includes("none</span>") && !seen.includes("lh-squad"));
check("waiting shows only that", joins(asked("asked")).includes('data-lh="asked"') && joins(asked("asked")).includes('data-lh="take_back"') && !joins(asked("asked")).includes("lh-code") && !joins(asked("asked")).includes("Finish Joining"));
check("in: one step left", joins(asked("in")).includes("Finish Joining") && joins(asked("in")).includes("You're In") && joins(asked("in"), { finish: "https://raxxla.app/welcome#x" }).includes('href="https://raxxla.app/welcome#x"'));
check("turned down: says so, and you can ask another", joins(asked("declined")).includes("turned you down") && joins(asked("declined")).includes('id="lh-squad"') && joins(asked("declined")).includes('id="lh-code"') && joins(asked("gone")).includes("no longer has"));
check("joining is escaped", [seen, ...["asked", "in", "declined", "gone"].map((s) => joins(asked(s), { msg: bad, at: "join", finish: bad }))].every((h) => !h.includes("<img")));

// Buttons say what they are doing, and the answer shows beside the button.
const busy = draw(page(), st({ busy: true, doing: "check" }));
check("checking looks like checking", busy.includes("Checking…") && busy.includes('aria-busy="true"') && !draw(page(), st()).includes("Checking…"));
check("nothing else can be pressed meanwhile", !/<button(?![^>]* disabled)[^>]*>/.test(busy));
const told = (at) => draw(page(), st({ msg: "Told you.", at }));
check("the answer sits in the block it belongs to", told("o1").indexOf("Told you.") > told("o1").indexOf("Squad Systems") && told("link").indexOf("Told you.") < told("link").indexOf("My Jobs"));
const was = { orders: [{ id: "a" }], jobs: [], faction: null };
check("says what a check brought", lhNews(was, was) === "Checked. Nothing new."
  && lhNews(was, { orders: [{ id: "b" }, { id: "c" }], jobs: [{ id: "j" }], faction: { name: "Us" } }) === "New: 2 systems, 1 job. Gone: 1 system. Squad faction: Us.");

const html = draw(page(), st());
check("offers to send, once there are scans", html.includes('data-lh-open="o1"') && !draw(page({}, [{ ...order, have: null }]), st()).includes('data-lh-open="o1"'));
check("counts what you have", html.includes("3 / 3") && html.includes("none here") && html.includes("Ready to send") && html.includes("1 to send"));
const sent = (newer) => draw(page({}, [{ ...order, sent_at: "then", newer }]), st());
check("sent systems say whether they are up to date", sent(false).includes("Up to date") && sent(true).includes("New data") && !sent(false).includes("to send"));
check("no Send button before the review", !html.includes('data-lh="send"') && !draw(page(), st({ open: "o1" })).includes('data-lh="send"'));
check("the review shows all of it", draw(page(), st({ open: "o1", doc })).includes('data-lh="send"') && draw(page(), st({ open: "o1", doc })).includes("raw data") && draw(page(), st({ open: "o1", doc })).includes("41.5"));
check("warns about a contract system", draw(page({}, [{ ...order, in_contract: true }]), st({ open: "o1", doc })).includes("survey contract") && !draw(page(), st({ open: "o1", doc })).includes("survey contract"));

const spotted = (over) => page({ contacts: { squad: bad, on: false, news: 2, sent_at: null, problem: null, list: [{ name: bad, mark: "ally", reason: bad, met: null }, { name: "Pirate", mark: "wanted", reason: "", met: { system: bad, seen_at: "then" } }, { name: "Odd", mark: bad, reason: "", met: null }], ...over } });
const book = draw(spotted(), st());
check("contacts: wanted first, escaped, and when you last saw them", book.indexOf(">Wanted<") < book.indexOf(">Ally<") && !book.includes("<img src=x") && book.includes("ago then") && book.includes("never"));
check("contacts: watching starts off, and sends only after a review", !/id="lh-spot" checked/.test(book) && /id="lh-spot" checked/.test(draw(spotted({ on: true }), st())) && book.includes('data-lh-open="sightings"') && !book.includes('data-lh="sightings"'));
const seenDoc = { sightings: [{ name: bad, system: bad, seen_at: "then", how: "scan", ship: bad, squadron: bad, legal: bad, bounty: 1234 }] };
check("contacts: the review lists it all, escaped", draw(spotted(), st({ open: "sightings", doc: seenDoc })).includes('data-lh="sightings"') && /1.?234 CR/.test(draw(spotted(), st({ open: "sightings", doc: seenDoc }))) && !draw(spotted(), st({ open: "sightings", doc: seenDoc })).includes("<img src=x"));
const flown = (v, p) => page({ visits: { news: [{ system: bad, seen_at: "then" }], on: false, problem: null, ...v }, place: { on: false, problem: null, ...p } });
const keep = draw(flown(), st());
check("squad systems: both switches start off, and visits go only after a review", !/id="lh-(keep|place)" checked/.test(keep) && keep.includes('id="lh-keep"') && keep.includes('id="lh-place"') && keep.includes('data-lh-open="visits"') && !keep.includes('data-lh="visits"'));
check("squad systems: on, and what went wrong", /id="lh-keep" checked/.test(draw(flown({ on: true, problem: bad }), st())) && /id="lh-place" checked/.test(draw(flown({}, { on: true, problem: bad }), st())) && !draw(flown({ problem: bad }, { problem: bad }), st()).includes("<img src=x"));
check("squad systems: the review lists the visits, escaped", draw(flown(), st({ open: "visits", doc: { systems: [{ system: bad, seen_at: "then" }] } })).includes('data-lh="visits"') && !draw(flown(), st({ open: "visits", doc: { systems: [{ system: bad, seen_at: "then" }] } })).includes("<img src=x"));
check("illuminate sends visits", lhPlan({ ...flown(), orders: [] }).some((s) => s.action === "visits" && s.done === "1 system"));
check("contacts: nothing on a Lighthouse without a list", !html.includes("lh-spot"));
const planned = (over) => lhPlan({ ...spotted(over).valueOf(), orders: [], profile: null }).map((s) => s.action);
check("contacts: Illuminate sends sightings only while watching", planned({}).length === 0 && planned({ on: true }).join() === "sightings");
check("contacts: a check says who is new", lhNews({ ...was, contacts: null }, { ...was, contacts: { list: [{ name: "A" }] } }) === "New: 1 contact.");

const up = { app: true, status: "available", newer: { version: bad }, error: bad };
const old = (update, over) => draw(page({ too_old: true, ...over }), st({ update }));
check("too old: the update is right there, and escaped", old(up).includes('data-update="install"') && !old(up).includes("<img src=x") && old(up, { connected: false }).includes('data-update="install"'));
check("too old: looks for one if none is known", old({ ...up, newer: null }).includes('data-update="check"') && / disabled>Working/.test(old({ ...up, status: "downloading" })));
check("too old: run from the code, it links instead", old({ ...up, app: false }).includes("raxxla.app/hunter") && !old(undefined).includes("data-update"));
check("not too old: not a word", !html.includes("too old"));

const about = { ship: bad, ship_name: bad, carrier_name: bad, carrier_callsign: bad };
const mine = { about, ranks: { explore: 9, combat: 0 }, stats: { systems: 1234 } };
const now = { about: { ...about, system: "Sol", carrier_system: bad }, ranks: {}, stats: {} };
const prof = (over = {}, d = mine) => draw(page({ profile: { now, changed: null } }), st({ open: "profile", doc: d, ...over }));
const state = (profile_at, changed) => draw(page({ profile_at, profile: { now, changed } }, []), st());
check("the profile is reviewed before it goes", html.includes('data-lh-open="profile"') && !html.includes('data-lh="profile"') && prof().includes('data-lh="profile"'));
check("the profile says whether it is up to date", state(null, null).includes("Not sent") && state("then", []).includes("Up to date")
  && state("then", ["ship", "career"]).includes("Out of date") && state("then", ["ship", "career"]).includes("Changed: ship, career numbers.") && state("then", null).includes("Unknown"));
check("the profile review lists ranks and career", prof().includes("Exploration") && prof().includes("rank 9") && !prof().includes(">Combat<") && /1.?234/.test(prof()));
check("location starts off", !prof().includes(" checked>") && prof({ location: true }).includes('data-lh-extra="location" checked>'));
check("a system being reviewed is not taken for a profile", !draw(page(), st({ open: "o1", doc })).includes('data-lh="profile"'));

const war = { type: "war", status: "over", against: bad, ours: 4, theirs: 1, final: true, seen_at: "then" };
const cash = (at, more = {}) => ({ at, amount: 1500, counts: 1500, why: null, ship: 1000, system: bad, station: bad, bonds: 3, on_foot: 1, here: true, used: false, war, ...more });
const job = { id: "j1", ref: bad, title: bad, system: bad, side: bad, target: bad, rates: { any: 5 }, station: "", closed_at: null, progress: { mine: 1500, approved: 0, all: 4000, goal: 8000 }, war, used: [],
  pending: { bonds: 2, on_foot: 2, amount: 900 }, cash_ins: [cash("a"), cash("b", { here: false, war: null }), cash("c", { used: true })] };
const work = (over = {}, more = {}) => draw(page({ jobs: [{ ...job, ...over }] }), st(more));
const claim = work({}, { open: "job:j1", picked: ["a"], doc: { cash_ins: [cash("a")], war } });
check("a job shows held bonds and the score, and sends nothing yet", work().includes("900 CR") && work().includes("2 on foot") && work().includes("4 – 1") && work().includes("War over") && work().includes('data-lh-open="job:j1"') && !work().includes('data-lh="bonds"'));
check("ready to send leaves out what was sent", /Ready to Send<\/div><div class="ds-value">3.?000 CR/.test(work()));
check("your part, the total and the goal", /You Added.*?1.?500 CR.*?counted, not approved yet/.test(work()) && /Job Total.*?4.?000 CR.*?width:50%.*?of 8.?000 CR/.test(work())
  && work({ progress: { mine: 5, approved: 5, all: 5, goal: null } }).includes("approved") && work({ progress: { mine: 5, approved: 5, all: 5, goal: null } }).includes("everyone together") && !work({ progress: null }).includes("You Added"));
check("only unused cash-ins can be ticked", claim.includes('data-lh-cash="a" checked') && claim.includes('data-lh-cash="b">') && !claim.includes('data-lh-cash="c"'));
check("odd cash-ins are pointed out", claim.includes("In &lt;img") && claim.includes("No war seen"));
check("the total is what is ticked", /Sends <strong>1.?500 CR<\/strong> from 1 cash-in and the war score/.test(claim));
check("nothing ticked and no war: no Send", /data-lh="bonds"[^>]* disabled/.test(work({ war: null }, { open: "job:j1", doc: { cash_ins: [], war: null } })));
check("a job that does not pay for bonds can still get the score", work({ rates: {} }).includes("Send war score") && !work({ rates: {}, war: null }).includes('data-lh-open="job'));
const split = { rates: { ship: 2, foot: 7 }, station: bad, cash_ins: [cash("a", { counts: 1000 }), ...["station", "kind", "unknown"].map((why) => cash(why, { counts: 0, why }))] };
const splitting = work(split, { open: "job:j1", picked: ["a"], doc: { cash_ins: [cash("a")], war } });
check("the rates and the station are shown", splitting.includes("2:1 in a ship, 7:1 on foot") && splitting.includes("cash in at &lt;img") && work().includes("5:1") && !work().includes("cash in at"));
check("what does not count says why and cannot be ticked", /1.?000 CR<\/div>/.test(splitting) && splitting.includes("1 cash-in, 3 do not count") && ["Not cashed in at", "No kills logged"].every((t) => splitting.includes(t))
  && ["station", "kind", "unknown"].every((why) => splitting.includes(`data-lh-cash="${why}" disabled`)) && /Sends <strong>1.?000 CR/.test(splitting) && splitting.includes("about 1"));
check("nothing that counts: only the war to send", work({ ...split, cash_ins: split.cash_ins.slice(1) }).includes("Send war score"));
check("no screenshot is asked for, and the job is a click away", !/screenshot/i.test(claim) && claim.includes("counts at once") && work().includes('href="https://raxxla.app/jobs/j1"'));

const fac = { name: bad, squad: bad, power: bad, auto: false, news: [{ system: bad, seen_at: "then" }], sent_at: bad, problem: null };
const side = (over = {}, more = {}) => draw(page({ faction: { ...fac, ...over } }, []), st(more));
const sending = side({}, { open: "faction", doc: { systems: [{ system: bad, seen_at: bad }] } });
check("sending by itself starts off", side().includes('id="lh-auto"') && !side().includes('id="lh-auto" checked') && side({ auto: true }).includes('id="lh-auto" checked'));
check("the faction's systems are shown before they go", side().includes('data-lh-open="faction"') && !side().includes('data-lh="faction"') && sending.includes('data-lh="faction"') && sending.includes("ago &lt;img"));
check("no news, nothing to send", !side({ news: [] }).includes('data-lh-open="faction"') && side({ news: [] }).includes("Up to date"));
check("a sending problem shows", side({ problem: "Offline." }).includes("Not sending") && side({ problem: "Offline." }).includes("Offline."));
const hint = draw(page({ faction: null, squadron_faction: 'A & "B"' }), st());
check("without one, it links to squad settings", hint.includes('/squads?faction=A%20%26%20%22B%22"') && !draw(page({ faction: null, squadron_faction: null }), st()).includes("Squad Faction"));
const call = { id: "p1", system: bad, title: bad, note: bad, started_by: bad, ends_on: bad, pilots: 1, posts: 2, joined: false };
const calls = (over = {}, more = {}) => draw(page({ pushes: [{ ...call, ...over }] }, []), st(more));
check("a push can be joined, and left", calls().includes('data-lh-join="p1" class="lh-main"') && calls().includes("I'm In") && calls({ joined: true }).includes("I'm Out") && calls({ joined: true }).includes("You are in"));
check("a push links to its thread", calls().includes('href="https://raxxla.app/squads/pushes/p1"') && calls().includes("2 messages"));
check("joining says so on that push", calls({}, { busy: true, doing: "push:p1" }).includes("Sending…") && calls({}, { msg: "You are in.", at: "push:p1" }).includes("✓ You are in."));
const goal = { power: bad, target: 1000, total: 250, mine: null, seen_at: null, joined_at: "then" };
const ready = { merits: 60, power: bad, more: true, look: true };
const power = (over = {}, more = {}) => calls({ joined: true, merits: goal, ready, ...over }, more);
check("a push for a power shows how far it is", power().includes("<strong>250</strong> of 1,000") && power().includes("width:25.0%") && !power({ merits: { ...goal, target: null } }).includes("pp-meter") && power({ merits: { ...goal, total: 5000 } }).includes("width:100.0%"));
check("merits are offered once you are in", power().includes('data-lh-open="push:p1"') && power().includes("Send 60 merits") && !calls({ merits: goal }).includes("data-lh-open=\"push:") && calls({ merits: goal }).includes("I&#39;m In and Hunter counts") && !calls().includes("lh-merits"));
check("nothing new, no button", !power({ merits: { ...goal, mine: 60 }, ready: { ...ready, more: false, look: false } }).includes("data-lh-open=\"push:") && power({ ready: { ...ready, more: false } }).includes("Send who holds it"));
const goes = { system: bad, since: bad, merits: 60, power: bad, seen: { power: bad, state: bad, seen_at: bad } };
const review = power({}, { open: "push:p1", doc: goes });
check("everything is shown before it goes", review.includes('data-lh="merits"') && review.includes("Held By") && !review.includes("listed apart") && power({}, { open: "push:p1", doc: { ...goes, power: "Else", seen: null } }).includes("listed apart") && !power({}, { open: "push:p2", doc: goes }).includes('data-lh="merits"'));
const cause = { faction: bad, counts_in: "bonds", target: 1000, total: 250, mine: null, seen_at: null, joined_at: "then" };
const deeds = { bonds: 60, ship: 40, foot: 20, zones: 2, bounties: 0, missions: 1, inf: 3, trade: 0, data: 0 };
const found = { work: deeds, held: 500, more: true, look: true };
const effort = (over = {}, more = {}) => calls({ joined: true, work: cause, ready: found, ...over }, more);
check("a push for a faction shows how far it is, and what you hold", effort().includes("<strong>250 CR</strong> of 1,000 CR") && effort().includes("width:25.0%") && effort().includes("<strong>500 CR</strong> in bonds") && !effort({ ready: { ...found, held: 0 } }).includes("You hold"));
check("the work is offered once you are in", effort().includes("Send 60 CR") && effort({ ready: { ...found, work: { ...deeds, bonds: 0 } } }).includes("Send my work") && effort({ ready: { ...found, more: false } }).includes("Send how it stands")
  && !effort({ ready: { ...found, more: false, look: false } }).includes('data-lh-open="push:') && calls({ work: cause }).includes("I&#39;m In and Hunter counts") && effort({ work: { ...war, counts_in: "inf" } }).includes("Send 3 INF"));
const whole = { system: bad, faction: bad, since: bad, ...deeds, days: [], seen: { seen_at: bad, factions: [{ name: bad, influence: 0.314 }], conflicts: [{ sides: [{ name: bad, won: 2 }, { name: bad + "x", won: 1 }] }] } };
const shownAll = effort({}, { open: "push:p1", doc: whole });
check("all the work is shown before it goes", shownAll.includes('data-lh="work"') && shownAll.includes("about 40 CR by ship") && shownAll.includes("31.4% influence") && !shownAll.includes("Bounties</") && effort({}, { open: "push:p1", doc: { ...sent, seen: null } }).includes('data-lh="work"'));
check("work goes with Illuminate, only when there is news", JSON.stringify(lhPlan(page({ profile_at: "then", profile: { now, changed: [], shown: {} }, faction: null, jobs: [], pushes: [{ ...call, work: cause, ready: found }, { ...call, id: "p2", work: cause, ready: { ...found, more: false, look: false } }] }, [])).map((s) => [s.action, s.body, s.done])) === '[["work",{"push":"p1"},"60 CR"]]');
check("without pushes there is no block", !html.includes("Pushes") && lhNews(was, { ...was, pushes: [{ id: "a" }, { id: "b" }] }) === "New: 2 pushes.");
const talk = (chat) => draw(page({ chat }, []), st());
check("the chat shows how many are unread, and a link", talk({ all: 2, staff: 1, talks: 1 }).includes("4 unread") && talk({ all: 100 }).includes("99+ unread") && talk({ all: 0 }).includes("all read")
  && talk({ all: 0 }).includes('href="https://raxxla.app/squads/chat"') && !talk(null).includes("Squad Chat"));
check("new messages are news, read ones are not", lhNews(was, { ...was, chat: { all: 2 } }) === "New: 2 unread messages." && lhNews({ ...was, chat: { all: 2 } }, { ...was, chat: { all: 0 } }) === "Checked. Nothing new.");
// Illuminate: what goes, in one press.
const plan = (over = {}, o = []) => lhPlan(page({ profile_at: "then", profile: { now, changed: [], shown: { location: true } }, faction: { ...fac, news: [] }, jobs: [], ...over }, o));
const done = { war_sent: "then", cash_ins: [cash("a", { used: true })] };
const does = (steps) => steps.map((s) => [s.action, s.body]);
check("nothing new, nothing to send", plan({ jobs: [{ ...job, ...done }] }, [{ ...order, sent_at: "then" }, { ...order, have: null }]).length === 0);
check("the faction and the profile go when they are news", JSON.stringify(does(plan({ faction: { ...fac, news: Array(101).fill({}) }, profile: { now, changed: ["ship"], shown: { location: true } } })))
  === JSON.stringify([["faction", undefined], ["profile", { location: true }]]) && plan({ faction: { ...fac, news: Array(101).fill({}) } })[0].times === 2);
check("a system goes with what was ticked last time", JSON.stringify(does(plan({}, [{ ...order, sent_at: "then", newer: true, extras: { notes: true } }]))) === '[["send",{"notes":true,"order":"o1"}]]');
const kept = plan({}, [{ ...order, in_contract: true }]);
check("a system a client is paying for never goes by itself", kept.length === 1 && kept[0].skip && !kept[0].action);
check("a claim takes the cash-ins from the war, and only new ones start it", JSON.stringify(does(plan({ jobs: [job] }))) === '[["bonds",{"job":"j1","cash_ins":["a"]}]]'
  && JSON.stringify(does(plan({ jobs: [{ ...job, ...split }] }))) === '[["bonds",{"job":"j1","cash_ins":["a"]}]]'
  && plan({ jobs: [{ ...job, ...done }] }).length === 0);
check("merits go with Illuminate, only when there is news", JSON.stringify(does(plan({ pushes: [{ ...call, merits: goal, ready }, { ...call, id: "p2", merits: goal, ready: { ...ready, more: false, look: false } }, call] }))) === '[["merits",{"push":"p1"}]]');
check("a new score goes without touching the claim", JSON.stringify(does(plan({ jobs: [{ ...job, ...done, war_sent: "before" }] }))) === '[["bonds",{"job":"j1","cash_ins":[]}]]');
const ended = lhLitEnd, ok = { state: "ok" }, no = { state: "bad" };
check("the end says how it went", ended([ok]).includes("Already shining") && ended([ok, ok, { state: "skip" }]).includes("1 report sent.") && ended([ok, ok, no]).includes("Partly lit") && ended([no]).includes("No signal"));
check("bonds already sent are not urgent", !work({ ...done }).includes('data-lh-open="job:j1" class="lh-main"') && work().includes('data-lh-open="job:j1" class="lh-main"'));
check("everything is escaped", [calls(), power(), review, lhLitRows([{ name: bad, state: "wait" }]), side({ problem: bad }), sending, draw(page({ faction: null, squadron_faction: bad }), st()), work({ closed_at: bad }), claim, prof(), prof({ busy: true }), state(bad, [bad]), draw(page({ connected: false }), st({ msg: bad })), html, draw(page(), st({ open: "o1", doc, msg: bad, at: "o1" }))].every((h) => !h.includes("<img")));
console.log(`lighthouse page: ${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
