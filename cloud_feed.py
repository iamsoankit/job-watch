"""Synchronize a single, owner-managed job notice feed at Pages build time."""
from datetime import date
from html.parser import HTMLParser
import json
from pathlib import Path
import re
from urllib.request import urlopen
from urllib.parse import urlsplit

import discoveries
import job_watch

URL_FILE = Path(__file__).with_name("feed_url.txt")
LIMIT = 2_000_000
CACHE = "verified_public_feed_v1"


class Paragraphs(HTMLParser):
    def __init__(self):
        super().__init__()
        self.rows = []
        self.line = None

    def handle_starttag(self, tag, attrs):
        if tag == "p":
            self.line = []
        elif tag == "br" and self.line is not None:
            self.line.append("\n")

    def handle_data(self, data):
        if self.line is not None:
            self.line.append(data)

    def handle_endtag(self, tag):
        if tag == "p" and self.line is not None:
            self.rows.extend("".join(self.line).splitlines())
            self.line = None


def normalize(row, day):
    if not isinstance(row, dict):
        raise ValueError("Bad record")
    if any(not isinstance(v, str) or '\n' in v for k, v in row.items() if k != 'approx'):
        raise ValueError("Invalid field")
    if 'approx' in row and type(row['approx']) is not bool:
        raise ValueError("Bad date flag")
    if re.search(r'(?i)\b(?:your|you|so [0-9][.][0-9][0-9] is)\b', ' '.join(map(str, row.values()))):
        raise ValueError("Personalized information")
    host = urlsplit(row.get('url', '')).hostname or ''
    if row.get('kind') == 'Research' and not row.get('notice'):
        if host.endswith(('.ac.in', '.edu.in', '.gov.in')) or (
                host == 'drive.google.com' and '/file/d/' in row.get('url', '')):
            row['notice'] = row['url']
    discoveries.validate(row)
    if date.fromisoformat(row['checked']) > day:
        raise ValueError("Future verification date")
    if row['source'].lower() in ('employer', 'institute', 'company'):
        known = {'spgi': 'S&P Global', 'jll': 'JLL', 'careers.americanexpress.com': 'American Express',
                 'erp.iitkgp.ac.in': 'IIT Kharagpur', 'www.iiti.ac.in': 'IIT Indore'}
        tenant = host.split('.')[0] if host.endswith('.myworkdayjobs.com') else host
        name = re.match(r'^(?:IIT|IIIT|NIT|IISc|AIIMS) [A-Z][a-z]+', row['summary'])
        row['source'] = known.get(tenant, name[0] if name else tenant.title())
    return row


def parse(html, now):
    page = Paragraphs()
    page.feed(html)
    lines = [line.strip() for line in page.rows if line.strip()]
    start, = [i for i, line in enumerate(lines) if line.startswith("JOBWATCH ")]
    end, = [i for i, line in enumerate(lines) if line.startswith("END ")]
    day = date.fromisoformat(lines[start][9:])
    if day > now.astimezone(job_watch.IST).date() or end <= start:
        raise ValueError("Bad report date or sequence")
    records = lines[start + 1:end]
    if len(records) > 300 or lines[end] != f"END {len(records)}":
        raise ValueError("Incomplete vacancy report")
    rows = []
    for line in records:
        try:
            rows.append(normalize(json.loads(line), day))
        except (ValueError, KeyError, TypeError):
            # Never include raw data from a rejected record in Actions logs.
            print("::warning::One vacancy failed validation")
    if records and not rows:
        raise ValueError("No usable vacancy records")
    result = {'day': day.isoformat(), 'rows': rows}
    if len(rows) != len(records):
        result['rejected'] = len(records) - len(rows)
    return result


def download():
    url = URL_FILE.read_text().strip()
    if not re.fullmatch(r'https://docs\.google\.com/document/d/e/[\w-]+/pub', url):
        raise ValueError("Unexpected public feed address")
    with urlopen(url, timeout=20) as response:
        raw = response.read(LIMIT + 1)
    if len(raw) > LIMIT:
        raise ValueError("Feed too large")
    return raw.decode('utf-8')


def synchronize(snapshot, now):
    with job_watch.db() as conn:
        saved = job_watch.get_meta(conn, CACHE)
    try:
        feed = parse(download(), now)
        if saved and saved['day'] > feed['day']:
            raise ValueError("Older than previous report")
        with job_watch.db() as conn:
            job_watch.set_meta(conn, CACHE, feed)
        status = "partial" if feed.get("rejected") else "synced"
    except Exception as exc:
        print(f"::warning::Vacancy feed unavailable ({type(exc).__name__}). Using last validated snapshot.")
        feed = saved or {'rows': json.loads(discoveries.PATH.read_text()), 'day': None}
        status = "cached"
    active = discoveries.current(feed['rows'], now)
    discoveries.merge(snapshot, active, now)
    snapshot['automation']['agent'] = dict(status=status, report_date=feed['day'], active=len(active), rejected=feed.get('rejected', 0))
