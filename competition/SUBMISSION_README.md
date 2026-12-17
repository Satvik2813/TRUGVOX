# TRUGVOX — RT-05 Voice-of-Store Engine

TRUGVOX turns online reviews, in-app comments, staff shift notes and call-centre transcripts into a
prioritised, routed weekly action list for Saffron Retail Group.

## Contents

- `submission/R5_predictions.csv`: one issue type, severity and actionable flag for every feedback record.
- `submission/R5_emerging_flags.csv`: weekly emerging-issue flags with cited evidence.
- `submission/detector_cmd.txt`: `python FULL_CODE/detect.py --feedback {feedback} --as-of {asof} --out {out}`.
- `FULL_CODE/`: all code. The detector and classifier (`competition/`), FastAPI backend (`backend/`), React demo
  app (`web/`), Supabase schema (`supabase/migrations/`), scripts and tests. See `FULL_CODE/LAYOUT.md`.

## Setup

Python 3.11 or newer. From this folder:

```
python -m venv .venv
.venv\Scripts\pip install -r FULL_CODE/requirements.txt        (macOS/Linux: .venv/bin/pip)
```

The detector needs no internet and no GPU.

## Data

The organiser pack is not included. Put its `data/` folder anywhere, for example `data/` next to this README,
and pass its `feedback.csv` with `--feedback`. The detector reads `feedback.csv`, `feedback_labels_train.csv`,
`store_master.csv`, `issue_taxonomy.csv` and `week_calendar.csv` from that folder and from nowhere else.

## Run the detector for one week

```
python FULL_CODE/detect.py --feedback data/feedback.csv --as-of 2026-07-13 --out week.csv
```

It writes the flags for the Monday–Sunday week containing `--as-of`, in the `R5_emerging_flags.csv` format.
Every week runs in under 10 seconds on a laptop CPU (limit: 10 minutes).

## Regenerate the full submission

```
python FULL_CODE/competition/detect.py --feedback data/feedback.csv --out out/
```

This writes `R5_predictions.csv`, `R5_emerging_flags.csv`, `detector_cmd.txt` and one HTML brief per region and
week (top 5 issues, evidence quotes, affected stores, trend arrow and owning function).

## Model

No downloaded model is used. A sparse multinomial text classifier for issue type, severity and actionability is
trained at run time from `feedback_labels_train.csv` in the `--feedback` folder (public labels only).
Severity is `max(policy floor, predicted impact)`. Actionable needs an operational issue type and a resolvable
store (from `store_id` or a locality named in the text), except IT23–IT29, which need no store.

## Causality (no future data)

Flags for each week are computed causally: as of that week's Sunday 23:59:59, using only feedback created up to
then and a classifier trained only on public labels available by that week. No dates, week numbers, store ids or
feedback ids are hard-coded. The packaged command reproduces every submitted week (26 of 26), and reproduces the
same flags on a copy with fresh ids and dates shifted by whole weeks. A planted, unseen incident is detected.

## Emerging-issue rule and escalation

Per store and issue type, weekly counts are normalised by store footfall and compared with up to eight previous
weeks; chain-wide and regional rises are separated from store-level spikes. Each flag cites at least two records
from that store, week and issue type, and at most three flags are raised per week. Escalation policy: critical →
immediate review, high → priority review, medium → department queue, low → routine monitoring.

## Demo application

`FULL_CODE/README.md` explains the TRUGVOX app: four feedback portals, a department portal and an admin dashboard.
It runs fully offline (SQLite, local model) or online (Supabase, Google Drive and Sheets, Groq speech-to-text and
NVIDIA Kimi K3.1 Pro analysis). On Windows, start `FULL_CODE/TRUGVOX.cmd` and choose a mode.

## Measured results (public training labels, official evaluate.py)

- Organiser baseline: primary 0.4808 (classification 0.579).
- TRUGVOX in-sample: primary 0.7102 (optimistic, scored on its own training labels).
- TRUGVOX 5-fold held-out classification: 0.771.
- Precision statement (in-sample): 96.9% of escalated records truly actionable; 97.9% of escalated
  high/critical records truly actionable.

The hidden split is scored by the organisers.
