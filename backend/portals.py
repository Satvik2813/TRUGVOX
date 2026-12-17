"""Submission-only customer intake and store metadata for RT-05."""
import csv
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import HTTPException
from pydantic import BaseModel, Field

IST = timezone(timedelta(hours=5, minutes=30))
CUSTOMER_CHANNELS = {'online': 'online_review', 'in_app': 'in_app'}
CHANNELS = {**CUSTOMER_CHANNELS, 'staff': 'staff_shift_note', 'call_centre': 'call_centre_ticket'}


class CustomerFeedback(BaseModel):
    model_config = {'extra': 'forbid'}
    text: str = Field(min_length=1, max_length=20000)
    rating: int = Field(ge=1, le=5, strict=True)
    store: str = Field(min_length=1, max_length=100)


def read_stores(path):
    if not path:
        return {}
    with Path(path).open(encoding='utf-8-sig', newline='') as source:
        rows = csv.DictReader(source)
        if not {'store_id', 'store_name', 'region'}.issubset(rows.fieldnames or ()):
            raise ValueError('Store master requires store_id, store_name and region columns')
        stores = {}
        for row in rows:
            code = row['store_id']
            if not code or code in stores or code in ('unknown', 'online-only') or not row['store_name'] or not row['region']:
                raise ValueError('Invalid or duplicate store master entry')
            stores[code] = {'name': row['store_name'], 'region': row['region']}
            for field in ('city', 'state', 'format', 'opened_date'):
                if row.get(field):
                    stores[code][field] = row[field]
            for field in ('size_sqft', 'avg_weekly_footfall'):
                if row.get(field):
                    stores[code][field] = int(row[field])
        return stores


def store_location(stores, selection):
    if selection in ('unknown', 'online-only'):
        return None, None, selection
    if selection not in stores:
        raise HTTPException(422, 'Choose a listed store, Unknown or Online-only')
    return selection, stores[selection]['region'], 'identified'


def receipt(row):
    return {
        'feedback_id': row['id'],
        'channel': CHANNELS[row['payload']['channel']],
        'created_at': datetime.fromtimestamp(row['created'], IST).isoformat(),
    }
