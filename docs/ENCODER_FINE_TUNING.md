# Epoch-based face-encoder fine-tuning pilot

Follow-up: [bounded research automation and a provisional rejection-rule improvement](ENCODER_AUTOMATION.md).

Run date: **2026-12-03**. This is a completed local research experiment. The app still uses its
original pretrained encoder. The pilot did not demonstrate an improvement worth deploying.

## What was actually trained

The starting point is the already-installed InsightFace `buffalo_l` recognition model,
`w600k_r50.onnx`: an ArcFace ResNet-50. Its convolutional prefix stayed frozen. PyTorch trained
the original 25,088→512 embedding projection and final batch-normalisation affine parameters:
**12,846,592 encoder parameters**, plus a **15,360-parameter** temporary identity classifier.
Batch-normalisation running statistics stayed frozen. The classifier is discarded for inference.

This is **selected-layer fine-tuning of an existing encoder**, not a new architecture or training
from scratch. It is separate from the earlier logistic match-verifier experiment. ONNX Runtime
cached the frozen convolutional features, reducing GPU/memory requirements. No alternative encoder
weights were downloaded. Original and exported model hashes, numerical parity and the changed
initializer names are recorded privately. Only `fc.weight`, `fc.bias`, `features.weight` and
`features.bias` changed. Every other pretrained initializer remained unchanged.

## Frozen data and training setup

| Item | Pilot configuration / result |
| --- | --- |
| Source | Existing local actor-reference folders; weak folder labels, not newly human-audited identities |
| Available aligned references | 225 unique source photos after preparation |
| Weight-training subset | 105 photos, 30 actors |
| Training augmentation | Original plus two deterministic degraded variants per training source: 315 examples/epoch |
| Validation | 32 reference photos, with source/dHash near-duplicate groups kept together |
| Identity holdout | All actors from the real-frame evaluation show excluded from fine-tuning across every show |
| Loss | ArcFace angular-margin cross-entropy + 0.5 × cosine-distance anchor to the original embedding |
| ArcFace | Margin 0.2 radians; scale 32 |
| Optimizer | AdamW; encoder LR 5e-6, classifier LR 1e-3, weight decay 1e-4 |
| Scheduler / batches | Cosine annealing; batch size 16 |
| Epoch budget | Maximum 20; **7 completed**, with patience 5 |
| Selection | Minimum validation ArcFace loss; **epoch 2 selected** |
| Early-stop delta | Relative fraction 1e-4, with an absolute floor of 1e-12 |
| Hardware / environment | Apple M5, 16 GB; MPS GPU; Python 3.11.15; PyTorch 2.8.0 |
| Initial / best validation loss | 9.62188e-6 → 8.75383e-6 |
| Reference validation top-1 | 32/32 before and after; this is not real-frame accuracy |

The dataset/split manifest was written before optimization. The training configuration and package
lock were written before feature caching/training. Epoch selection never read real-frame outcomes.
MPS seeds are recorded, but bitwise determinism across machines/platforms is not guaranteed.

## Development comparison — no improvement demonstrated

Evaluation used **50 explicitly labelled, detected face crops** from three episodes of one show:
38 known-actor faces and 12 labelled unknown/non-gallery faces. The show and its actors were held
out from this fine-tuning. These frames were already examined in earlier experiments, so this is
**development evidence, not an untouched final test**. Labels marked prediction-revealed were
excluded; that flag alone cannot prove independent blinded annotation.

Both encoders used identical frozen enrollment photos and normalized per-actor mean galleries,
with a fixed cosine cutoff of 0.5. This isolates encoder changes; it is **not** a replay of the
app's production augmented FAISS gallery, possible-match UI or one-to-one multi-face assignment.

| On these 50 detected crops | Frozen encoder | Fine-tuned encoder |
| --- | ---: | ---: |
| Correct names accepted | 22 | 22 |
| Wrong names accepted | 1 | 1 |
| Rejected | 27 | 27 |
| Correct top-1 among 38 known faces, ignoring cutoff | 36 | 36 |
| False accepts among 12 unknown faces | 1 | 1 |

All observed decisions were identical; similarity scores did change. Encoder-only CPU timings
were approximately 61 ms/face for both, using batches of eight and two threads. These short-run
timings exclude detection, capture, UI and file loading; they are not app latency guarantees.

The unknown false-accept estimate is 1/12 with a Wilson interval of roughly **1.5%–35.4%** under
an independent-crop assumption. Faces/scenes can be correlated. Paired episode bootstrap used
1,000 resamples, but only three clusters; its zero decision-difference intervals do not prove
population equivalence or zero risk. No claim of broad real-world accuracy is justified.

Three labelled faces without matched detector landmarks, five prediction-revealed frames and
three unlabelled frames were excluded before scoring. All frames were partially labelled, so this
does not measure full-frame detection/identification recall. Pretrained celebrity identities may
overlap evaluation actors even though the fine-tuning identities are disjoint.

## Artifacts and reproduction

Private artifacts are git-ignored under `data/training/`:

- `encoder-pilot-v1/`: frozen crops/manifest, source hashes, exclusions and a future holdout reservation.
- `runs/encoder-pilot-v2/`: config, exact package versions, history CSV/JSON, PNG/SVG learning curves,
  `best.pt`, `last.pt`, exported `best.onnx`/`last.onnx`, and a parameter/parity audit.
- `runs/encoder-pilot-v2/development/`: protocol frozen before scoring, detailed predictions,
  counters and paired bootstrap report.

The first preflight run is retained separately: its absolute early-stop tolerance exceeded the
entire near-zero initial loss. That mechanical criterion was corrected to relative tolerance;
dataset, augmentation and hyperparameters otherwise stayed fixed. No development scores selected
that correction. The v2 run above is the reported experiment.

```sh
python3.11 -m venv data/training/env
data/training/env/bin/python -m pip install -r requirements-training.txt

# Preparation uses the existing app environment for the existing detector; no app data is changed.
NO_ALBUMENTATIONS_UPDATE=1 venv/bin/python experiments/encoder/prepare.py \
  --out-dir data/training/a-new-dataset

data/training/env/bin/python experiments/encoder/train.py \
  --dataset data/training/a-new-dataset --out-dir data/training/runs/a-new-run \
  --epochs 20 --patience 5 --device auto

data/training/env/bin/python experiments/encoder/evaluate.py \
  --dataset data/training/a-new-dataset --run-dir data/training/runs/a-new-run \
  --out-dir data/training/runs/a-new-run/development

data/training/env/bin/python -m pytest experiments/encoder/tests/ -q
```

Existing output directories are never overwritten. Original weights are only read. Crops and
manifests are hash-checked; paths cannot escape the dataset. No faces are uploaded. Public source
does not include the private dataset/checkpoints, so exact numerical reproduction needs those
local inputs. Base model/data usage terms still apply; the source license does not relicense them.

## Next evidence required

The clean-photo validation task is already saturated. A useful follow-up needs more varied,
correctly labelled training examples and new, complete real-frame labels from several reserved
shows/episodes, including substantially more unknown faces. `holdout_reservation.json` records a
cutoff and excluded existing groups before fitting; it does not collect data or manufacture a
benchmark. The current scorer refuses `--final` for this previously examined corpus. A separate
final protocol on newly collected reserved data has not yet been run.

Keep the existing production encoder. Deployment would additionally require rebuilding separate
galleries for changed embeddings and validating new thresholds/calibration before any app switch.

Honest résumé wording: **“Fine-tuned 12.8M embedding-layer parameters of a pretrained face encoder
using ArcFace loss and PyTorch/MPS, with epoch checkpointing and actor-disjoint development
evaluation; retained the baseline after the pilot showed no decision-level gain.”**

References: [ArcFace paper](https://openaccess.thecvf.com/content_CVPR_2019/html/Deng_ArcFace_Additive_Angular_Margin_Loss_for_Deep_Face_Recognition_CVPR_2019_paper.html),
[InsightFace model zoo](https://github.com/deepinsight/insightface/tree/master/model_zoo),
[PyTorch installation](https://pytorch.org/get-started/locally/).
