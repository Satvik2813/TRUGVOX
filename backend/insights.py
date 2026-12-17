"""Scoped analytics for the RT-05 admin modules. Every count derives from visible local records."""
import json
from collections import Counter, defaultdict
from datetime import datetime, timedelta

from fastapi import Depends, HTTPException, Query

from backend.access import principal
from backend.language import estimate
from backend.metadata import _scripts
from backend.portals import CHANNELS, IST

SEVERITIES = ('critical', 'high', 'medium', 'low')
# Implementation policy (organizers specify no response deadlines).
ESCALATION = {'critical': 'Immediate review', 'high': 'Priority review',
              'medium': 'Department queue', 'low': 'Routine monitoring'}


def _week(created):
    moment = datetime.fromtimestamp(created, IST)
    return (moment - timedelta(days=moment.weekday())).date().isoformat()


def register_insights(app, db, auth, stores):
    def admin_only():
        if principal.get().role != 'admin':
            raise HTTPException(403, 'Administrator access required')

    @app.get('/api/v1/insights', dependencies=[Depends(auth)])
    def insights(weeks: int = Query(default=8, ge=1, le=52)):
        with db() as c:
            rows = [dict(r) for r in c.execute('SELECT id,payload,review,created,status FROM visible_complaints')]
            latest = {}
            for p in c.execute('SELECT p.complaint_id,p.result FROM local_predictions p '
                               'JOIN visible_complaints v ON v.id=p.complaint_id ORDER BY p.created'):
                latest[p['complaint_id']] = json.loads(p['result'])
        channels = defaultdict(lambda: {'count': 0, 'ratings': []})
        model_sev, review_sev, escalation = Counter(), Counter(), Counter()
        declared, detected, scripts, estimated = Counter(), Counter(), Counter(), Counter()
        weekly_channel = defaultdict(Counter)
        weekly_issue = defaultdict(Counter)
        region_week_issue = defaultdict(lambda: defaultdict(Counter))
        queue = []
        for row in rows:
            payload = json.loads(row['payload'])
            channel = CHANNELS.get(payload.get('channel'), payload.get('channel'))
            week = _week(row['created'])
            channels[channel]['count'] += 1
            if payload.get('rating') is not None:
                channels[channel]['ratings'].append(payload['rating'])
            weekly_channel[week][channel] += 1
            declared[payload.get('language') or 'Not declared'] += 1
            estimated[estimate(payload.get('text') or '')[0]] += 1
            top = _scripts(payload.get('text') or '')
            scripts[top[0]['script'] if top else 'No text'] += 1
            review = json.loads(row['review']) if row['review'] else None
            prediction = latest.get(row['id'])
            if review:
                review_sev[review['severity']] += 1
            if prediction:
                model_sev[prediction['severity']] += 1
                detected[prediction.get('detected_language') or 'Not reported'] += 1
                issue = prediction['issue_type_id']
                weekly_issue[week][issue] += 1
                region = payload.get('region') or 'Unresolved'
                region_week_issue[region][week][issue] += 1
            # Human review takes precedence over the model suggestion.
            severity = (review or prediction or {}).get('severity')
            actionable = (review or prediction or {}).get('actionable')
            if severity and actionable:
                escalation[severity] += 1
                if severity in ('critical', 'high'):
                    queue.append({'id': row['id'], 'severity': severity, 'source': 'human review' if review else 'model suggestion',
                                  'channel': channel, 'store_id': payload.get('store_id'), 'region': payload.get('region'),
                                  'issue_type_id': (prediction or {}).get('issue_type_id'),
                                  'department': (review or {}).get('department') or (prediction or {}).get('owner_department'),
                                  'created_at': datetime.fromtimestamp(row['created'], IST).isoformat(),
                                  'policy': ESCALATION[severity]})
        recent = sorted(weekly_channel)[-weeks:]
        queue.sort(key=lambda r: (SEVERITIES.index(r['severity']), r['created_at']), reverse=False)
        top_five = {}
        for region, by_week in region_week_issue.items():
            ordered = sorted(by_week)
            if not ordered:
                continue
            current = ordered[-1]
            previous = by_week[ordered[-2]] if len(ordered) > 1 else Counter()
            top_five[region] = {'week_start': current, 'issues': [
                {'issue_type_id': issue, 'cases': n, 'previous': previous[issue],
                 'trend': 'up' if n > previous[issue] else 'down' if n < previous[issue] else 'flat'}
                for issue, n in by_week[current].most_common(5)]}
        return {
            'total': len(rows), 'classified': len(latest),
            'channels': {k: {'count': v['count'], 'avg_rating': round(sum(v['ratings']) / len(v['ratings']), 2) if v['ratings'] else None,
                             'rated': len(v['ratings'])} for k, v in channels.items()},
            'severity': {'model': {s: model_sev[s] for s in SEVERITIES}, 'review': {s: review_sev[s] for s in SEVERITIES}},
            'escalation': [{'severity': s, 'policy': ESCALATION[s], 'actionable': escalation[s]} for s in SEVERITIES],
            'escalation_queue': queue[:100],
            'languages': {'declared': dict(declared.most_common()), 'detected': dict(detected.most_common()),
                          'scripts': dict(scripts.most_common()), 'estimated': dict(estimated.most_common())},
            'trend': [{'week_start': w, 'channels': dict(weekly_channel[w]), 'issues': dict(weekly_issue[w].most_common(10))}
                      for w in recent],
            'regional_top_five': top_five,
            'policy_note': 'Escalation tiers are a TRUGVOX implementation policy; organizers specify no response deadlines.',
        }

    @app.get('/api/v1/audit-log', dependencies=[Depends(auth), Depends(admin_only)])
    def audit_log(limit: int = Query(default=200, ge=1, le=1000), event: str = ''):
        with db() as c:
            sql = ('SELECT a.id,a.complaint_id,a.event,a.detail,a.created FROM audit a '
                   'JOIN visible_complaints v ON v.id=a.complaint_id')
            args = []
            if event:
                sql += ' WHERE a.event=?'
                args.append(event)
            rows = c.execute(sql + ' ORDER BY a.id DESC LIMIT ?', (*args, limit)).fetchall()
            events = [r[0] for r in c.execute('SELECT DISTINCT event FROM audit ORDER BY event')]
        return {'events': events, 'entries': [
            {'id': r['id'], 'complaint_id': r['complaint_id'], 'event': r['event'], 'detail': json.loads(r['detail']),
             'created_at': datetime.fromtimestamp(r['created'], IST).isoformat()} for r in rows]}

    @app.get('/api/v1/users', dependencies=[Depends(auth), Depends(admin_only)])
    def users():
        with db() as c:
            columns = {r['name'] for r in c.execute('PRAGMA table_info(local_users)')}
            rows = c.execute('SELECT * FROM local_users ORDER BY role,id').fetchall()
            bound = {r['local_user'] for r in c.execute('SELECT local_user FROM portal_identities')}
        return [{'id': r['id'], 'role': r['role'], 'active': bool(r['active']), 'regions': json.loads(r['regions']),
                 'stores': json.loads(r['stores']), 'hr_access': bool(r['hr_access']),
                 'department': r['department'] if 'department' in columns else None,
                 'intake_portal': r['intake_portal'] if 'intake_portal' in columns else None,
                 'hosted_identity': r['id'] in bound} for r in rows]
