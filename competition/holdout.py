"""Out-of-fold benchmark for the RT-05 classifier on the public labels.

Each labeled record is predicted by a model trained only on the other folds, with the same
post-processing as detect.py (policy floor, actionable category, store resolution). The output
predictions CSV can be scored with the organizer evaluator for an honest held-out estimate.
It does not touch the hidden split and is not a hidden-split score.
"""
from __future__ import annotations

import argparse
import hashlib
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from detect import (ONLINE_ISSUES, PREDICTION_FIELDS, SEVERITIES, Classifier, Competition,  # noqa: E402
                                features, save_rows)


def fold_of(feedback_id, folds):
    return int(hashlib.sha256(feedback_id.encode()).hexdigest(), 16) % folds


def out_of_fold(competition, folds=5):
    labeled = [row for row in competition.rows if row['feedback_id'] in competition.labels]
    items = [(row, features(row), competition.labels[row['feedback_id']]) for row in labeled]
    output = []
    for fold in range(folds):
        train = [(tokens, labels) for row, tokens, labels in items if fold_of(row['feedback_id'], folds) != fold]
        models = {target: Classifier(train, target) for target in PREDICTION_FIELDS[1:]}
        for row, tokens, _ in items:
            if fold_of(row['feedback_id'], folds) != fold:
                continue
            issue, severity, actionable = (models[target].predict(tokens) for target in PREDICTION_FIELDS[1:])
            taxonomy = competition.taxonomy[issue]
            severity = max(severity, taxonomy['policy_severity_floor'], key=SEVERITIES.index)
            store = competition.resolve_store(row)
            actionable = int(actionable == '1' and taxonomy['is_actionable_category'] == '1'
                             and bool(store or issue in ONLINE_ISSUES))
            output.append({'feedback_id': row['feedback_id'], 'issue_type_id': issue, 'severity': severity,
                           'actionable': actionable})
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--feedback', required=True, type=Path)
    parser.add_argument('--out', required=True, type=Path)
    parser.add_argument('--folds', type=int, default=5)
    args = parser.parse_args()
    rows = out_of_fold(Competition(args.feedback), args.folds)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    save_rows(args.out, PREDICTION_FIELDS, rows)
    print(f'wrote {len(rows)} out-of-fold predictions to {args.out}')


if __name__ == '__main__':
    main()
