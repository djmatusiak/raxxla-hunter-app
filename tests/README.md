# Tests

```bash
./run_tests.sh                       # everything
python3 -m unittest tests.test_diskcache -v    # one module
```

**Stdlib `unittest` only — no pip install, no venv.** A fresh clone with nothing but
`python3` can run the suite, which matters because this app is meant to be handed to
squadmates.

## Two invariants the suite exists to enforce

**1. No test touches the network.** `support.no_network()` replaces `urllib.request.urlopen`
with something that records the attempt and raises, so *"this path is frugal"* is an
assertion rather than a code-review convention. `support.fake_network()` proves the
opposite direction — that an explicit fetch really does reach out — without contacting
EDSM or Spansh.

**2. No test touches real data.** `support.isolated_app()` redirects every `CACHE_DIR` to a
temp directory and injects a fixture model in place of `parse_all()`. Nothing reads your
journals or `cache/edsm/`.

> This second rule is not theoretical. During development a write-path test stubbed the
> network but ran against the live cache directory — the canned empty response overwrote a
> real 469-system cached sphere, which then cost a live API refetch to restore. If you add a
> test that can reach a *writing* code path, route it through `isolated_app()`.

## What's covered

| Module | Guards |
|---|---|
| `test_diskcache.py` | Age informs but never gates; ancient documents still served; legacy (pre-envelope) files fall back to mtime and are flagged `approximate`; timestamps survive an mtime rewrite (backup/rsync); corrupt and absent files read as *nothing*, never as *stale* |
| `test_network_intent.py` | Cache-only is the default; **walks the whole route table** so a route added later is covered automatically; the SSE/live path never fetches; `cached_only` vetoes `refresh`; explicit `fetch=1` still works; `unchecked` ("we never asked") stays distinct from *not found* |
| `test_first_discovery.py` | Re-flying a system you discovered **and sold** does not erase your credit — `WasDiscovered` means "sold to Universal Cartographics", and it flips true when *you* sell. Both the system verdict and per-body flags lock to the earliest scan |
| `test_sort.js` | Shared list-sorting logic. The behaviour that matters is that **unknowns sort last in both directions** — a missing distance is not zero and a missing score is not the worst score, so incomplete rows must never lead a list and look deliberately ranked. Run by `run_tests.sh` when node is present; skipped otherwise, since the app itself needs no JS runtime |
| `test_dom_contract.js` | Every `dataset.foo` the JS reads has a matching `data-foo=` in some template. Exists because a dashboard card was rendered with `data-goto=` while its handler read `dataset.key` — nothing threw, `dataset.key` was just `undefined`, and every card opened `/api/dashboard/undefined`. With no framework and no type checker, a template and its handler are joined only by a string |
| `test_sweep_resilience.py` | A non-dict Spansh payload degrades instead of 500ing the sweep; a year-old cached sphere still builds |
| `test_sweep_gaps.py` | An "uncharted" gap must not over-claim: a system in the local Spansh dump is excluded, and the label is "likely uncharted" because EDSM's sphere query is coordinate-indexed and can't see name-only discovery records — which is why Boxel 3D (a per-system name lookup) is the authoritative check |
| `test_body_value.py` | **Ground truth from EDDiscovery + the game.** Exploration value per body to the credit, including the 1.3× payout rebalance, the 500-cr floor sitting *before* the map multiplier, and credit truncation. A failure means the formula drifted from the game — verify against the game, never tune a constant |
| `test_bio_value.py` | **Ground truth from a real Vista Genomics sale.** Species base values and the ×5 first-log multiplier; the whole-system base (16,857,600) and first-log total (84,288,000) matched the game exactly |
| `test_sold_tracking.py` | `was_discovered` is locked to the first scan, so it answers "was anyone ahead of me", not "have I cashed this in". Selling marks earlier scans sold; scans *after* a sale are unsold again — otherwise banked credits are reported as still claimable forever |
| `test_carrier.py` | `CarrierLocation` fires for every carrier you can see. Position matches on identity (`CarrierID`/`CarrierType`), never recency — a squadron carrier was placing the commander's own 2,834 ly off |
| `test_signal_attribution.py` | Elite writes a destination's signals *before* the `FSDJump` that names it, so signals are buffered by their own `SystemAddress` and resolved in a post-pass. USS drops carry no address, so they're counted during the pass and applied after |
| `test_config.py` | Per-install resolution: defaults → auto-detect → `config.toml` → `RAXXLA_*`. Provider enable/disable is *honoured*, the global kill switch vetoes everything, `describe()` never leaks an API key, and **every route answers 200 on a fresh install with no game, journals or cache** |
| `test_dashboard.py` | Denominator honesty: `complete` / `reported` / `none`. A percentage only where the set is genuinely finite — a community catalogue is a *reported floor*, and inventing a total in an app built to say what you have and haven't found is the worst possible bug. Card headline and row list are asserted equal |
| `test_green_giants.py` | GGGs are a rendering bug, not a body class — catalog-only, never scan-derived, and the response must keep saying so. Plus the gas-giant classes with no green example ever reported |
| `test_gec_ratings.py` | The GEC is curated and human-rated; the importer was dropping `avg_stars`/`votes`/`rare` entirely. Ratings survive ingestion and the POI list leads with them |
| `test_rarity.py` | "Notable" must be a count of real finds, not a rating. Guards two false-positive classes: ordinary multi-star architecture is not a sight, and an asteroid belt is not a ring (the filter must test class **and** name) |
| `test_naming_list.py` | Distances use the real `StarPos` where known (an id64 decode fixes the *boxel*, which put Sol 33 ly from Sol), and `in_dump` absence is not evidence the community lacks a record |

## Adding tests

Anything that can reach the network or write a cache file must go through `tests/support.py`.
Prefer asserting on observable behaviour through a route or public function over poking at
internals, so the tests survive the gateway refactor in issue #1.
