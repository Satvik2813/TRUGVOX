"""Weekly, evidence-backed store signal screening from local records."""
import json
import math
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone

from fastapi import Depends, HTTPException
from pydantic import AwareDatetime, BaseModel, Field

from backend.access import principal
from backend.intelligence import Prediction

WEEK = timedelta(days=7)
BASELINE_WEEKS = 8
MIN_HISTORY = 4
FLAG_LIMIT = 3


def utc_start(day):
    return datetime(day.year, day.month, day.day, tzinfo=timezone.utc).timestamp()


def week_of(timestamp):
    day = datetime.fromtimestamp(timestamp, timezone.utc).date()
    return day - timedelta(days=day.weekday())


def latest_data_week(connection, current_week):
    """The most recent completed week that holds a normal week's worth of records (at least half the median).

    A workspace with an imported history (e.g. the organizer dataset) then opens on its latest real week instead of
    an empty calendar week; a handful of fresh test reports does not count as a week of data."""
    counts = [(date.fromisoformat(row[0]), row[1]) for row in connection.execute(
        "SELECT date(created,'unixepoch','weekday 0','-6 days') AS w,count(*) FROM complaints GROUP BY w ORDER BY w")]
    counts = [(week, n) for week, n in counts if week < current_week]
    if not counts:
        return None
    ordered = sorted(n for _, n in counts)
    floor = ordered[len(ordered) // 2] / 2
    return max(week for week, n in counts if n >= floor)


def upper_tail(count, total, share):
    # Sum the binomial tail from the observed count, avoiding cancellation near zero.
    term = math.exp(math.lgamma(total + 1) - math.lgamma(count + 1) - math.lgamma(total - count + 1)
                    + count * math.log(share) + (total - count) * math.log1p(-share))
    tail = term
    for k in range(count, total):
        term *= (total - k) / (k + 1) * share / (1 - share)
        tail += term
        if term <= tail * 1e-14:
            break
    return min(tail, 1.0)


def detect(week, records, footfall, *, actionable_only=False):
    """Screen one completed week. Each record represents one visible complaint."""
    volume, classified, issues, recent = Counter(), Counter(), Counter(), defaultdict(list)
    start = week - BASELINE_WEEKS * WEEK
    for row in records:
        period = week_of(row['created'])
        if not start <= period <= week or not row['store_id'] or not row['region']:
            continue
        location = row['region'], row['store_id']
        volume[location, period] += 1
        prediction = row.get('prediction')
        if prediction is None:
            continue
        classified[location, period] += 1
        if actionable_only and not prediction.actionable:
            continue
        issue = prediction.issue_type_id
        issues[location, period, issue] += 1
        if period == week:
            span = prediction.evidence[0]
            evidence = {'complaint_id': row['id'], **span.model_dump()}
            if row.get('evidence_source') == 'generated_transcript':
                evidence['source'] = 'generated_transcript'
            recent[location, issue].append(evidence)

    history = [week - index * WEEK for index in range(1, BASELINE_WEEKS + 1)]
    comparisons = {}
    for location, period in volume:
        if period != week or 2 * classified[location, week] < volume[location, week]:
            continue
        for name, denominators in [('footfall', footfall), ('feedback_volume', volume)]:
            prior = [day for day in history if denominators.get((location, day), 0) > 0
                     and 2 * classified[location, day] >= volume[location, day]]
            current = denominators.get((location, week), 0)
            if current and len(prior) >= MIN_HISTORY:
                comparisons[location] = name, current, prior, sum(denominators[location, day] for day in prior)
                break

    candidates = []
    for (location, issue), evidence in recent.items():
        if len(evidence) < 2 or location not in comparisons:
            continue
        basis, exposure, prior, historical_exposure = comparisons[location]
        count = len(evidence)
        historical_count = sum(issues[location, day, issue] for day in prior)
        expected = historical_count * exposure / historical_exposure
        if count < 2 * expected:
            continue
        probability = upper_tail(count, count + historical_count, exposure / (exposure + historical_exposure))
        if probability > .05:
            continue
        region, store = location
        candidates.append(dict(region=region, store_id=store, issue_type_id=issue, observed=count,
                               expected=expected, evidence=evidence[:3], basis=basis, exposure=exposure,
                               historical_exposure=historical_exposure, historical_count=historical_count,
                               baseline_weeks=len(prior), p_value=probability))

    for flag in candidates:
        location = flag['region'], flag['store_id']
        peers = {peer for peer, comparison in comparisons.items()
                 if peer != location and peer[0] == location[0] and comparison[0] == flag['basis']}
        matching = [other for other in candidates if other is not flag
                    and other['issue_type_id'] == flag['issue_type_id'] and other['basis'] == flag['basis']]
        regional = sum((other['region'], other['store_id']) in peers for other in matching)
        wider_regions = {other['region'] for other in matching if other['region'] != location[0]}
        flag['peer_stores'] = len(peers)
        flag['rising_peers'] = regional
        if wider_regions and len(matching) >= 2:
            flag['pattern'] = 'multi_region'
        elif regional >= 2:
            flag['pattern'] = 'regional'
        elif len(peers) >= 2:
            flag['pattern'] = 'store'
        else:
            flag['pattern'] = 'limited_peers'
    candidates.sort(key=lambda row: (row['p_value'], -row['observed'], row['region'], row['store_id'], row['issue_type_id']))
    return {'eligible_stores':len(comparisons), 'flag_limit':FLAG_LIMIT, 'candidate_count':len(candidates),
            'flags':candidates[:FLAG_LIMIT]}


class Footfall(BaseModel):
    region: str = Field(min_length=1, max_length=100)
    store_id: str = Field(min_length=1, max_length=100)
    week: date
    visits: int = Field(gt=0, le=1_000_000_000, strict=True)
    available_at: AwareDatetime


def register_emerging(app, db, auth):
    with db() as connection:
        connection.executescript("""
            CREATE TABLE IF NOT EXISTS weekly_footfall (
                region TEXT NOT NULL, store_id TEXT NOT NULL, week TEXT NOT NULL,
                available_at REAL NOT NULL, visits INTEGER NOT NULL CHECK(visits>0),
                recorded_by TEXT NOT NULL, PRIMARY KEY(region,store_id,week,available_at));
            CREATE INDEX IF NOT EXISTS complaints_by_receipt ON complaints(created);
            CREATE INDEX IF NOT EXISTS predictions_by_receipt ON local_predictions(complaint_id,created DESC,id DESC);
        """)

    @app.put('/api/v1/emerging-issues/footfall', dependencies=[Depends(auth)])
    def save_footfall(body: Footfall):
        user = principal.get()
        if (user.role != 'admin' or (user.regions and body.region not in user.regions)
                or (user.stores and body.store_id not in user.stores)):
            raise HTTPException(403, 'Store administrator access required')
        now = datetime.now(timezone.utc)
        current_week = week_of(now.timestamp())
        if (body.week.weekday() != 0 or not date(2000, 1, 1) <= body.week < current_week
                or not utc_start(body.week + WEEK) <= body.available_at.timestamp() <= now.timestamp()):
            raise HTTPException(422, 'Use a completed Monday-start week and a source availability time at or after its close')
        with db() as connection:
            values = (body.region, body.store_id, str(body.week), body.available_at.timestamp())
            connection.execute('INSERT OR IGNORE INTO weekly_footfall VALUES (?,?,?,?,?,?)',
                               (*values, body.visits, user.id))
            stored = connection.execute("""SELECT visits FROM weekly_footfall
                WHERE region=? AND store_id=? AND week=? AND available_at=?""", values).fetchone()
            if stored['visits'] != body.visits:
                raise HTTPException(409, 'Footfall differs at this availability time. Supply the source correction time.')
        return {'visits': body.visits}

    @app.get('/api/v1/emerging-issues', dependencies=[Depends(auth)])
    def emerging_issues(week: date | None = None):
        current_week = week_of(datetime.now(timezone.utc).timestamp())
        if week is None:
            with db() as connection:
                week = latest_data_week(connection, current_week) or current_week - WEEK
        if week.weekday() != 0 or not date(2000, 1, 1) <= week < current_week:
            raise HTTPException(422, 'Select a completed UTC week starting Monday')
        start = week - BASELINE_WEEKS * WEEK
        cutoff = utc_start(week + WEEK)
        with db() as connection:
            complaints = connection.execute("""SELECT c.id,c.created,c.payload,p.result,t.result AS transcript FROM visible_complaints c
                LEFT JOIN transcripts t ON t.complaint_id=c.id AND t.created<?
                LEFT JOIN local_predictions p ON p.id=(
                    SELECT id FROM local_predictions WHERE complaint_id=c.id AND created>=c.created
                      -- A live record counts only with a label that existed by the week's close. An imported organizer
                      -- record is labelled later by the pinned model from its own text alone, so its label carries no
                      -- later information and is used as of the week it belongs to.
                      AND (created<? OR json_extract(c.payload,'$.intake_source')='organizer_csv')
                    ORDER BY created DESC,id DESC LIMIT 1)
                WHERE c.created>=? AND c.created<? ORDER BY c.created,c.id""",
                (cutoff, cutoff, utc_start(start), cutoff)).fetchall()
            measurements = connection.execute("""SELECT * FROM weekly_footfall WHERE week BETWEEN ? AND ?
                AND available_at<=? ORDER BY available_at""", (str(start), str(week), cutoff)).fetchall()
        records = []
        for complaint in complaints:
            payload = json.loads(complaint['payload'])
            prediction = None
            evidence_source = payload.get('analysis_source')
            source = payload['text']
            if evidence_source == 'transcript' and complaint['transcript']:
                source = json.loads(complaint['transcript'])['text']
            if complaint['result']:
                try:
                    candidate = Prediction.model_validate_json(complaint['result'])
                    # IDs have already passed the official taxonomy gate at ingestion.
                    prediction = candidate.validate_against(source, {candidate.issue_type_id})
                except ValueError:
                    pass
            records.append(dict(id=complaint['id'], created=complaint['created'], region=payload['region'],
                                store_id=payload['store_id'], prediction=prediction,
                                evidence_source='generated_transcript' if evidence_source == 'transcript' else 'original_text'))
        visible_locations = {(row['region'], row['store_id']) for row in records}
        footfall = {((row['region'], row['store_id']), date.fromisoformat(row['week'])):row['visits']
                    for row in measurements if (row['region'], row['store_id']) in visible_locations}
        return {'week':week, **detect(week, records, footfall)}
