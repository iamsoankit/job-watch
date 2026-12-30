import unittest
from unittest.mock import patch
from urllib.error import HTTPError

import discoveries
import job_watch
import job_sources

NOW = job_watch.parsed_date('2026-12-30T05:00:00Z')
ROW = dict(source='Institute', title='Project Associate', location='India', kind='Research',
           url='https://example.org/job', notice='https://example.org/notice',
           checked='2026-12-30', summary='CS graduates. No GATE required.',
           deadline='2027-01-01', form='https://forms.gle/demo')


class Integration(unittest.TestCase):
    def test_verified_notice(self):
        snapshot = discoveries.merge({'jobs': []}, [ROW, ROW], NOW)
        self.assertEqual(len(snapshot['jobs']), 1)
        self.assertEqual(snapshot['jobs'][0]['form'], ROW['form'])
        self.assertFalse(discoveries.current([dict(ROW, deadline='2026-12-29')], NOW))

    def test_reject_private_and_unverified_fields(self):
        for update in [dict(notice=''), dict(form='https://unverified.example/form'),
                       dict(notes='private'), dict(url='javascript:alert(1)')]:
            with self.assertRaises(ValueError):
                discoveries.validate({**ROW, **update})

    def test_workday_duplicate(self):
        base = 'https://abc.wd5.myworkdayjobs.com'
        self.assertEqual(discoveries.key(base + '/en-US/Jobs/job/Gurgaon/Analyst_123'),
                         discoveries.key(base + '/jobs/job/Analyst_123'))

    def test_blackrock_alternative(self):
        with patch.dict(job_watch.FETCHERS, workday=lambda src: (_ for _ in ()).throw(HTTPError('x',429,'limit',{},None))), \
             patch('blackrock.fetch', return_value=[dict(title='Analyst',location='India')]):
            jobs, error = job_watch.collect(dict(type='workday', name='BlackRock', fallback='blackrock'))
            self.assertIsNone(error)
            self.assertEqual(jobs[0]['title'], 'Analyst')

    def test_retry_after(self):
        self.assertEqual(job_sources.retry_delay('30', 1), 30)
        with self.assertRaises(job_sources.SourceError):
            job_sources.retry_delay('500', 0)

    def test_negative_cache(self):
        cfg = job_watch.load_config()
        src = next(s for s in cfg['sources'] if s['name'] == 'S&P Global')
        job = dict(title='Data Analyst', location='Gurugram', url='https://example.org/job')
        rejected = {}
        with patch.dict(job_watch.FETCHERS, workday=lambda s: iter([job])), patch(
                'job_sources.enrich_workday', return_value=dict(job, description='7 years of experience')) as fetch:
            for _ in range(2):
                self.assertIsNone(job_watch.collect(src, cfg, rejected)[1])
            self.assertEqual(fetch.call_count, 1)
            job_watch.collect(src, dict(cfg, candidate_years=2), rejected)
            self.assertEqual(fetch.call_count, 2)

    def test_shared_region_is_spaced(self):
        with patch.object(job_sources, '_region_ready', {}), patch.object(job_sources, '_next_request', 0), \
                patch.object(job_sources.time, 'monotonic', return_value=100), patch.object(job_sources.time, 'sleep') as wait:
            job_sources.pace('a.wd5.myworkdayjobs.com')
            job_sources.pace('b.wd5.myworkdayjobs.com')
            wait.assert_called_once_with(9)
