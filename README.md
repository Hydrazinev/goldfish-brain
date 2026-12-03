<img src="assets/app-icon-256.png" width="96" align="right" alt="Goldfish Brain icon">

# Goldfish Brain

**Forgot who that character is? Press a key.** A Mac app that recognises the TV character on your screen and tells you who they are, who plays them and where they stand in the story, **only up to the episode you have reached**.

Website (interactive demo, no install needed): https://goldfish-brain.vercel.app

> Built with AI assistance (Claude Code) under my direction. The design decisions below are mine to explain; the code was written with help, reviewed, and covered by tests.

## What it does

- **⌘⇧X, Who is that?** One screenshot, faces matched on your Mac, a paper "dossier" card: name, actor, what is happening to them right now, last scene, and the actor's other work.
- **⌘⇧E, Ask.** Type a question about the scene; get a short answer limited to what you have already watched.
- **⌘⇧R, React.** Your chosen "watch buddy" personality gives a one-line take on the scene. On demand only, never on a timer.
- **Spoiler shield.** Characters who first appear later are hidden; notes describe each person as of the start of your episode.
- Reads your episode from your Netflix tab in Chrome, per-show library, relationship map, your own editable notes, add any show.
- **Library search and deletion.** Filter your installed shows as you type. Delete a show after a named confirmation to remove its local gallery, notes and viewing position; evaluation captures and feedback stay under their separate Settings controls.
- **Role in the story.** A short, episode-dated job, connection or purpose above Current situation. Claude can summarise completed-episode context with a separate AI check; edit or request a suggestion in Library. Roles hide on rewinds before their context, and unsupported identities stay blank.

## Install

You need: macOS 14+, Chrome, [Xcode](https://apps.apple.com/app/xcode/id497799835) (free), Homebrew, and a free [TMDB API key](https://www.themoviedb.org/settings/api). An [Anthropic API key](https://console.anthropic.com/) is optional (notes, Ask, React).

```bash
/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Hydrazinev/goldfish-brain/main/scripts/bootstrap.sh)"
```

The installer checks full Xcode before cloning. If it is missing, it opens the Mac App Store and waits: click Install, sign in if Apple asks, then open Xcode and complete its license/component setup. It continues automatically when ready. Command Line Tools alone are insufficient. Xcode is a large download.

You can interrupt setup and paste the same command again. It reuses an existing project folder and preserves local edits; a clean main checkout updates by fast-forward only. The default location is `~/goldfish-brain`; an existing checkout in your current directory (or its `goldfish-brain` subfolder) is reused. Set `GOLDFISHBRAIN_INSTALL_DIR` to choose another location. For an already downloaded checkout, `./install.sh` also waits for Xcode setup. Homebrew must be installed separately if absent.

The script installs the build tool, sets up the Python engine, downloads the face model, builds the app and puts it in Applications. Keep the folder where it is: the app uses it as its engine. ⌘Q stops everything.

## Architecture

```
mac/      Swift app (SwiftUI/AppKit): global hotkeys, ScreenCaptureKit capture, Chrome episode detection
          (AppleScript), popup cards, engine supervisor. Registers shortcuts, never runs in the background after quit.
src/      Python engine (FastAPI, localhost:8000): InsightFace buffalo_l + FAISS face matching, SQLite,
          TMDB client, Claude calls (one module, src/llm.py), spoiler logic (src/spoiler.py, server.py)
src/ui/   Web UI shown inside the app (library, add a show, settings, relationship map)
site/     The website (static, Vercel)
tests/    pytest (679) · mac/GoldfishBrainTests (449 Swift tests)
experiments/encoder/  Isolated encoder research (23 tests; separate training environment)
```

**Flow for ⌘⇧X:** hotkey → capture → engine `/identify` (detect faces, FAISS search, one-to-one assignment so two faces cannot claim one character) → spoiler filter → card.

## Decisions worth discussing

- **Native shell + Python engine.** The OS-level parts (hotkeys, screen capture, non-activating panels over full-screen video) need Swift; the ML stack is Python. The app supervises the engine and reclaims orphans after crashes.
- **Spoilers are a boundary, not a filter on output.** Untimed notes and summaries stay before the current episode, even at 99% playback. Verified scene markers and opt-in observed-subtitle context use capture-bound video/seconds checks. Current-episode introductions need eligible dated evidence; no biography or whole episode arc unlocks with one introduction. AI notes and recognition can still be wrong.
- **Privacy by construction.** Face matching never leaves the Mac. Ask and React default to a verified Netflix window after explicit consent and a key press; whole-display sharing requires turning window-only protection off. Diagnostic screenshot retention is off by default. Keys live in the macOS Keychain. Quitting stops everything.
- **Thread safety.** SQLite connections are per-thread after a shared connection crashed the engine under concurrent requests.
- **Small details that matter at 3 a.m. on the sofa.** Instant "Looking…" card, press-again/Esc/click-away to dismiss, auto-fade that pauses on hover, a "Spoiler-safe up to S2E4" caption.

## Remembering the story

The card keeps Current situation below the photo. The back shows distinct previous events, with more existing history under More context; repeated summaries appear once with the names they mention. Episode notes use completed episodes only; verified timed events can add earlier context from the current episode. Provenance stays on hover. Untimed biographies stay in Library, and original notes are not rewritten. Optional live subtitle context collects only observed dialogue and can generate text-only Claude notes in the background with separate consent and API cost. It works for all library shows as you watch, including new additions; it cannot reconstruct missed dialogue. See [timing and limitations](docs/TIMED_CONTEXT.md) and [source rules](docs/SOURCED_REMINDERS.md). AI notes can be inaccurate; real factual accuracy has not been benchmarked.

## Accuracy, honestly

[Archived research workflow](docs/ENCODER_AUTOMATION.md) (automation cancelled; capture off): bounded control/stress training,
validation-only score/margin selection, a human-labelled scene-data queue and reserved future test
episodes. A first historical 50-crop development comparison recovered 10 additional correct accepts
with the same one wrong accept; this is a provisional rejection-rule result, not an encoder gain
or a new production benchmark. Production matching stays unchanged.

Separate encoder fine-tuning pilot: trained the existing ArcFace embedding layers with PyTorch/MPS
for 7 epochs (20 maximum), with actor-disjoint fine-tuning/development data and saved learning curves.
The small, previously examined 50-face development comparison showed identical acceptance decisions,
so the original app encoder was retained. This is selected-layer fine-tuning, not a from-scratch
model or an untouched accuracy benchmark. [Configuration, results and reproduction](docs/ENCODER_FINE_TUNING.md).

Measured on synthetic frames (cast photos pasted into 1920×1080 frames, the test photo left out of the gallery), **not** real streaming frames. Details and method: [docs/ACCURACY.md](docs/ACCURACY.md).

| Set | Correct | Wrong name | Not sure | False match on other-show faces |
|---|---|---|---|---|
| Easy (faces 120–400 px) | 100% | 0% | 0% | 0% of 1,380 |
| Hard (35–110 px, blur, JPEG), of the 508 detected faces | 78% (396 of 508) | 0% | 22% | 0% of 5,080 |
| Hard, counting all 570 frames (62 with no face found count as misses) | ≈69.5% (396 of 570) | 0% | 30.5% | n/a |

The percentage on a card is a similarity score, labelled "match strength", not the probability of being right. Real-world accuracy is not yet measured: the app logs (locally, no images) each identification and optional evaluation captures support real-frame scoring. Debug/feedback images require a separate storage opt-in.

Real-frame collection and labelling: [local evaluation workflow](docs/REAL_FRAME_EVALUATION.md). Evaluation is opt-in and saves entire-display captures locally.

## Known limits

- Mac only; episode auto-detection is Netflix-in-Chrome only; small, dark or turned faces get missed.
- Notes and Ask answers come from an AI model and can be wrong; Ask and React got a small text-only sanity check (19 questions, one run), see [docs/EVAL_ASK.md](docs/EVAL_ASK.md): 19 of 19 judged correct, 0 spoiler leaks flagged; not a benchmark, and React and screenshots were not scored.
- With player controls hidden the episode can't be read, so it falls back to the saved position.
- Playback progress is read from the Netflix tab and passed on to Ask, React and the card, but only when it provably belongs to the screenshot (same Netflix title, episode read from Chrome); otherwise it is left out. The old Python Watch Buddy and `setup_show.py` are legacy.
- Needs Xcode to build; no pre-built download.

## Privacy

Identify processes the display locally; debug/feedback screenshot retention is off by default. Evaluation is a separate opt-in. Ask/React send your question, spoiler-filtered notes, viewing position and verified Netflix-window image to Anthropic after consent; turning window-only sharing off allows the whole display. TMDB supplies cast/episode data, and Claude generates notes. The public site has no analytics code or accounts. See [privacy boundaries and deletion controls](docs/PRIVACY.md).

## Credits and notices

- Cast data and photos: [TMDB](https://www.themoviedb.org). Used under its API terms; not endorsed or certified by TMDB.
- Face recognition: [InsightFace](https://github.com/deepinsight/insightface) `buffalo_l`, downloaded on your machine under its own (non-commercial research) license.
- Not affiliated with Netflix. Show names, characters and images belong to their owners.

## License

Code: [MIT](LICENSE).

A separate [real-label verifier pilot](docs/VERIFIER_PILOT.md) trains a logistic classifier on frozen face-match scores. It is experimental and is not used by the running recognizer.
