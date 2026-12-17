# Independent RT-05 execution

Use the official organizer pack outside the repository. The detector reads the supplied feedback, public training labels, taxonomy, store master and calendar from the folder containing `--feedback`. It uses their original identifiers and IST timestamps. It fits a CPU-only text baseline from public labels available by each weekly cutoff. It leaves the production model choice and cloud providers independent.

From the repository root, use the app virtual environment and a separate output directory.

```powershell
.\.venv\Scripts\python competition/detect.py --feedback PATH_TO_PACK/data/feedback.csv --out PRIVATE_OUTPUT
.\.venv\Scripts\python competition/detect.py --feedback PATH_TO_PACK/data/feedback.csv --as-of 2026-07-13 --out PRIVATE_OUTPUT/week.csv
.\.venv\Scripts\python competition/package.py --submission PRIVATE_OUTPUT --out PRIVATE_OUTPUT --team-id TEAM_ID
```

The first command writes the required CSVs and command file plus one printable HTML brief per region and week. The second writes one week's flags. The last command uses the actual team ID to produce an uploadable archive. Test the command from the extracted archive root.

Inside the archive, `FULL_CODE/detect.py` is the official entry point and runs `FULL_CODE/competition/detect.py`, so `detector_cmd.txt` is `python FULL_CODE/detect.py --feedback {feedback} --as-of {asof} --out {out}`. The admin page **Official Submission Export** checks the package structure, schemas, flag evidence, the three-per-week flag budget, and that no organizer data, secrets, models or environments are included.

## Benchmarks and acceptance runs

```powershell
.\.venv\Scripts\python competition/holdout.py --feedback PATH_TO_PACK/data/feedback.csv --out PRIVATE_OUTPUT/holdout/R5_predictions.csv
```

This writes 5-fold out-of-fold predictions for the labelled records; score them with the organizer evaluator for an honest classification estimate. Store benchmark JSON in `<competition dir>/../benchmarks/` to show it under **Model Benchmarks**. `tests/test_fresh_incident.py` plants a synthetic unseen incident in a private copy of the pack and checks that the as-of detector flags it from the planted evidence only.

To score the public labels, install the organizer evaluator's NumPy and pandas dependencies in an isolated environment, then run their unchanged evaluator.

```powershell
python PATH_TO_PACK/evaluate.py --submission PRIVATE_OUTPUT/R5_predictions.csv --truth PATH_TO_PACK/data/feedback_labels_train.csv --out PRIVATE_OUTPUT/score.json
```

Set `TRUGVOX_COMPETITION_DIR` to the private output directory to display its evaluator JSON and downloads in the admin dashboard. For the dashboard ZIP download, use the preview name `TRUGVOX_R5.zip`. A checked-in score is not expected. Scoring against the public training labels is an in-sample workflow check. Hidden-split results require official judging.

The baseline estimates issue, severity and actionability from lexical features. It uses the taxonomy's severity floors and separates the original store field from the inferred store. Reports and flags use only feedback available by that week's Sunday. Report classifications are provisional and feedback remains unverified.

## Local dashboard demonstration checkpoint

Create a data-only provisional checkpoint from the public training labels. The script prints its SHA-256.

```powershell
.\.venv\Scripts\python competition/freeze.py --feedback PATH_TO_PACK/data/feedback.csv --out PRIVATE_OUTPUT/rt05-local-model.json
```

For an isolated offline dashboard workspace, set `TRUGVOX_DATA` to a fresh private directory, `TRUGVOX_MODE=offline`, `TRUGVOX_LOCAL_CHECKPOINT` to the generated file, and `TRUGVOX_LOCAL_CHECKPOINT_SHA256` to the printed digest. Set `TRUGVOX_ISSUE_TAXONOMY` and `TRUGVOX_STORE_MASTER` to the official CSV files. Startup verifies both model and taxonomy checksums before enabling local inference. The fixed checkpoint is for the local product demonstration. The official detector fits each week independently from public labels available by that week's cutoff.
