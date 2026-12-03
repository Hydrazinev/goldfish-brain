# Real-label verifier pilot

This experiment trains a **logistic match verifier**, not the InsightFace encoder. It predicts whether a proposed top-1 name is correct from two existing features: cosine similarity and the margin to the runner-up. Embedding weights, galleries, app thresholds and active calibration are unchanged.

## Run: 2026-11-30

- Data: **50 explicitly labelled detected faces** from **3 episodes of one show**. One training example per proposed face, not one per candidate or augmentation. Labels saved after predictions were revealed are excluded. Captured image hashes are checked; pixels are not decoded or uploaded.
- Split: fixed seed 41, by complete episode groups, **36 training faces / 14 test faces**. The manifest is written before fitting. Identical image hashes cannot cross partitions. There is no separate validation split in this small pilot; hyperparameters and the decision threshold are fixed, with no test-set tuning.
- Loss: summed binary cross-entropy plus `0.5 * L2 * ||weights||²`; `L2=1`, intercept unpenalised. Features are standardised using training statistics only.
- Optimizer: full-batch Newton/IRLS, maximum 50 iterations, convergence tolerance `1e-8`. **Converged in 7 iterations.** This optimizer does not use minibatch epochs.
- Decision threshold: 0.5 for the verifier. Baseline: the existing raw similarity cutoff of 0.5. The tentative possible-match tier is a different UI policy and is not counted as a confident baseline acceptance here.

| Held-out identity proposals (14) | Existing cutoff | Trained verifier |
|---|---:|---:|
| Correct names accepted | 8 | 13 |
| Incorrect names accepted | 0 | 0 |
| Correct proposals rejected | 5 | 0 |
| Incorrect proposals rejected | 1 | 1 |

The verifier's test log loss was 0.1114 and Brier score 0.01595. The sample is far too small to infer a reliable population error rate. **It is not deployed.** Zero observed wrong acceptances does not establish zero risk.

## What this does and does not establish

This is evidence that the training/evaluation workflow runs and that the learned decision boundary helped on this particular held-out episode. It is not evidence of broad streaming accuracy. Training and test share show identities; samples were manually selected, some frames are only partially labelled, and scenes can be correlated. Partial labels can supervise an explicitly named face but cannot establish whole-frame detection or identification recall. There is only one test episode, so no meaningful episode-bootstrap interval is reported.

Gather substantially more blind-labelled examples across shows, extra/non-gallery faces, lighting, poses and gallery versions before selecting a production rule. Freeze a larger untouched test set before tuning. Do not repeatedly optimise against this pilot episode and keep quoting it as held out.

## Reproduce locally

```sh
venv/bin/python scripts/train_verifier.py --out-dir data/eval/verifier/a-new-run
```

The output directory must not exist. `manifest.json`, `model.json` and `report.json` are private, git-ignored artifacts. They contain no API keys; the manifest contains private frame IDs, labels and gallery metadata and must stay local. The script never installs the trained parameters into the app.

Interview wording: **“Trained a logistic face-match verifier on scores from frozen face embeddings, using episode-held-out real labels.”** Always qualify this as a small pilot. Do not say the face encoder was trained or fine-tuned, and do not combine these results with the separate synthetic 78% → 86.9% gallery experiment.
