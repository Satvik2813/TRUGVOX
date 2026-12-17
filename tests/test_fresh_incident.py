"""Fresh, unseen incident test for the RT-05 detector.

Plants a synthetic refrigeration incident (new feedback IDs, one store, one week) into a private copy
of the organizer data and checks that the as-of detector flags it from the planted evidence only.
The planted rows are test fixtures, never mixed into organizer files or submissions.
"""
import csv
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
DATA = Path(os.environ.get('TRUGVOX_ORGANIZER_DATA',
                           Path.home() / '.trugvox/organizer/rt05-39bdaa32c5b3/pack/R5_Voice_of_Store_Engine/data'))
WEEK = '2026-07-13'
STORE = 'ST-ATCXB'
PLANTED = [
    ('FB-ZTEST001', 'online_review', '2026-07-14T10:05:00', 'Freezer not working, all the ice cream had melted.'),
    ('FB-ZTEST002', 'in_app', '2026-07-14T18:40:00', 'Frozen peas were thawed and soft, freezer is not cold at all.'),
    ('FB-ZTEST003', 'staff_shift_note', '2026-07-15T07:15:00', 'Chiller unit 2 down since night, dairy melting, temperature 14C.'),
    ('FB-ZTEST004', 'call_centre_ticket', '2026-07-15T12:30:00', 'Customer says ice cream melted in the freezer section, freezer not cooling.'),
    ('FB-ZTEST005', 'online_review', '2026-07-16T19:10:00', 'Freezer section warm again, kulfi pighal gayi.'),
    ('FB-ZTEST006', 'staff_shift_note', '2026-07-17T08:00:00', 'Freezer compressor failed again, frozen stock thawing, need technician.'),
]


@pytest.mark.skipif(not (DATA / 'feedback.csv').is_file(), reason='Organizer pack not available on this machine')
def test_detector_flags_a_planted_unseen_incident(tmp_path):
    copy = tmp_path / 'data'
    shutil.copytree(DATA, copy)
    with (copy / 'feedback.csv').open('a', encoding='utf-8', newline='') as output:
        writer = csv.writer(output)
        for feedback_id, channel, created, text in PLANTED:
            writer.writerow([feedback_id, channel, created, STORE, '1' if channel in ('online_review', 'in_app') else '', text])
    out = tmp_path / 'flags.csv'
    subprocess.run([sys.executable, str(ROOT / 'competition' / 'detect.py'), '--feedback', str(copy / 'feedback.csv'),
                    '--as-of', WEEK, '--out', str(out)], check=True, timeout=600)
    with out.open(encoding='utf-8') as source:
        flags = list(csv.DictReader(source))
    planted = {row[0] for row in PLANTED}
    match = [f for f in flags if f['store_id'] == STORE and f['issue_type_id'] == 'IT10']
    assert match, flags
    cited = set(match[0]['evidence_feedback_ids'].split(';'))
    assert len(cited) >= 2 and cited <= planted
    assert len(flags) <= 3
    # The original organizer file is untouched.
    assert 'FB-ZTEST001' not in (DATA / 'feedback.csv').read_text(encoding='utf-8')
