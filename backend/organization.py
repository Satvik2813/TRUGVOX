"""The customer organization that uses TRUGVOX: Saffron Retail Group (fictional, from the RT-05 brief).

Everything numeric is derived from the official store master and issue taxonomy; nothing is invented. Text fields
(name, description, roles) can be overridden in ~/.trugvox/organization.json. Role titles only, no personal names.
"""
import json
import os
from collections import Counter, defaultdict
from pathlib import Path

from fastapi import Depends

DEFAULT = {
    'name': 'Saffron Retail Group',
    'short_name': 'Saffron Retail',
    'description': 'Indian grocery and general-merchandise chain with large Saffron Hyper, mid-size Saffron Market '
                   'and small Saffron Express stores, plus an app and a website.',
    'website': 'saffronretail.example',
    'product': 'TRUGVOX Voice-of-Store',
    'synthetic_notice': 'Saffron Retail Group, its stores and people are fictional (ZENITH 2026 RT-05). City and state names are real places.',
    'formats': {'Saffron Hyper': 'Large', 'Saffron Market': 'Mid-size', 'Saffron Express': 'Small'},
    'department_heads': {'Store Ops': 'Head of Store Operations', 'Supply Chain': 'Head of Supply Chain',
                         'Merchandising': 'Head of Merchandising', 'Digital': 'Head of Digital',
                         'HR': 'Head of People (HR)'},
    'region_owner': 'Regional Manager',
    'channels': {'online_review': 'Online reviews', 'in_app': 'In-app feedback',
                 'staff_shift_note': 'Store staff shift notes', 'call_centre_ticket': 'Call-centre tickets'},
    'escalation': [
        {'severity': 'critical', 'rule': 'Owning function and the Regional Manager the same day; human review required'},
        {'severity': 'high', 'rule': 'Owning function within 24 hours (safety, food safety, hygiene, misconduct by policy)'},
        {'severity': 'medium', 'rule': 'Department queue; payment, order and refund failures always routed'},
        {'severity': 'low', 'rule': 'Weekly regional brief and routine monitoring'},
        {'severity': 'emerging', 'rule': 'Regional Manager with the cited evidence (at most 3 flags a week)'},
    ],
}


def load_profile():
    profile = json.loads(json.dumps(DEFAULT))
    path = Path(os.environ.get('TRUGVOX_ORGANIZATION') or Path(os.environ.get('TRUGVOX_DATA') or Path.home() / '.trugvox') / 'organization.json')
    if path.is_file():
        try:
            override = json.loads(path.read_text(encoding='utf-8'))
            profile.update({k: v for k, v in override.items() if k in DEFAULT})
        except (OSError, ValueError):
            pass
    return profile


def describe_organization(stores, taxonomy):
    profile = load_profile()
    regions = defaultdict(lambda: {'stores': 0, 'formats': Counter(), 'cities': set(), 'states': set(), 'weekly_footfall': 0})
    for code, info in stores.items():
        r = regions[info['region']]
        r['stores'] += 1
        r['formats'][info.get('format', 'Unknown')] += 1
        r['cities'].add(info.get('city'))
        r['states'].add(info.get('state'))
        r['weekly_footfall'] += int(info.get('avg_weekly_footfall') or 0)
    departments = defaultdict(list)
    for issue_id, entry in sorted(taxonomy.items()):
        if entry.get('department'):
            departments[entry['department']].append({'id': issue_id, 'name': entry['name'], 'policy_floor': entry['policy_floor']})
    formats = Counter(info.get('format', 'Unknown') for info in stores.values())
    return {
        **{k: profile[k] for k in ('name', 'short_name', 'description', 'website', 'product', 'synthetic_notice', 'channels', 'escalation')},
        'totals': {'stores': len(stores), 'regions': len(regions), 'cities': len({i.get('city') for i in stores.values()}),
                   'states': len({i.get('state') for i in stores.values()}),
                   'weekly_footfall': sum(int(i.get('avg_weekly_footfall') or 0) for i in stores.values()),
                   'issue_types': sum(1 for e in taxonomy.values() if e.get('department')),
                   'non_issue_types': sum(1 for e in taxonomy.values() if not e.get('department'))},
        'formats': [{'format': f, 'size': profile['formats'].get(f, ''), 'stores': n} for f, n in formats.most_common()],
        'regions': [{'region': name, 'owner': profile['region_owner'] + ' — ' + name, 'stores': r['stores'],
                     'formats': dict(r['formats']), 'cities': sorted(c for c in r['cities'] if c),
                     'states': sorted(s for s in r['states'] if s), 'weekly_footfall': r['weekly_footfall']}
                    for name, r in sorted(regions.items())],
        'departments': [{'department': d, 'head': profile['department_heads'].get(d, 'Head of ' + d), 'issue_types': items}
                        for d, items in sorted(departments.items())],
    }


def register_organization(app, auth, stores, taxonomy_loader):
    @app.get('/api/v1/brand')
    def brand():
        profile = load_profile()
        return {'name': profile['name'], 'short_name': profile['short_name'], 'product': profile['product'],
                'website': profile['website']}

    @app.get('/api/v1/organization', dependencies=[Depends(auth)])
    def organization():
        try:
            taxonomy = taxonomy_loader()
        except (OSError, ValueError):
            taxonomy = {}
        return describe_organization(stores, taxonomy)
