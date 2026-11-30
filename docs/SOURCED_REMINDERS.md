# Sourced reminders

The native card's **Previously** and **Connections** sections quote stored TMDB episode summaries. They make no additional Claude calls. The source episode, URL, full-text SHA-256, and quote offsets accompany each reminder. Source snapshots live in the local `episode_sources` table.

## Boundaries

- Only episodes strictly before the viewer's current episode are eligible, even at 99% playback. Summary text has no scene timestamps, so the current episode stays excluded.
- Text must be an exact excerpt of a matching stored source hash. No new scene, dialogue, place, family relationship or emotion is composed.
- Attribution requires an unambiguous full name or eligible unique first name. Common words such as “Will” and “May” require a fuller name. Longer generational names win over their prefixes.
- Passages naming known unmet characters are dropped as a whole, including short first names such as Ben, Al and Bo. Explicit hindsight phrases are also excluded. Unknown cast members and retrospective wording that these checks miss remain a limitation of provider text.
- A connection means **shared episode context**, not inferred friendship, family or interaction. The same paragraph can describe unrelated parallel storylines. The quote lets the viewer see what is actually supported.
- Missing or ambiguous information gives “No supported reminder before this episode yet.” AI biographies are not used as evidence. Existing biographies, AI arcs and your own edits remain in Library.
- Source retrieval occurs during setup/refresh. Identify reads only the local database, with no network or LLM work for reminders. At most 80 earlier summaries are examined; long summaries over 650 characters are skipped.
- Source buttons open TMDB in the browser. External pages are outside the app's spoiler filter.

This improves traceability and prevents invented reminder prose. It does not establish that TMDB's text is factually perfect, that all name matches are correct, or that every source avoids hindsight. Sparse summaries mean some characters get no reminder. Face-recognition accuracy and Ask/React answer quality are separate measurements.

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
