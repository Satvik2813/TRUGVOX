"""Package a generated RT-05 submission with the local product and detector code."""
import argparse
import csv
import re
import zipfile
from pathlib import Path

from detect import FLAG_FIELDS, PREDICTION_FIELDS

ROOT = Path(__file__).resolve().parents[1]
ARTIFACTS = {'R5_predictions.csv': PREDICTION_FIELDS, 'R5_emerging_flags.csv': FLAG_FIELDS}
CODE_FOLDERS = ('backend', 'web', 'competition', 'scripts', 'tests', 'supabase/migrations')
DETECTOR_COMMAND = 'python FULL_CODE/detect.py --feedback {feedback} --as-of {asof} --out {out}'
ENTRYPOINT = '''"""Official RT-05 detector entry point; runs competition/detect.py with the same arguments."""
import runpy
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.argv[0] = str(HERE / 'competition' / 'detect.py')
runpy.run_path(sys.argv[0], run_name='__main__')
'''
LAYOUT = '''# FULL_CODE layout

| RT-05 folder | Here |
| --- | --- |
| detect.py | `detect.py` (entry point) -> `competition/detect.py` |
| frontend | `web/` (React intake portals, admin and department dashboards) |
| backend | `backend/` (FastAPI) |
| intelligence | `competition/` and `backend/local_model.py`, `backend/nvidia_analysis.py` |
| database | `supabase/migrations/` (online) and SQLite schema in `backend/` (offline) |
| reports | `backend/exports.py` and `competition/detect.py` (weekly regional briefs) |
| tests | `tests/` |
'''


def package(submission, destination, team_id):
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,50}', team_id):
        raise ValueError('Team ID must contain only letters, digits, hyphens and underscores')
    for name, columns in ARTIFACTS.items():
        with (submission / name).open(encoding='utf-8-sig', newline='') as source:
            if tuple(next(csv.reader(source), ())) != columns:
                raise ValueError(f'{name} does not match the RT-05 column contract')
    detector = DETECTOR_COMMAND
    if (submission / 'detector_cmd.txt').read_text(encoding='utf-8').strip() != detector:
        raise ValueError('Detector command does not match the packaged entry point')
    destination.mkdir(parents=True, exist_ok=True)
    archive = destination / f'{team_id}_R5.zip'
    with zipfile.ZipFile(archive, 'x', compression=zipfile.ZIP_DEFLATED) as output:
        output.writestr('README.md', (ROOT / 'competition' / 'SUBMISSION_README.md').read_text(encoding='utf-8'))
        output.write(ROOT / '.gitignore', '.gitignore')
        output.writestr('FULL_CODE/detect.py', ENTRYPOINT)
        output.writestr('FULL_CODE/LAYOUT.md', LAYOUT)
        for name in [*ARTIFACTS, 'detector_cmd.txt']:
            output.write(submission / name, 'submission/' + name)
        for name in ('README.md', 'requirements.txt', 'requirements.lock', 'TRUGVOX.cmd'):
            output.write(ROOT / name, 'FULL_CODE/' + name)
        for folder in CODE_FOLDERS:
            for path in sorted((ROOT / folder).iterdir()):
                if path.is_file() and (path.suffix in ('.py', '.js', '.jsx', '.css', '.html', '.md', '.sql', '.ps1')
                                       or (folder == 'web' and path.name in ('package.json', 'package-lock.json'))):
                    output.write(path, 'FULL_CODE/' + path.relative_to(ROOT).as_posix())
        for bundle in sorted((ROOT / 'web' / 'dist').glob('*.js')):
            output.write(bundle, 'FULL_CODE/web/dist/' + bundle.name)
        for asset in ('icon.png', 'wordmark.png'):
            output.write(ROOT / 'web' / 'brand' / asset, 'FULL_CODE/web/brand/' + asset)
    return archive


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--submission', required=True, type=Path)
    parser.add_argument('--out', required=True, type=Path)
    parser.add_argument('--team-id', required=True)
    args = parser.parse_args()
    print(package(args.submission, args.out, args.team_id))


if __name__ == '__main__':
    main()
