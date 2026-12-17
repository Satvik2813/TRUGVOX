"""Scope-aware operational overview; all values derive from local records."""
import json
from collections import Counter
from datetime import datetime, timezone
from fastapi import Depends

def register_overview(app, db, auth):
    @app.get('/api/v1/overview', dependencies=[Depends(auth)])
    def overview(region: str = '', store: str = ''):
        with db() as c:
            all_rows = [dict(r) for r in c.execute('SELECT * FROM visible_complaints ORDER BY created')]
            selected = [r for r in all_rows if (not region or json.loads(r['payload'])['region'] == region)
                        and (not store or json.loads(r['payload'])['store_id'] == store)]
            ids = {r['id'] for r in selected}
            incidents = [dict(r) for r in c.execute('SELECT * FROM visible_incidents ORDER BY updated DESC') if r['complaint_id'] in ids]
            classified = sum(row[0] in ids for row in c.execute(
                'SELECT DISTINCT p.complaint_id FROM local_predictions p JOIN visible_complaints c ON c.id=p.complaint_id'))
        channels, days, severity, departments = Counter(), Counter(), Counter(), Counter()
        for row in selected:
            p = json.loads(row['payload'])
            channels[p['channel']] += 1
            days[datetime.fromtimestamp(row['created'], timezone.utc).strftime('%Y-%m-%d')] += 1
            if row['review']:
                r = json.loads(row['review'])
                severity[r['severity']] += 1
        open_incidents = [r for r in incidents if r['state'] not in ('RESOLVED', 'DISMISSED')]
        for r in open_incidents:
            departments[r['department']] += 1
        return {'total': len(selected), 'reviewed': sum(r['review'] is not None for r in selected), 'classified': classified,
                'open_incidents': len(open_incidents), 'stores': len({json.loads(r['payload'])['store_id'] for r in selected}),
                'reviewed_high_critical': severity['high'] + severity['critical'], 'channels': dict(channels),
                'activity': [{'date': k, 'count': v} for k, v in sorted(days.items())], 'severity': dict(severity),
                'departments': dict(departments), 'incidents': open_incidents[:8],
                'filters': {'regions': sorted({v for r in all_rows if (v := json.loads(r['payload'])['region'])}),
                            'stores': sorted({v for r in all_rows if (not region or json.loads(r['payload'])['region'] == region)
                                              and (v := json.loads(r['payload'])['store_id'])})}}
