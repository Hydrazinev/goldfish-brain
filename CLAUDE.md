# Goldfish Brain — AI Context (short)

Full detail lives in `docs/ENGINEERING_NOTES.md` (everything that used to be here) plus `docs/PRIVACY.md`, `docs/ACCURACY.md`, `docs/REAL_FRAME_EVALUATION.md`, `docs/SOURCED_REMINDERS.md`, `docs/HOW_TO_TRY_MAC.md`. Read those only when a task needs them.

## What it is
macOS app (public, MIT, repo `goldfish-brain`, site `site/` on Vercel: goldfish-brain.vercel.app). Press ⌘⇧X while watching Netflix in Chrome → screenshot → local face matching (InsightFace + FAISS) → "dossier" card (role, current situation, notes, Also in) with **spoiler protection by the viewer's season/episode**. ⌘⇧E Ask, ⌘⇧R React (Claude). Swift app in `mac/` supervises the Python engine `src/server.py` on 127.0.0.1:8000. The old PyObjC shell (`src/desktop_app.py`, `./start.sh`) is legacy; never run it with the Mac app (same port/hotkey).

## Names
Xcode target/module `GoldfishBrain`, product `Goldfish Brain.app`, Keychain service `goldfish-brain`, env `GOLDFISHBRAIN_*`, DB `data/goldfish-brain.db`, logs `~/Library/Logs/GoldfishBrain`. Local folder is still called `cineid`.

## Commands
- Tests: `venv/bin/pytest tests/ -q` · Swift: `cd mac && xcodegen && xcodebuild test -scheme GoldfishBrain -destination 'platform=macOS,arch=arm64' CODE_SIGN_IDENTITY=- CODE_SIGNING_ALLOWED=YES`
- Install/rebuild app: `./scripts/install-mac.sh` (quit the app first: `pkill -x "Goldfish Brain"`)
- Add a show: in the app (Add a show) or `venv/bin/python src/setup_show.py --show "Name"`
- Role in the story needs extra steps (see docs/SOURCED_REMINDERS.md): map the show in `src/role_sources.PAGES`, `scripts/collect_role_sources.py --show ID --apply` (free), then `scripts/generate_roles.py --show ID --apply` (paid Claude calls).

## Rules that must not break
1. **Spoilers:** every text shown or sent to a model uses only data before the viewer's position. Go through `server._visibility`, `spoiler.py`, `ask.redact_*`; never fall back to untimed biographies. After any change to story text, check for leaks.
2. **Privacy:** faces matched locally. Ask/React upload only the verified Chrome window, after consent (`buddy.disclosure_ack`), only on a key press. Keys in Keychain. See docs/PRIVACY.md.
3. **Config:** write `data/config.json` only via `config_store` (atomic, refuses unreadable files).
4. **One door to Claude:** all calls go through `src/llm.py` (Haiku default; Sonnet for notes/Ask/React; Sonnet needs thinking `between_tools`, Haiku `disabled`; use structured outputs).
5. **SQLite:** per-thread connections only (a shared connection segfaulted the engine).
6. **Notes editor:** GET is redacted; PUT merges so hidden text is never deleted. Keep `bio_user_edited` protection.
7. **Honesty:** never claim real-world accuracy; say what a number was measured on (synthetic vs real frames).
8. **Public repo:** never commit `.env`, `data/` (DB, config, feedback, eval, captures), `mac/Config/Local.xcconfig`, `PROJECT_STORY*`, `RESUME_FACTS.md`. Commit as `Hydrazinev <87151310+Hydrazinev@users.noreply.github.com>`.
9. **macOS gotchas:** no menu-bar delegates, no `AXIsProcessTrusted()`; never leave a test/Playwright Chrome running (it breaks episode detection; use a separate profile and close it); only one app on port 8000.

## Working with the owner
Token-limited: keep replies short, no subagents or custom agents, small targeted edits, no full-page screenshots. Real-frame labelling is the owner's job (never identify people from faces). Paid Claude runs need the owner's explicit OK and a stated cost.
