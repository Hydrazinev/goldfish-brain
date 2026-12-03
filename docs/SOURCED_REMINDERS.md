# Sourced reminders

The native card keeps **Current situation** with the photo. The back prioritizes an explicitly labelled, episode-wide recap from a safe earlier source; this does not assert that every event involves the selected character. Narrative saved notes are a fallback, rather than isolated dialogue snippets. The trial back shows distinct past events: **Previous episode** only when the episode matches the viewer's immediately preceding episode within the same season; otherwise **Previously**, followed by **Earlier context** when available. It reads existing filtered notes and stored episode summaries without regenerating, modifying or writing them. Provenance appears on hover, rather than in a prominent AI heading or explanatory footer. The source episode, URL, full-text SHA-256, and quote offsets remain in the response. Source snapshots live in the local `episode_sources` table. Displaying either kind of reminder makes no additional Claude calls.

## Boundaries

- Only episodes strictly before the viewer's current episode are eligible, even at 99% playback. Summary text has no scene timestamps, so the current episode stays excluded.
- Text must be an exact excerpt of a matching stored source hash. No new scene, dialogue, place, family relationship or emotion is composed.
- Attribution requires an unambiguous full name or eligible unique first name. Common words such as “Will” and “May” require a fuller name. Longer generational names win over their prefixes.
- Passages naming known unmet characters are dropped as a whole, including short first names such as Ben, Al and Bo. Explicit hindsight phrases are also excluded. Unknown cast members and retrospective wording that these checks miss remain a limitation of provider text.
- A connection means **shared episode context**, not inferred friendship, family or interaction. The trial groups repeated evidence into one passage with an **Also named** line, never separate relationship claims. The same paragraph can describe unrelated parallel storylines.
- The front's situation is excluded from the back. The back combines distinct exact source passages and explicit user notes. When no usable source is available, filtered narrative AI notes can be used with provenance on hover. Quoted dialogue and leading speech fragments are excluded from recap candidates; older saved history prefers current_arc over last_seen_description. The episode-wide recap retains the grouped names of any matching shared-context passage. Case/punctuation duplicates and contained excerpts of six or more words are suppressed. Entries are dated and ordered newest first; the UI rejects current/future episodes when a viewing position is supplied. Global biographies and unfiltered legacy story fields have no safe fallback. Limited and possible matches never show story text.
- Source retrieval occurs during setup/refresh. Identify reads only the local database, with no network or LLM work for reminders. At most 80 earlier summaries and eight older arc rows are examined; up to three distinct summaries and two older notes are returned. Long summaries over 650 characters are skipped. Older notes pass the same hidden-name/hindsight filtering as the current saved-note fallback and preserve individual AI/user provenance.
- The back restores 13.5 pt typewriter body text, shows up to two distinct entries initially (a target of 100 words when selecting the second entry), and puts remaining entries behind **More context** in a bounded scroll area. Complete entries are readable without an ellipsis. Actor credits are expandable. Tap the story text, section headings or character name to flip back; there is no Back to photo button. Gestures are scoped to the reading surface, so More context, actor-credit disclosure, stack and feedback controls keep their own actions. Episode/context headings have raised yellow highlights.
- Source excerpts show an episode tag without a prominent TMDB label. Right-click an excerpt for **View episode source…** (also available as an accessibility action). External pages are outside the app's spoiler filter; the hover hint warns about this.

Exact source excerpts improve traceability and avoid newly composed prose. Saved AI notes can still be inaccurate. Neither approach establishes that TMDB's text is factually perfect, that all name matches are correct, or that every source avoids hindsight. Face-recognition accuracy and Ask/React answer quality are separate measurements.

## Refresh sources

New shows with generated notes reuse the full fetched episode guide. Face-only setups run the free source refresh separately. A failed source refresh leaves faces and existing notes usable.

Existing shows can be refreshed without regenerating notes:

```sh
venv/bin/python scripts/rebuild_reminders.py --show SHOW_ID
venv/bin/python scripts/rebuild_reminders.py --show SHOW_ID --apply
```

The first command previews the number of sources using a read-only database connection. `--apply` adds/updates only `episode_sources`; it does not overwrite character biographies or edited episode notes. It uses the saved TMDB key and makes no Anthropic calls. Partial or failed requests do not replace existing sources with an empty corpus.

## Human accuracy checks

Export at a viewer position you have actually watched:

```sh
venv/bin/python scripts/evaluate_reminders.py export --show SHOW_ID --season 2 --episode 3 --out data/eval/recall-review.json
```

Review each item against the actual episode and source. Set all four `labels` to `true` or `false`: factual correctness, character attribution, source episode, and spoiler safety. An exact quote alone does not establish the underlying fact. Leave uncertain items unlabelled; they remain pending.

```sh
venv/bin/python scripts/evaluate_reminders.py score --labels data/eval/recall-review.json --out data/eval/recall-score.json
```

The report separates pending items from reviewed items and checks quote/hash consistency. It never substitutes a model judge or treats pending items as correct. These are selected examples, not a benchmark. Check several shows and episodes, including ambiguity and missing-evidence cases, before quoting a real accuracy figure. Keep exports local and git-ignored.

## Verification

Python regression tests use fictional summaries, temporary databases and fake services. They cover exact support, missing/hash-invalid evidence, common and ambiguous names, hidden short names, generational suffixes, current/future exclusion, saved-position rewinds, limited/possible cards, read-only previews, preservation of edited notes and human-review bookkeeping. Swift tests cover decoding, source URL restrictions, policy guards and rendering. The browser fixture checks real Library rendering with prior/current episode summaries, plus existing privacy and evaluation flows.

## Confirming a possible match

**It’s correct** still records local `kind=ok` feedback without an image. For a tentative identity, the native app additionally calls `POST /api/confirm-match` with only character/show IDs, the captured card's season/episode and original similarity. It takes no new screenshot, runs no recognition/LLM/network work, changes no database rows or thresholds, and does not trust this identity on later captures.

The endpoint verifies show membership, applies the existing visibility boundary, always picks prior-episode notes, clears untimed biography fields and returns only filtered story text. Hidden characters return 403; absent notes can remain limited, with an explicit confirmed-identity explanation. The card keeps its original score and says **Confirmed by you**.

A pending UUID binds the reply to this capture and viewing position. Dismissal/replacement/rewind discards it; updating one face preserves the stack's order and current selection. Loading and failure/retry messages are visible. Unknown viewing positions cannot request story notes.

## Role in the story

The front can show a short **Role in the story** line above Current situation. It describes a job, purpose or established connection, rather than the legacy main/recurring/guest category. Library → character editor → Role in the story saves at most 160 characters with the episode by which the fact was established. The role appears only after that episode. Versions live in `story_roles`; existing biographies and episode notes are never rewritten. Clearing and saving writes an empty version, hiding the role from that point onward while preserving earlier history. Deleting a show removes its roles too.

`GET/PUT /api/characters/{id}/story-role` use the saved show position and reject unseen characters. Identify and manual confirmation attach roles only to full cards. Reads always require a strictly earlier role episode, recheck hidden names/hindsight and withhold possible/limited identities. Current-episode progress never relaxes this boundary. Dates on human-written roles are the author's assertion, not independently verified facts; do not backdate a later reveal. No whole-show biography fallback is allowed.

**Suggest from summaries** (`POST .../story-role/draft`) uses Claude credit only when clicked. Sonnet writes one compact role fact, ideally 2–10 words and at most 160 characters. A separate request checks every claim against the **same complete earlier context** and selects numbered supporting sentences. The application supplies those exact sentences; the model does not retype the evidence. A final narrow audit checks the role against those quotations, rejecting switched partners, wrong-person jobs and unsupported claims. Quotes must retain complete boundaries, qualifications and negations; abbreviations/initials/ellipses cannot start a shortened claim. This removes the old requirement for a pre-existing short sentence with a listed job title. Inputs contain no screenshots, biographies, personal notes or current/future episodes. A draft is not saved automatically. Supporting context is behind a collapsed disclosure. The saved position is checked again after the request, and the API returns only text/date/redacted quote, never internal evidence or hidden-name metadata.

`role_sources.py` imports only numbered episode recap rows from explicitly mapped Wikipedia articles. It validates season headings (or dedicated season titles), per-season episode numbers, article identity and non-spanning recap rows. Current/future, combined, ambiguous or nested rows abstain; whole-season Plot sections and cast biographies are never imported. Sources keep article URL, Wikipedia revision and content hash in the separate `role_sources` table. They never replace TMDB `episode_sources`. Refresh replaces only that show's exact article scope. Local role aliases only remove explicit voice/rank decorations; they do not infer hidden identities. Same-name cast ambiguities remain conservative.

```sh
venv/bin/python scripts/collect_role_sources.py --apply
venv/bin/python scripts/generate_roles.py --apply --refresh-ai
```

Both accept `--show ID`. Collection previews public recaps without writing unless `--apply`; generation without `--apply` makes no paid request. `--refresh-legacy` replaces old extracted roles while keeping newer generated summaries. Every user version, including an intentional blank, survives regeneration. Only imported sources and generated role rows change; bios, arcs and config stay untouched. Deleting a show removes its imported sources and roles.

Generated roles use `evidence_json` schema 2 with `role-entailment-v2`: the full checked context (up to 20 passages / 40,000 source characters), source IDs/hashes, exact supporting quotes, a role/category/evidence digest and original name-redaction metadata. Every unmet name is replaced before prompting while surrounding qualifications remain intact. Stored redactions reconstruct consistently after advancing; newly hidden names still withhold unsafe output on a rewind. Wikipedia recap rows reject explicit episode/season cross-references; an ordinary within-episode word such as “Eventually” is not treated as a future episode. Display revalidates evidence with **no model or network call**. Older experimental checker policies are withheld; original schema-1 extracted roles retain their stricter checks. A role's date is at least the latest checked episode, not necessarily the first reveal, and refresh can retain a later existing AI boundary.

The extra AI check is fallible and source recaps can be incomplete or wrong. It is not factual ground truth or a benchmark. Unsupported or ambiguous identities stay blank; source coverage is not recognition accuracy. AI/source provenance is on hover. Tests use fictional episodes and mocked model replies, never live keys or paid APIs.

The Library suggestion uses evidence-first mode (`--from-quotes` in the CLI): choose one exact source sentence, derive one role fact, then run both existing checks against it. Its saved bundle retains the complete source passage containing the audited quotation, and dates the role to that evidence. When replacing an AI cache with a later timestamp, an earlier evidence-dated version is saved too so rewinds can use it; user versions remain protected. Identical normalized full credited names across actors share named-role evidence without merging face IDs. Different full names sharing a first name stay ambiguous; an unmet same-name variant masks the subject and withholds evidence.
