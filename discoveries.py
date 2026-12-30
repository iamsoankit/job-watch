"""Public vacancy records only. Private email bodies and profiles never enter the feed."""
from datetime import datetime, timezone, timedelta
import hashlib
import json
from pathlib import Path
import re
from urllib.parse import urlsplit

import job_watch as watch

PATH = Path(__file__).with_name('discoveries.json')
FIELDS = {'source', 'title', 'url', 'location', 'kind', 'posted_at', 'deadline',
          'checked', 'summary', 'approx', 'form', 'notice'}
POLICY = dict(max_age_days=7, deadline_window_days=7, include_unknown_date=False)


def key(url):
    p = urlsplit(url)
    path = p.path.rstrip('/').lower()
    if (p.hostname or '').endswith('.myworkdayjobs.com'):
        path = re.sub(r'^/[a-z]{2}-[a-z]{2}/', '/', path)
        if '/job/' in path:
            return p.hostname, path.split('/job/')[-1].split('/')[-1]
    return p.hostname, path, p.query.split('&utm_')[0]


def validate(row):
    if not isinstance(row, dict) or set(row) - FIELDS:
        raise ValueError('Unexpected record fields')
    for field, value in row.items():
        if field == 'approx' and type(value) is bool:
            continue
        if not isinstance(value, str) or len(value) > 700 or '@' in value or '<' in value:
            raise ValueError('Invalid public field ' + field)
    if not all(row.get(k) for k in ('source', 'title', 'location', 'url', 'checked', 'summary')):
        raise ValueError('Incomplete discovery')
    if row.get('kind') not in ('Corporate', 'Research'):
        raise ValueError('Invalid opportunity type')
    for field in ('posted_at', 'deadline', 'checked'):
        if row.get(field) and not watch.parsed_date(row[field]):
            raise ValueError('Invalid date')
    for field in ('url', 'form', 'notice'):
        url = row.get(field)
        if url and (not watch.safe_url(url) or not url.startswith('https://') or
                    re.search(r'(?i)[?&](token|email|entry\.|auth|key|signature)', url)):
            raise ValueError('Expected a public HTTPS link')
    if row.get('form'):
        form = urlsplit(row['form'])
        if not (form.hostname == 'forms.gle' or
                (form.hostname == 'docs.google.com' and form.path.startswith('/forms/'))):
            raise ValueError('Unexpected Google Form address')
        if not row.get('notice') or row['notice'] == row['form']:
            raise ValueError('Google Forms need a supporting announcement')
    if row['kind'] == 'Research' and not (row.get('deadline') and row.get('notice')):
        raise ValueError('Research jobs need a dated official notice')


def current(rows, now):
    unique = {}
    for row in rows:
        validate(row)
        checked = watch.parsed_date(row['checked']).astimezone(watch.IST).date()
        if not 0 <= (now.astimezone(watch.IST).date() - checked).days < 7:
            continue
        if watch.in_window(row, POLICY, now):
            unique[key(row['url'])] = row
    return list(unique.values())


def merge(snapshot, rows, now):
    jobs = {key(j['url']): j for j in snapshot['jobs']}
    for row in current(rows, now):
        k = key(row['url'])
        item = jobs.get(k)
        if item is None:
            item = {field: row.get(field, '') for field in ('url', 'source', 'title', 'location', 'posted_at', 'deadline')}
            item.update(id=hashlib.sha256(row['url'].encode()).hexdigest()[:24],
                        description=row['summary'], active=True, status='new', first_seen=row['checked'],
                        experience={'label': 'Check requirements'}, reasons=[],
                        date_basis='approximate' if row.get('approx') else 'published')
            jobs[k] = item
        if not item.get('deadline'):
            item['deadline'] = row.get('deadline')
        item.update(agent=True, checked=row['checked'], kind=row['kind'], form=row.get('form'),
                    notice=row.get('notice'), summary=row['summary'])
        item['reasons'] = ['Agent • ' + row['kind']] + item.get('reasons', [])
        days = watch.closing_days(item, now)
        item['closing_soon'] = days is not None and 0 <= days <= 7
    snapshot['jobs'] = list(jobs.values())
    return snapshot


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument('--import-file', type=Path)
    args = parser.parse_args()
    rows = json.loads(PATH.read_text())
    if args.import_file:
        rows.extend(json.loads(args.import_file.read_text()))
    valid = current(rows, datetime.now(timezone.utc))
    if args.import_file:
        PATH.write_text(json.dumps(valid, indent=2, ensure_ascii=False) + '\n')
    print(len(valid), 'active agent listings')
