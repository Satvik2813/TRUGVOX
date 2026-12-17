import zipfile

from backend.competition_views import inspect_package

PRED = 'feedback_id,issue_type_id,severity,actionable\nFB-1,IT01,low,1\n'
FLAGS = 'as_of_week_start,store_id,issue_type_id,confidence,evidence_feedback_ids\n2026-07-13,ST-1,IT10,0.9,FB-1;FB-2\n'
CMD = 'python FULL_CODE/detect.py --feedback {feedback} --as-of {asof} --out {out}\n'


def build(path, extra=None, flags=FLAGS):
    with zipfile.ZipFile(path, 'w') as z:
        for name, body in {'README.md': '#', '.gitignore': '', 'submission/R5_predictions.csv': PRED,
                           'submission/R5_emerging_flags.csv': flags, 'submission/detector_cmd.txt': CMD,
                           'FULL_CODE/detect.py': '', **(extra or {})}.items():
            z.writestr(name, body)
    return path


def test_valid_package_passes(tmp_path):
    report = inspect_package(build(tmp_path / 'ok.zip'))
    assert report['ready'], report['checks']


def test_forbidden_files_and_weak_flags_fail(tmp_path):
    leaked = inspect_package(build(tmp_path / 'leak.zip', {'FULL_CODE/data/feedback.csv': 'x', 'FULL_CODE/.env': 'K=1'}))
    assert not leaked['ready']
    weak = FLAGS.replace('FB-1;FB-2', 'FB-1') + ''.join(f'2026-07-20,ST-{i},IT10,0.9,FB-1;FB-2\n' for i in range(4))
    report = inspect_package(build(tmp_path / 'weak.zip', flags=weak))
    failed = {c['check'] for c in report['checks'] if not c['ok']}
    assert failed == {'Every flag cites at least two feedback IDs', 'At most three flags in any week'}
