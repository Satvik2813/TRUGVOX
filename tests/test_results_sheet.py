import json
import sqlite3

from backend.google_delivery import GoogleDelivery
from backend.queue import DurableQueue
from backend.workspace_sync import ResultsSheetWorker


class FakeSheet(GoogleDelivery):
    def __init__(self, path, fail=False):
        super().__init__(path, None, 'sheet', 'folder', 'TRUGVOX_Results')
        self.rows, self.fail = [], fail

    def require_restricted(self, file_id):
        if self.fail:
            raise RuntimeError('provider down')

    def sheet_event(self, event_id, snapshot, kind='COMPLAINT'):
        self.rows.append((event_id, kind, snapshot))
        return {'spreadsheet': self.spreadsheet, 'tab': self.tab, 'row': len(self.rows) + 1}


def test_results_reach_sheet_once_without_supabase(tmp_path):
    path = tmp_path / 'trugvox.db'
    queue = DurableQueue(path)
    queue.put('prediction:p1', {'kind': 'prediction', 'id': 'p1', 'complaint_id': 'c1', 'issue_type_id': 'IT10',
                                'severity': 'high', 'actionable': True, 'provider': 'nvidia', 'recommended_action': 'Fix freezer'})
    sheet = FakeSheet(path)
    worker = ResultsSheetWorker(path, sheet)
    assert worker.run_once() == 'DONE'
    assert worker.run_once() == 'IDLE'
    (event_id, kind, snapshot), = sheet.rows
    assert kind == 'PREDICTION' and snapshot['id'] == 'c1' and snapshot['prediction_id'] == 'p1'
    assert snapshot['provider'] == 'nvidia' and snapshot['recommended_action'] == 'Fix freezer'
    with sqlite3.connect(path) as c:
        assert c.execute("SELECT step FROM integration_steps WHERE event_id=?", (event_id,)).fetchone()[0] == 'prediction_sheet'


def test_results_sheet_failure_backs_off(tmp_path):
    path = tmp_path / 'trugvox.db'
    DurableQueue(path).put('prediction:p2', {'kind': 'prediction', 'id': 'p2', 'complaint_id': 'c2'})
    worker = ResultsSheetWorker(path, FakeSheet(path, fail=True))
    assert worker.run_once() == 'RETRY'
    assert worker.run_once() == 'IDLE'
    assert ResultsSheetWorker(path, None).run_once() == 'DISABLED'
