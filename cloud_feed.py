"""Synchronize a single, owner-managed job notice feed at Pages build time."""
from datetime import date
from html.parser import HTMLParser
import json
from pathlib import Path
import re
from urllib.request import urlopen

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


def parse(html, now):
    page = Paragraphs()
    page.feed(html)
    lines = [line.strip() for line in page.rows if line.strip()]
    start, = [i for i, line in enumerate(lines) if line.startswith("JOBWATCH ")]
    end, = [i for i, line in enumerate(lines) if line.startswith("END ")]
    day = date.fromisoformat(lines[start][9:])
    if day > now.astimezone(job_watch.IST).date() or end <= start:
        raise ValueError("Bad report date or sequence")
    rows = [json.loads(line) for line in lines[start + 1:end]]
    if len(rows) > 300 or lines[end] != f"END {len(rows)}":
        raise ValueError("Incomplete vacancy report")
    for row in rows:
        discoveries.validate(row)
        if date.fromisoformat(row['checked']) > day:
            raise ValueError("Future verification date")
        if 'approx' in row and type(row['approx']) is not bool:
            raise ValueError("Bad date flag")
        if any(not isinstance(v, str) or '\n' in v for k, v in row.items() if k != 'approx'):
            raise ValueError("Invalid field")
    return {'day': day.isoformat(), 'rows': rows}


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
        status = "synced"
    except Exception as exc:
        print(f"::warning::Vacancy feed unavailable ({type(exc).__name__}). Using last validated snapshot.")
        feed = saved or {'rows': json.loads(discoveries.PATH.read_text()), 'day': None}
        status = "cached"
    active = discoveries.current(feed['rows'], now)
    discoveries.merge(snapshot, active, now)
    snapshot['automation']['agent'] = dict(status=status, report_date=feed['day'], active=len(active))
