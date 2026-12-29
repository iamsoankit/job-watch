import unittest

from job_watch import experience, in_window, parsed_date, qualified
from job_sources import _deadline
from publish_dashboard import build_snapshot, daily_report

NOW = '2026-12-29T19:00:00Z'  # 00:30 on 30 December in India
POLICY = dict(candidate_years=1, deadline_window_days=7, max_age_days=7,
              include_unknown_date=False)


class DailyTests(unittest.TestCase):
    def test_years(self):
        for years, expected in [('1-2', True), ('1-3', True), ('1+', True),
                                ('2+', False), ('3-5', False), ('0-2', True)]:
            with self.subTest(years=years):
                self.assertEqual(qualified(experience(years + ' years of experience'), POLICY), expected)

    def test_ist(self):
        for posted, end, expected in [
            ('2026-12-23', None, False), ('2026-12-24', None, True),
            ('2026-10-01', '2027-01-06', True), ('2026-10-01', '2027-01-07', False),
            (None, '2026-12-30', True), ('2026-12-29', '2026-12-29', False),
            ('2026-12-29', '2026-12-30T00:25:00+05:30', False),
            ('2026-12-31', '2027-01-02', False)]:
            with self.subTest(posted=posted, end=end):
                self.assertEqual(in_window(dict(posted_at=posted, deadline=_deadline(end)),
                                           POLICY, parsed_date(NOW)), expected)

    def test_export(self):
        job = dict(source='Example', title='Product Analyst', location='Gurgaon',
                   active=True, last_seen=NOW, url='https://example.org/jobs/1',
                   description='1-2 years of experience', notes='confidential',
                   posted_at='2026-11-01', deadline='2026-12-31')
        snapshot = build_snapshot(dict(settings=POLICY, last_scan=NOW,
                                       jobs=[job, dict(job, last_seen='2026-12-01')]), NOW)
        report = daily_report(snapshot)
        self.assertEqual(report['count'], 1)
        self.assertEqual(report['date_ist'], '2026-12-30')
        self.assertEqual(report['jobs'][0]['days_left'], 1)
        self.assertNotIn('confidential', str(report))
