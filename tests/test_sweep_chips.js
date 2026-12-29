// Sweep row chip model (static/app.js).
//
// Run via ./run_tests.sh, or directly:  node tests/test_sweep_chips.js
//
// Every sweep row used to come from EDSM, so `sweepChipModel` hardcoded
// `community: "known"`. That stopped being true when uncharted gaps you have
// flown to were promoted into the shell lists: the databases still lack them,
// and a row that claims "known" for one of those is a lie the rest of the UI
// then builds on — the "1st disc ★" chip is suppressed for known systems, so
// the credit for discovering it would silently vanish from the row.

const fs = require("fs");
const path = require("path");

const APP = path.join(__dirname, "..", "static", "app.js");
const src = fs.readFileSync(APP, "utf8");

// `sweepChipModel` is a thin wrapper: it spreads `buildChipModel`, which in
// turn calls `communityStatus`. All three have to be eval'd together or the
// first call throws on a missing dependency, so slice the whole run of them —
// from communityStatus's header comment down to the next unrelated function.
//
// Guard on `end <= start`, not just `end < 0`. These are position markers, and
// the failure that actually happened was both being FOUND but in the wrong
// order (sweepChipModel moved below the comment that used to follow it).
// slice() then returns "", the eval'd IIFE resolves `sweepChipModel` from the
// enclosing scope instead — the very const being declared — and Node reports a
// TDZ error rather than the missing marker.
const start = src.indexOf("// Community status from trustworthy local signals");
const end = src.indexOf("// Saved Spansh routes carry a `status` string");
if (start < 0 || end <= start) {
  console.error("could not locate the chip-model helpers in static/app.js");
  process.exit(1);
}
const { sweepChipModel, communityStatus, toClaim } = eval(`(function () { ${src.slice(start, end)}
  return { sweepChipModel, communityStatus, toClaim };
})()`);

let pass = 0, fail = 0;
function check(name, cond) {
  if (cond) { pass++; } else { fail++; console.log("  FAIL: " + name); }
}

// in_dump null = this install has no id64_names.json (every copy but its
// author's): say "unknown", never "uncharted" and never "to claim".
check("no index: generated name is unknown", communityStatus({ generated_name: true, in_dump: null }) === null);
check("no index: nothing to claim", toClaim({ generated_name: true, in_dump: null }) === false);
check("index lacks it: uncharted", communityStatus({ generated_name: true, in_dump: false }) === "uncharted");
check("index lacks it: to claim", toClaim({ in_dump: false }) === true);
check("index has it: known", toClaim({ in_dump: true }) === false);

// An ordinary EDSM row.
const known = sweepChipModel({ name: "Sol", status: "fully_fss" });
check("EDSM rows are still community-known", known.community === "known");
check("no claim workflow on a known system", known.captured === undefined);
check("no name-confirmed flag on a known system", known.nameConfirmed === false);

// A "known" system (in the community dump) whose arrival-star discoverer on
// file IS you — sweep._community_first resolves this from the cached EDSM
// bodies file, cross-referenced against your commander name. "Known" and
// "you discovered it" are not opposites: the dump usually has it BECAUSE you
// uploaded it. See systemChips in app.js for the "1st: you ★" chip this feeds.
const knownButMine = sweepChipModel({
  name: "Thailooe SL-Q c7-8", status: "fully_fss", community_first: "you",
});
check("community_first carries through for a known system", knownButMine.communityFirst === "you");

// Same, but EDSM's discoverer on file is someone else — genuinely a
// pre-existing community system, not yours.
const knownSomeoneElse = sweepChipModel({
  name: "Sol", status: "unvisited", community_first: "CMDR Someone Else",
});
check("communityFirst carries another commander's name", knownSomeoneElse.communityFirst === "CMDR Someone Else");

// No cached EDSM bodies file for this system yet — community_first is None
// backend-side, and the row must fall back to the plain "known" chip rather
// than claiming (or denying) anyone in particular found it.
const knownUnresolved = sweepChipModel({ name: "Unlooked-up System", status: "unvisited" });
check("no discoverer on file yet reads as unresolved, not unattributed", knownUnresolved.communityFirst === null);

// An uncharted gap you have flown to, honked and scanned. `captured` is now
// computed backend-side (sweep._enrich: honked AND an actual body record) and
// carried through verbatim — sweepChipModel no longer infers it from status,
// since "honked" alone doesn't prove scan data exists (a pre-log survey
// re-honks at Progress=1.0 with zero Scan events).
const mine = sweepChipModel({
  name: "Thailooe SL-Q c7-1", status: "fully_fss", uncharted: true,
  first_discovery: true, first_disc_bodies: 16, captured: true,
});
check("a promoted gap is not called known", mine.community === "uncharted");
check("its scans are captured for the uploader", mine.captured === true);
check("its name came from the journal", mine.nameConfirmed === true);
check("first-discovery credit survives", mine.firstDisc === true);

// Uncharted AND never visited should not claim the scans are captured — the
// only way that row appears is a promotion, but the flag must follow the
// backend's own body-record check, not just any non-"unvisited" status.
const unflown = sweepChipModel({
  name: "X", status: "unvisited", uncharted: true, captured: false,
});
check("an unvisited uncharted row is not 'captured'", unflown.captured === false);

// Honked with no recoverable body data (pre-log survey) must not claim
// "captured" either — this is exactly the gap the old status-only proxy
// missed, and the bug the user hit: a "known" system where they were the
// actual first discoverer of every body.
const preLogHonk = sweepChipModel({
  name: "Y", status: "honked", uncharted: true, captured: false,
});
check("an evidence-free honk is not 'captured'", preLogHonk.captured === false);

console.log(`${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
