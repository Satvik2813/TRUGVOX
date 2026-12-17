"""Read the organizer taxonomy used by the local inference engine."""
import csv
import os
from pathlib import Path

SEVERITIES = ("low", "medium", "high", "critical")


def read_taxonomy():
    path = os.environ.get('TRUGVOX_ISSUE_TAXONOMY')
    if not path:
        return {}
    with Path(path).open(encoding='utf-8-sig', newline='') as source:
        rows = csv.DictReader(source)
        required = {'issue_type_id', 'issue_type', 'owner_function', 'policy_severity_floor',
                    'is_actionable_category', 'description'}
        if not required.issubset(rows.fieldnames or ()):
            raise ValueError('Issue taxonomy does not match the organizer CSV schema')
        taxonomy = {}
        for row in rows:
            issue_id = row['issue_type_id']
            name = row['issue_type']
            floor = row['policy_severity_floor'].strip().lower()
            actionable = row['is_actionable_category'].strip()
            owner = row['owner_function'].strip()
            if not issue_id or issue_id in taxonomy or not name.strip() or floor not in SEVERITIES or actionable not in ('0', '1'):
                raise ValueError('Invalid or duplicate taxonomy category')
            if actionable == '1' and owner not in ('Store Ops', 'HR', 'Supply Chain', 'Merchandising', 'Digital'):
                raise ValueError('Invalid operational owner in issue taxonomy')
            taxonomy[issue_id] = {'name': name, 'policy_floor': floor,
                                  'department': owner if actionable == '1' else None,
                                  'description': row['description']}
        if not taxonomy:
            raise ValueError('Issue taxonomy is empty')
        return taxonomy
