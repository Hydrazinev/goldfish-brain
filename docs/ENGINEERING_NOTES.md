# Engineering notes (full detail)

> Moved here from CLAUDE.md to keep the always-loaded instructions short. CLAUDE.md links to this file.


> The app is **Goldfish Brain** everywhere: public GitHub repo `goldfish-brain`, MIT, site in `site/` (hosted on Vercel: goldfish-brain.vercel.app), one-command `./install.sh`. Names: Xcode target/module `GoldfishBrain`, product `Goldfish Brain.app`, Keychain service `goldfish-brain`, env vars `GOLDFISHBRAIN_*`, database `data/goldfish-brain.db`, logs `~/Library/Logs/GoldfishBrain`, app data `~/Library/Application Support/GoldfishBrain`. Never put personal data in the repo (it is public): `.env`, `data/` DB/config/feedback/eval, `mac/Config/Local.xcconfig` are git-ignored.

## What This Project Is

Goldfish Brain is a macOS app (personal use, owner watches Netflix in Chrome) that identifies TV show characters using face recognition. Press ⌘⇧X while watching: it screenshots the screen, detects faces, looks up characters, and shows a "dossier" paper-card popup with name, actor, story notes and "Also in" credits — with spoiler protection by the viewer's season/episode. The shipping shell is the native Swift app in `mac/`; it supervises the Python engine (`src/server.py`, port 8000). The older PyObjC shell (`src/desktop_app.py`, `./start.sh`) still works but is legacy. Never run both at once (same port + hotkey).

## Architecture

```
src/
  desktop_app.py       — PyObjC macOS app: menu bar icon, setup wizard, overlay popup
  server.py            — FastAPI REST API (port 8000): /identify, /load-show, /health
  recogniser.py        — InsightFace buffalo_l face detection + embedding
  database.py          — SQLite wrapper (data/goldfish-brain.db): shows, characters, arcs
  ingest.py            — Downloads actor photos from TMDB, builds FAISS index
  populate_metadata.py — Claude (via llm.py) writes character notes per episode, grounded in TMDB episode summaries; new shows run it on Sonnet 5.5 (GOLDFISHBRAIN_NOTES_MODEL overrides), Watch Buddy stays on Haiku 5.5
  setup_show.py        — CLI to add a new show (TMDB scrape + ingest + populate)
  buddy.py             — Watch Buddy: BuddyListener audio thread, Claude vision call (via llm.py), TTS
  llm.py               — the one place that calls Claude (claude-haiku-5-5 default, effort low; per-model thinking via _thinking_for; structured outputs via ask_json(schema=))
  actor_credits.py     — TMDB actor filmography cache ("Also in"), cached per actor in the DB
  episode_lookup.py    — find_season(): which season an episode title/number belongs to (TMDB)
  chrome_scripts.py    — AppleScript/JS snippets to read the Netflix tab (episode detection)
  static_files.py      — NoCacheStaticFiles (web UI must never be served from WKWebView cache)
  edit_menu.py         — Edit menu for the legacy PyObjC window
  ask.py               — (new) ⌘⇧E "Ask": spoiler-safe answer about the current scene (Sonnet 5.5); `mode: "react"` = ⌘⇧R Watch Buddy reaction (persona from config.json `buddy`, last 3 kept in memory, tests/test_react.py)
  config_store.py      — atomic config.json writes (refuses unreadable files), .env parsing, per-show positions
  keystore.py          — API keys in macOS Keychain (service "goldfish-brain"), env / .env fallback
  key_check.py         — validates TMDB / Anthropic keys with one cheap request
  api_routes.py        — /api/* JSON for the web UI (state, keys, search, add-a-show job, position, buddy)
  show_jobs.py         — background "add a show" runner; parses @@GOLDFISHBRAIN JSON events from ingest/populate
  job_events.py        — emit()/parse_line() for those structured progress events
  messages.py          — plain-language error text for the hotkey path
  ui_window.py         — native WKWebView window (falls back to the browser) for the web UI
  ui/                  — the web UI (index.html, app.js, style.css), served by FastAPI at /ui/

tests/               — pytest suite (run: venv/bin/pytest tests/ -q, ~280+ tests): test_bugfixes, test_api, test_show_jobs, test_llm, test_keys, test_positions, test_messages, test_buddy, test_database, test_populate, test_progress, test_static, test_episode_lookup, test_actor_credits, test_identify_also_in, test_notes_db, test_notes_api (+ test_ask, test_relationships, test_feedback, test_recognition_* when present)

data/
  goldfish-brain.db            — SQLite database
  config.json          — Current show/season/episode + buddy persona settings
  shows/<show_id>/
    embeddings.faiss   — FAISS vector index of all character face embeddings
    raw/<character_id>/— Actor photos downloaded from TMDB (tmdb_profile.jpg, etc.)
```

## Setup (Fresh Clone)

```bash
python3 -m venv venv
venv/bin/pip install -r requirements.txt
# InsightFace downloads buffalo_l model to models/ on first run (~1GB)
```

## Running the App

```bash
# One command — the desktop app embeds the API server (uvicorn daemon thread
# started in main(), desktop_app.py). Run from Terminal.app, not VSCode.
./start.sh        # or: venv/bin/python src/desktop_app.py

# Server standalone (only for API debugging without the app)
venv/bin/python src/server.py

# Populate arc data for a show (run once per show after setup)
venv/bin/python src/populate_metadata.py --show breaking-bad --all-episodes
```

## Changing Current Episode

Edit `data/config.json` manually — no CLI for this:
```bash
echo '{"show_id": "breaking-bad", "season": 4, "episode": 1}' > data/config.json
```

## Debugging Face Recognition

```bash
# Edit IMG_PATH variable at top of test_recognition.py, then:
venv/bin/python test_recognition.py
# data/last_capture.jpg — last screenshot taken by Cmd+Shift+X, useful for diagnosing misses
curl localhost:8000/health  # verify server is running before testing
```

## Key Commands

```bash
# Add a new show
venv/bin/python src/setup_show.py --show "Show Name"

# Regenerate arc data
venv/bin/python src/populate_metadata.py --show <show_id> --all-episodes

# Syntax check app
venv/bin/python -c "import ast; ast.parse(open('src/desktop_app.py').read())"

# Run tests
venv/bin/pytest tests/ -v
```

## Active Shows

Run `sqlite3 data/goldfish-brain.db "SELECT show_id, show_name FROM shows;"` to list loaded shows.

## Database Schema

**characters** — `character_id, show_id, character_name, actor_name, role, first_season, first_episode, last_season, last_episode, importance_rank, relationship_summary, status, arc_type, current_arc, last_seen_description`

**character_arcs** — `character_id, season, episode, status, current_arc, last_seen_description, arc_type`
(Per-episode arc data, looked up at identify time based on current season/episode)

**shows** — `show_id, show_name, tmdb_id, total_characters, ingested_at, status`

## Overlay Popup Design

The popup (`Overlay` class in desktop_app.py) shows:
- Character name + actor in header with avatar thumbnail (circular, from TMDB photos)
- Confidence as a rounded capsule bar (track + colored fill) with monospaced-digit %
- BIOGRAPHY section: relationship_summary
- RIGHT NOW section: current_arc with arc_type pill badge (tinted capsule, e.g. DANGER) and 3px colored left accent bar
- LAST SCENE section: last_seen_description with amber episode pill (S02E04)
- Spoiler shield: characters not yet introduced are hidden
- Background: NSVisualEffectView HUD blur + dark tint + 1px hairline border; solid dark fallback when vibrancy unavailable (`_HAS_VIBRANCY`)
- Section headers are letterspaced caps (kern via attributed strings in `_tf`)
- Enter: 24px slide + fade, 180ms, custom ease-out (`_EASE_OUT` from `objc.lookUpClass("CAMediaTimingFunction")`). Dismiss is instant — keyboard/click-initiated actions are never animated.

**Arc type badges:**
- `danger` → red  `conflict` → orange  `alliance` → green
- `discovery` → sky blue  `deception` → purple
- `loss` → indigo  `turning_point` → amber

Old arc data without arc_type falls back to keyword detection (`_detect_arc_type()`).

## Watch Buddy

`BuddyListener` (src/buddy.py) runs as a daemon thread, monitors audio RMS for silence ≥1.5s, then calls Claude Haiku 5.5 vision with a screenshot + character arc context to generate a friend-like reaction. Response is shown via `BuddyBubble` overlay (bottom-right, auto-dismisses in 8s) and spoken via macOS `say`.

- Persona configured via menu bar → "Watch Buddy Settings…" (saved to `config.json`)
- Personalities: `hype` / `film_nerd` / `chill` / `mac` (default)
- Trigger modes (`trigger_mode` in config): `audio` = silence detection, `timer` = fixed interval (no mic)
- `cooldown_minutes: 0` means "as often as allowed" — floored at 10s in audio mode and 3 min in timer mode (`_effective_cooldown` in buddy.py); each trigger costs a Claude Haiku call. Watch Buddy exists only in the legacy Python app; the Mac app has no auto-triggers (the owner prefers on-demand); its Watch Buddy is ⌘⇧R "React" (AskFlow.reactHotKeyPressed → POST /api/ask mode=react, shown in the Ask card)
- **Audio capture:** `sounddevice` reads the default input device (mic by default). To monitor show audio, install [BlackHole 2ch](https://existential.audio/blackhole/) and route system output through it. See docs/HOW_TO_TRY.md for setup steps.
- Spoiler shield: only characters introduced ≤ current episode are included in the prompt

## macOS Constraints (Darwin 25.4.0)

- No menu bar delegates — causes SIGTRAP crash. Use `setTarget_/setAction_` instead.
- No `AXIsProcessTrusted()` calls — crashes. Accessibility check removed.
- `CGColor` is a property in PyObjC, not a method: `color.CGColor` not `color.CGColor()`
- Use `AppHelper.callAfter()` for all UI updates from background threads.
- SF Symbol: `NSImage.imageWithSystemSymbolName_accessibilityDescription_("film.fill", "Goldfish Brain")`
- `pynput<1.8` required — newer versions break the global hotkey listener on macOS.

## Environment

`.env` file at project root requires:
```
ANTHROPIC_API_KEY=...   # normally entered in the app (Settings → Keys) and kept in the Keychain; .env is a fallback
TMDB_API_KEY=...
```

Python venv at `venv/`. Always use `venv/bin/python`, never system python.

## Config File

`data/config.json` stores current viewing position and Watch Buddy persona:
```json
{
  "show_id": "breaking-bad",
  "season": 3,
  "episode": 7,
  "buddy": {
    "name": "Alex",
    "personality": "mac",
    "voice": "Samantha",
    "cooldown_minutes": 3,
    "enabled": true,
    "trigger_mode": "audio"
  }
}
```
The overlay uses `show_id`/`season`/`episode` to look up per-episode arc data and apply spoiler shield. The `buddy` key is written automatically on first launch.

## Key Implementation Notes

- Face recognition threshold: 0.5 cosine similarity (`_SIMILARITY_THRESHOLD` in server.py)
- Model: InsightFace `buffalo_l`
- Popup dimensions: 440px wide (`_WIN_W`), height varies with content
- Overlay has rounded corners (16px radius) via layer mask; drawRect_ solid bg only used when vibrancy unavailable
- Setup wizard: H=420, log textarea H=162, Cancel button cancels background setup thread
- populate_metadata uses TQDM_DISABLE=1 for clean subprocess output


## Web UI, keys and adding shows (added Nov 2026)

- The user-facing flow is the web UI (menu bar → Open Goldfish Brain…): first run (permissions + keys), Add a Show,
  Library (per-show season/episode), Settings (keys, Watch Buddy). Details: docs/superpowers/specs/2026-11-24-first-run-and-show-setup-design.md
  and docs/HOW_TO_TRY.md.
- Keys: TMDB + Anthropic. Anthropic is optional (face ID works without it; character notes and Watch Buddy need it).
- Spoiler shield (server `_visibility`): `hidden` (first appearance ahead of viewer), `limited` (no notes → name/actor only),
  `full`. Watch Buddy is paused until `buddy.disclosure_ack` is true (screenshot goes to Anthropic).
- `config.json` is only written through `config_store` (atomic; never overwrites an unreadable file).
- `data/goldfish-brain.db` and `data/config.json` are git-ignored (personal data).
- Check the Claude connection: `venv/bin/python scripts/check_claude.py`.

## Native Mac app (mac/)

SwiftUI/AppKit rewrite of the shell; the Python engine (`src/server.py`, port 8000) stays and the app supervises it. Build/run: `./scripts/run-mac.sh` (see `docs/HOW_TO_TRY_MAC.md`); tests: `cd mac && xcodegen && xcodebuild test -scheme GoldfishBrain -destination 'platform=macOS' CODE_SIGN_IDENTITY=- CODE_SIGNING_ALLOWED=YES`.
- XcodeGen project (`mac/project.yml`); never edit the .xcodeproj. Own signing team goes in untracked `mac/Config/Local.xcconfig`.
- `Flow/IdentifyFlow.swift` is the ⌘⇧X pipeline (permission, engine ready, capture, black frame, episode, identify, popup, 30 s engine timeout). `App/AppEnvironment.swift` wires supervisor, hotkey, popup and menu; nothing starts under XCTest.
- Do not run the Python app and the Mac app together (same port and hotkey).
- Playback (`Chrome/PlaybackProgress.swift`): before/after readings bracket capture and bind a conservative cursor plus later visual-observation bound to the same watch ID, duration, video element and seek counter. Uncertain/stale/guessed-season clocks withhold timed context. Untimed notes stay before this episode regardless of percentage. `ChromeInstanceCheck` warns on multiple Chromes.
- Window-only capture: Ask/React upload only the verified foreground Netflix playback window (`ScreenCaptureKitCapture.captureChromeWindow`, `ChromeWindowPicker`), with a post-capture tab/window check, never the whole display; no Chrome window means a friendly message, not a fallback. `buddy.share_only_window` (exposed as `share_only_window` in `/api/state`, default true) can allow the whole display; ⌘⇧X keeps whole-display capture (it never uploads).
- React memory (`ask._recent_reactions`) is keyed by show_id and stamped with (season, episode); entries from a later position (rewind) or another show never reach a prompt.
- `characters.bio_user_edited` is set when the notes editor saves a changed bio; `populate_metadata` then keeps that bio (and first appearance) when notes are regenerated.
- `data/last_capture.jpg` is written only when `save_debug_captures` is explicitly enabled (default off). Native screenshot logging was removed. Settings → Screenshot privacy can disable retention and delete old debug/feedback images; evaluation stays separate. See docs/PRIVACY.md.
- Regular Dock app (Quit ⌘Q fully stops the engine, mic/hotkeys: privacy requirement). Opens the web UI in a WKWebView (cache cleared on open) at http://127.0.0.1:8000/ui/. Install: `./scripts/install-mac.sh` (signed Release into /Applications).
- Popup = non-activating NSPanel "dossier" card (front/back, "1 of N" chip for several faces). Episode comes from Chrome (AppleScript over ALL windows for the netflix.com/watch tab, never `front window`, never launches Chrome), season via `/api/episodes/season`, fallback OCR/stored position. Known gap: with player controls hidden the episode can't be read (mouse nudge not built).
- Logs: ~/Library/Logs/GoldfishBrain/app.log (no new screenshot copy); `-identifyNow` launch arg is a diagnostic.

## Spoilers, notes and credits (Nov 2026)

- Spoiler model (server.py): `_visibility` full/limited/hidden; active Identify/Ask/React call legacy arc selectors with progress=None, so untimed story stays strictly before this episode even at 99%. `_limited_result` strips story fields. Verified scene events and opt-in observed-subtitle notes use separate cursor checks; introductions never unlock legacy text. Any new story text MUST preserve these boundaries (run spoiler-auditor after changes).
- Notes: AI notes per episode in `character_arcs` (Sonnet 5.5 for new shows via show_jobs `GOLDFISHBRAIN_NOTES_MODEL`). The owner can write their own: web UI library → character editor (`GET/PUT /api/characters/{id}/notes`); user rows and user-edited bios survive regeneration (`bio_user_edited` protects the latter).
- "Also in": `actor_credits.py` caches TMDB credits per actor; `/identify` returns `also_in` (titles only, the current show excluded).
- Relationship map (web UI, per show), Ask (⌘⇧E, typing; `POST /api/ask`, needs `buddy.disclosure_ack` for the screenshot) and "Wrong?" feedback (`POST /api/feedback` → data/feedback/, git-ignored) were added Nov 25–26; see their tests (test_relationships, test_ask, test_feedback).
- Popup micro-UX rules: instant "Looking…" state, same hotkey / Esc / click-away dismiss, auto-fade 12 s (20 s for Ask) paused on hover, "Spoiler-safe up to SxEy" caption.
- Concurrency: `CharacterDB` uses per-thread SQLite connections (a shared connection segfaulted the engine). `/api/state` permission probe is opt-in (`?permissions=1`) and cached 10 s.
- LLM gotchas: Haiku 5.5 → thinking `disabled`; Sonnet 5.5 rejects `disabled` and needs `between_tools`; use structured outputs (`ask_json(schema=)`) because Haiku answers in prose when unsure.
- Accuracy: engine logs data/accuracy_log.jsonl (no images; GET /api/accuracy/summary); margin rule GOLDFISHBRAIN_MIN_MARGIN defaults 0 (benchmark showed no wrong names); ingest drops outlier reference photos (src/photo_clean.py, audit with src/audit_photos.py); method + numbers in docs/ACCURACY.md; popup label is 'match strength'.
- Real-frame evaluation (opt-in `eval_mode`, data/eval/, Evaluate tab at /ui/#/eval, scripts/replay_recognition.py + score_recognition.py): see docs/REAL_FRAME_EVALUATION.md. It saves the whole display locally; never commit data/eval.
- Notes editor: GET returns a redacted view; PUT merges so hidden text is never deleted (unchanged view keeps stored text; edits keep hidden parts). Augmented galleries are marked by gallery_aug.flag; calibrated_confidence is only emitted for shows without it.

## Privacy fixes (Nov 2026)

See `docs/PRIVACY.md`. All routes enforce loopback Host and same-origin browser access; wildcard extension CORS was removed. `check_claude.py` is text-only. Legacy Buddy fails closed and verifies the Netflix window before/after capture. Deleted keys are disabled in config (blocking env/.env fallback); saving a replacement re-enables them. Job details redact credentials before storage. Keep privacy tests isolated: never delete real screenshots or use live keys from tests.

## Source-backed recall (Nov 30, 2026)

Story roles: see `docs/SOURCED_REMINDERS.md`. `src/story_roles.py` reads the separate episode-dated `story_roles` table. Front shows Role in the story above Current situation only for confident/confirmed full cards. GET/PUT `/api/characters/{id}/story-role` saves human-reviewed text≤160 chars, strictly before the saved position; empty text is a dated tombstone. No bios/arcs are changed. Never fall back to an untimed biography or main/guest category.

Role generation uses Sonnet for one compact fact (ideally2–10words), a separate full-context review selecting numbered exact source sentences, and a narrow quotation-only claim audit. Schema2 requires checker policy `role-entailment-v2`; older experimental checker markers are withheld. Store all checked passages (≤20/40k chars), hashes/IDs, exact quotes and digest. Unmet names are redacted BEFORE prompts without removing qualifying context; persist original redacted_names for stable reconstruction, but NEVER serialize internal bundles to HTTP clients (draft API projects text/season/episode/quote only). Wiki rows reject explicit episode/season cross-references; within-episode Eventually is allowed. Quote boundaries reject abbreviation/initial/ellipsis slicing. Display revalidates metadata, hashes, quotes, hidden names, is_met(progress=None) and strict dates with no model/network calls. Role date≥latest checked episode, possibly a later existing AI boundary. Do not trust generator partial citations or treat AI checks as factual ground truth. Legacy schema1 alone retains exact-excerpt/job-vocabulary restrictions.

`src/role_sources.py` parses only numbered, completed Wikipedia episode-table recaps from mapped articles into separate `role_sources`. Strictly validate season/episode identity, article title, no combined/spanning/nested/ambiguous rows, no whole-season plots or cast biographies. Keep URL, revision and hash. Collection refresh replaces only that exact show/article scope; TMDB sources remain separate. Rank/voice normalisation may expose canonical names, never infer secret aliases. Ambiguous same-name cast entries abstain.

Evidence-first followup: Library draft passes quote_first=True; CLI --from-quotes selects one exact sentence before deriving a role. Existing full-context review is restricted to that option, then the narrow audit checks every claim. Keep the complete supporting passage(s), raw hashes and redaction metadata; date to their latest episode. Preserve an earlier cache row as well as updating a later AI slot; never overwrite user roles. Identical normalized full credited names across actors may share ROLE evidence (no face-ID merge); different full names sharing a first name remain ambiguous. Recheck target mention after redaction: an unmet same-name variant withholds evidence.

CLI `collect_role_sources.py [--show ID] --apply` imports recaps; preview only without apply. `generate_roles.py --apply` uses paid Claude calls to fill missing roles at saved positions; `--refresh-ai` refreshes AI versions, `--refresh-legacy` only old extracted ones. Default generation makes no API call. SQL prevents orphan rows and any AI overwrite of a user's role/blank. Interactive Suggest is draft-only, with source context behind a disclosure; recheck position after request. No screenshots or personal notes reach role prompts. Delete-show removes both new tables' rows in the same transaction. No live paid calls in tests.

See `docs/SOURCED_REMINDERS.md`. `episode_sources` stores full TMDB passages with hashes; `recall.py` extracts exact quotes, makes no LLM/network calls, uses strictly earlier episodes even at 99% playback, drops hidden-name/hindsight passages, and abstains for ambiguous/common name aliases. Connections mean shared episode context only. `/identify` adds `recall` only to full confident cards; `GET /api/characters/{id}/recall` uses saved per-show position. Native cards keep Current situation below the photo; the reversible trial back shows distinct past events, deduplicates shared summaries with an Also named line, and offers More context. Previous episode is used only for a provably preceding episode; older entries say Previously/Earlier context. The fallback reads up to two older existing arc notes with identical spoiler filtering and no writes; source recall returns up to three distinct prior passages. Sources remain a fallback; provenance is in hover hints and source links in a context menu, not prominent TMDB/AI headings or a footer. Never restore raw biography or top-level arc fields as a UI fallback. Library keeps all existing user/AI notes and shows sourced context separately. `scripts/rebuild_reminders.py` previews read-only unless `--apply`; only source rows change. All new story-text changes require the spoiler-auditor pass.

## Feedback, fallback and verifier pilot (Nov 30, 2026)

The feedback row now includes “It’s correct” (`kind=ok`, current character ID, local report, no image). It does not alter match confidence. On a possible card it also explicitly confirms identity for this captured result: `POST /api/confirm-match` reloads prior-episode, spoiler-filtered notes; hidden characters stay forbidden and genuinely missing notes stay limited. PopupModel rejects stale UUID/show/position/id/score responses, and CardStack replacement preserves the face order. Confirmation never persists trust or changes future matching. `saved_notes` contains filtered prior-episode arc text with AI/user provenance in hover hints. `CharacterCard.reminderNotes`, `reminderPassage`, and `reminderConnections` reject limited/possible cards and unsupported policies on both faces. Global biographies are never a fallback because they lack an episode timestamp. `scripts/train_verifier.py` fits an isolated logistic verifier from real evaluation labels, with frozen episode groups and no test tuning. The pilot model in data/eval/verifier is not deployed; never call this encoder training. See docs/VERIFIER_PILOT.md.

Recap revision: restore typewriter body on the back; prefer episode-wide `recall.episode_context` (same strict earlier-source filters, explicitly labelled Episode recap). It need not name the selected character and must never imply an interaction. Preserve grouped names when recap and shared passage coincide. With a usable source, omit unverified AI scene/history cues from the back; keep user notes. Without a source, filtered narrative AI fallback remains. Dialogue fragments are not recaps; saved rows are never modified.

## Isolated encoder research automation (Dec 3, 2026)

**Cancelled by the user.** The launchd job is uninstalled, automation settings are disabled,
and evaluation capture is off. Existing research artifacts are kept. Do not restart/reinstall this
plan or re-enable collection without a new user request. The following describes historical work.

`experiments/encoder/` is separate from the app and uses `requirements-training.txt` plus
`data/training/env`. See `docs/ENCODER_FINE_TUNING.md` and `docs/ENCODER_AUTOMATION.md`.
The selected-layer fine-tuning pilot completed 7 epochs (best 2), without a decision-level gain.
Follow-up control/TV augmentation retained pretrained weights. A validation-only score/margin rule
recovered 10 more correct accepts on the previously examined 50-crop development set (22→32,
wrong accepts stayed 1). Never describe that as a new encoder gain, untouched test or live-app result.

The removed per-user `com.goldfishbrain.encoder-research` launchd job ran `automate.py --require-app`
every 15 minutes. It waits for 20 new human-labelled train faces from two episodes plus 10
validation faces from another, with daily/disk/epoch budgets. Intake freezes episode roles before
labels; reserved-final frames must never enter training/validation or automatic repeated scoring.
Capture was local, Identify-only, capped at 500 MB; it is now off. Never generate identity
ground truth from model guesses or take background screenshots. Research artifacts are private
under git-ignored `data/training/`; no automatic production weight/gallery/threshold changes.
Stop the job using `install_automation.py --uninstall`; preserve private artifacts unless deletion
is requested. Tests: `data/training/env/bin/python -m pytest experiments/encoder/tests/ -q`.

## Library search and delete

`src/ui/app.js` filters cached ready-show titles locally, preserving input and avoiding gallery/structure refetches. Each card has a named HTML dialog for deletion (native WKWebView does not provide a JS confirm delegate). `DELETE /api/shows/{id}` requires confirmation equal to the exact ID. `show_library.delete_show` rejects traversal/symlinks, holds the setup runner idle guard and config lock, stages the gallery, deletes only its DB rows transactionally and writes config atomically; config failures roll back rows/files. Active deletion clears selection to no show/S1E1 rather than guessing a replacement. Other shows, global actor credits, evaluation captures and feedback remain intact. Successful deletion unloads the FAISS index, purges show reaction/router caches and notifies native UI over a main-frame loopback-only bridge to dismiss stale cards/Ask and refresh the menu. Select/position/note writes use the same config lock. Tests must use temporary libraries; never delete a real show during verification. Browser checks: tests/browser/library.cjs and evaluation.cjs, own profile, regular Chrome fully quit, close afterward.
