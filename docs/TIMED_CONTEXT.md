# Live subtitle context

This shared pipeline supports every ready library show, including future additions. It never
fabricates a timed archive from episode summaries or changes existing biographies, episode notes,
user edits, face galleries or story roles.

In Settings → Live subtitle context, enable collection. The separate Claude checkbox authorizes
paid, text-only background generation. Both default off on fresh installations. Press Identify,
Ask or React once per Netflix video to establish the show/episode/watch binding. Chrome Automation
and Allow JavaScript from Apple Events must work; a guessed episode/season withholds timed context.

The native collector polls visible captions about once a second while running. It reads active
text-track cues when available, otherwise Netflix's visible caption containers. It never enumerates
a full track or downloads a transcript. DOM captions wait for a blank boundary initially and after
seeking, preventing a stale caption from being assigned to an earlier timestamp. This can miss lines.
A different video, settings epoch or app restart needs another shortcut press. Quitting stops it.
Earlier dialogue, missed lines and dialogue while the app was closed cannot be recovered.

After eight new eligible lines, generation can run with a global three-minute cooldown, at most
one job in flight, one model request per job and a 30-second client timeout. Sonnet receives up to
80 observed lines, already-met character names and filtered prior-episode context. It returns at
most six short notes citing exact local cue IDs; unattributed/unsupported facts must abstain.
The engine checks citations/hashes, names and dates, but does not prove semantic entailment. These
are **AI-generated notes, not verified facts**; factual quality has not been benchmarked.

Generated notes use the input cursor as a conservative availability boundary, not a guessed reveal
time. Cards show eligible notes on the next request, with AI provenance on hover. User-written
situation text keeps priority. Ask/React receive the same already-observed prefix, never dialogue
recorded after their screenshot. React avoids pose/clothing narration and canned catchphrases.

Before/after readings bracket each capture; video ID, duration, video element, seek counter and
freshness must agree. Facts use the earlier cursor. Confident face matches with known introduction
metadata can provide bounded session-only visual evidence, usable only after the later capture bound
on that video. This is not persisted recognition trust or human verification. Unknown/future
introduction data still needs a checked marker. Introductions never unlock untimed arcs or bios.
Untimed notes stay strictly before the current episode even at 99%. Rewinding filters events,
generated notes and same-video React memory again. Reaction memory never keeps raw caption text.

Library's character editor has Verified scene markers for real, user-checked video IDs, duration,
reveal seconds and optional introduction. Default Library views withhold current/future markers;
Show them (spoilers) explicitly opts in. Manual markers are separate from AI-generated notes.

The git-ignored engine database has separate `subtitle_cues`, `subtitle_notes` and `timeline_events`
tables. Captions are capped at 2,000 per episode and 20,000 total (1,000 characters per line);
generated notes at 5,000 rows. These are row/text caps, not a SQLite file-size guarantee. Repeated
unchanged captions are deduplicated; deleted/edited evidence withholds derived notes at read time.

Delete subtitle data confirms first, disables collection/generation and removes cues, derived notes
and transient visual/reaction memory. Original notes and verified markers remain. Consent/data
epochs invalidate pending jobs, native bindings and late memory writes. Already-dispatched requests
cannot be recalled from Anthropic, but revoked results are discarded. Deleting a show removes its
new table rows transactionally and invalidates work, including deletion/re-add of the same ID.
Evaluation and feedback never read subtitle tables or attach their text to image reports.

Verification uses disposable databases, fake Claude calls, native capture-clock tests and the
actual Settings/marker forms plus compiled production JavaScript in nonpersistent WebKit
(`tests/browser/subtitles.swift`, with `evaluation_server.py`). This does **not** establish live
Netflix compatibility, real speaker-attribution accuracy or human-rated React quality. Netflix's
current player DOM and a real app session still need a live smoke test.
