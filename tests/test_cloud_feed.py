from datetime import datetime, timezone
import html
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import cloud_feed
import job_watch

NOW = datetime(2026, 12, 30, 6, tzinfo=timezone.utc)
ROW = dict(title="Analyst", source="Data & Tech", location="Noida", kind="Corporate",
           url="https://example.org/job", checked="2026-12-30",
           summary="Graduate position", deadline="2026-12-31")


def page(row):
    data = html.escape(json.dumps(row))
    return '<p>JOBWATCH 2026-12-30</p><p><span>' + data + '</span></p><p>END 1</p>'


class SyncTests(unittest.TestCase):
    def test_document_integrity(self):
        self.assertEqual(cloud_feed.parse(page(ROW), NOW)['rows'], [ROW])
        for data in [page(ROW).replace('END 1', 'END 2'), page(dict(ROW, email='private')),
                     page(dict(ROW, summary='person@example.org')), page(dict(ROW, url='file:///test')),
                     page(ROW).replace('JOBWATCH 2026', 'JOBWATCH 2027')]:
            with self.assertRaises(ValueError):
                cloud_feed.parse(data, NOW)

    def test_failover_and_expiration(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(job_watch, 'DB_PATH', Path(tmp)/'test.db'), \
                patch.object(cloud_feed, 'download', side_effect=[page(ROW), TimeoutError(), 'invalid']):
            for day, status, n in [(NOW,'synced',1),(NOW,'cached',1),(NOW.replace(year=2027),'cached',0)]:
                snapshot = {'automation': {}, 'jobs': []}
                cloud_feed.synchronize(snapshot, day)
                self.assertEqual(snapshot['automation']['agent']['status'], status)
                self.assertEqual(len(snapshot['jobs']), n)

    def test_official_notice_and_isolated_failures(self):
        research = dict(ROW, kind='Research', url='https://example.ac.in/notice.pdf')
        invalid = html.escape(json.dumps(dict(ROW, summary='Your academic profile')))
        data = page(research).replace('<p>END 1', '<p>' + invalid + '</p><p>END 2')
        parsed = cloud_feed.parse(data, NOW)
        self.assertEqual(parsed['rejected'], 1)
        self.assertEqual(parsed['rows'][0]['notice'], research['url'])

    def test_same_day_replacement_and_link_deduplication(self):
        first = page(ROW)
        second = page(dict(ROW, title='Updated title', url='https://example.org/new'))
        with tempfile.TemporaryDirectory() as tmp, patch.object(job_watch, 'DB_PATH', Path(tmp)/'test.db'), \
                patch.object(cloud_feed, 'download', side_effect=[first, second, TimeoutError()]):
            for expected in ('job', 'new', 'new'):
                snapshot = {'automation': {}, 'jobs': []}
                cloud_feed.synchronize(snapshot, NOW)
                self.assertEqual([j['url'] for j in snapshot['jobs']], ['https://example.org/' + expected])
        from discoveries import key
        self.assertEqual(key(ROW['url']), key(ROW['url'] + '/'))
