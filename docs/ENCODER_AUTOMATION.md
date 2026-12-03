# Local encoder-research automation

**Status: cancelled at the user's request.** The scheduled job has been removed and evaluation
capture is off. Existing research files are retained. The workflow below describes the archived
experiment; do not reinstall or resume it without a new user request.

This workflow prepares data, runs a bounded control/TV-augmentation comparison, records epoch
checkpoints/curves, selects rejection rules on validation, and reports historical development
outcomes. It never edits the production encoder, galleries, matching thresholds or identity labels.
No frames are uploaded and no API key is used for this research workflow.

## Archived workflow

`experiments/encoder/automate.py` is the one-command runner. A per-user launchd job,
`com.goldfishbrain.encoder-research`, checks every **15 minutes** while Goldfish Brain's local
engine is available. It runs at low priority and uses two CPU threads for the frozen feature
extractor. The epoch optimizer can use the Mac's MPS GPU.

The initial comparison has completed. Later cycles wait for at least **20 newly human-labelled
training faces across two episodes**, and **10 validation faces from another episode**. These
are modest workflow triggers, not sufficient sample sizes for broad accuracy claims. After crop
preparation, the same minimums are checked against faces with usable detector landmarks.

There is at most one cycle at a time, two variants, a maximum of 20 epochs per variant, one
training attempt per 24 hours and a 5 GB automation workspace budget with reserved headroom.
New label versions are tracked so unchanged labels do not trigger repeated training. Failed
attempts have the same daily backoff. Each stage has a time limit. Scheduled child stages stop
when the engine disappears; idle checks do not read datasets when the app is closed.

Plans freeze dataset/model hashes and source hashes before training; future cycles also snapshot
the Python sources. A source change during training stops publication of the result. Epoch
selection uses validation loss. The run/policy winner is frozen **before** historical development
scoring. Production remains unchanged even when the development counters look better.

## What improved in the first automated comparison

Both the mild-augmentation control and stronger TV-style augmentation ran for five epochs and
selected epoch 0: neither justified changing encoder weights. The automation correctly retained
the original encoder.

Score/margin rejection rules were selected using separate reference-photo validation: 32 known
validation sources and 31 distractor sources spanning 15 other labelled actors. Four fixed
conditions per source gave 252 correlated validation views. Training augmentation used different
random transforms. This is synthetic stress validation, not 252 independent real scenes.

The selected baseline rule used a cosine cutoff of approximately **0.3889** and a top-two margin
of **0.1944**, with zero observed wrong accepts on that small validation set. Those numbers are
research outputs, not new app settings or calibrated probabilities.

| On the same 50 previously examined detected development crops | Original fixed cutoff | Validation-selected rule |
| --- | ---: | ---: |
| Correct names accepted | 22 | 32 |
| Wrong names accepted | 1 | 1 |
| Rejected | 27 | 17 |

The improvement is in acceptance/rejection, **not the neural encoder**. These crops contain 38
known faces and 12 unknowns from three episodes of one show, and were already used in earlier
research. This is not an untouched benchmark, full-frame recall, production-app replay, or proof
that the rule is safe across shows. Both rules used identical actor-mean galleries. No threshold
was chosen using these development outcomes. See [the original pilot](ENCODER_FINE_TUNING.md).

## Captures and human labels

During the experiment, Evaluation mode was enabled with the user's explicit approval and a
**500 MB cap**. It saved the display **only when Identify was pressed**, potentially including
other windows, with no background screenshots. Capture is now off following cancellation.
Settings → Evaluation provides separate controls for capture and corpus deletion.

Label new captures in the app's [Evaluate page](http://127.0.0.1:8000/ui/#/eval). Correct identities
remain a human task. Model guesses are never written as ground truth. Complete frames and unknown
people matter; labels marked prediction-revealed are excluded from this automation. The flag alone
does not establish independent blinded annotation, since a viewer may have seen the Identify card.

`data/training/automation/queue.json` freezes an episode's role before labels arrive. Existing
captures/groups stay historical development. New episodes from the training shows are assigned to
training or validation by a fixed seeded hash. Other shows/actors are reserved for final evaluation.
Actor overlap, duplicate images under different episodes, missing/deleted shows and modified image
bytes block eligibility. Queue roles do not change when labels or outcomes change.

Future training cycles copy only eligible, manually labelled training/validation face crops into
a new immutable dataset. They keep episode roles and verify source/label hashes. Reserved-final
frames are never opened by the training preparation stage. Final groups stay sealed for a separate
one-time evaluation protocol; the scheduled workflow does not repeatedly test against them.

## Inspect, run or stop

```sh
# Refresh intake/status only; does not train.
data/training/env/bin/python experiments/encoder/automate.py --check-only

# One bounded cycle, respecting label, daily and disk budgets.
data/training/env/bin/python experiments/encoder/automate.py

# Install/reinstall the per-user scheduled checks.
data/training/env/bin/python experiments/encoder/install_automation.py

# Stop/remove scheduled checks. Does not delete private research artifacts.
data/training/env/bin/python experiments/encoder/install_automation.py --uninstall

data/training/env/bin/python -m pytest experiments/encoder/tests/ -q
```

Private status, queue, settings, per-stage logs, plans, model artifacts and reports are under
`data/training/automation/`, which is git-ignored. `status.json` explains whether a job is waiting
for labels, a daily budget or disk space. Each completed cycle has `summary.json` and the detailed
validation/development reports. Deleting original evaluation captures does not delete already
created research snapshots/checkpoints; those are retained separately under `data/training/`.
Remove the job before deleting that research directory. No existing artifacts are auto-deleted.
