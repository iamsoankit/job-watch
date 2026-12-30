"""BlackRock careers site fallback when the Workday feed is unavailable."""
import json
import re
import time
from urllib.request import Request, urlopen

from job_sources import SourceError, _date, _deadline

ROOT = "https://careers.blackrock.com"


def read(path):
    with urlopen(Request(ROOT + path, headers={"Accept": "text/html"}), timeout=18) as response:
        return response.read(3000000).decode('utf-8', errors='replace')


def fetch():
    seen = set()
    for page in ('', '&p=2'):
        body = read('/search-jobs/Gurgaon' + page)
        if 'search-results-list' not in body:
            raise SourceError('BlackRock search page unavailable')
        paths = re.findall(r'href="(/job/(?:gurgaon|gurugram|new-delhi|noida)/[a-z0-9/-]+)"', body)
        for path in paths:
            if path in seen:
                continue
            seen.add(path)
            time.sleep(1)
            scripts = re.findall(r'<script[^>]+type="application/ld\+json"[^>]*>(.*?)</script>', read(path), re.S)
            job = next((d for d in map(json.loads, scripts) if isinstance(d, dict) and d.get('@type') == 'JobPosting'), None)
            if not job:
                raise SourceError('Missing BlackRock posting details')
            yield dict(title=job['title'], description=job['description'], url=ROOT + path,
                       country='India', location=path.split('/')[2].replace('-', ' ').title() + ', India',
                       posted_at=_date(job.get('datePosted')), deadline=_deadline(job.get('validThrough')),
                       source_id=(job.get('identifier') or {}).get('value'))
        if 'Gurgaon&amp;p=2' not in body:
            break
    if not seen:
        raise SourceError('No NCR detail links found on BlackRock search pages')
