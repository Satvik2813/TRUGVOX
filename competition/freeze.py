"""Build a data-only local baseline checkpoint from public RT-05 labels."""
import argparse
import hashlib
import json
from pathlib import Path

from detect import Classifier, Competition, PREDICTION_FIELDS, features


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--feedback', required=True, type=Path)
    parser.add_argument('--out', required=True, type=Path)
    args = parser.parse_args()
    official = Competition(args.feedback)
    training = [(features(row),official.labels[row['feedback_id']]) for row in official.rows
                if row['feedback_id'] in official.labels]
    models = {target:Classifier(training,target) for target in PREDICTION_FIELDS[1:]}
    encoded = json.dumps({
        'schema':'rt05-sparse-text-v1',
        'taxonomy_sha256':hashlib.sha256((args.feedback.parent/'issue_taxonomy.csv').read_bytes()).hexdigest(),
        'models':{target:{'priors':model.priors,'denominators':model.denominators,'weights':model.weights}
                  for target,model in models.items()},
    }, sort_keys=True, separators=(',', ':')).encode()
    with args.out.open('xb') as output:
        output.write(encoded)
    print(hashlib.sha256(encoded).hexdigest())


if __name__ == '__main__':
    main()
