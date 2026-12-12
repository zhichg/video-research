"""Behavioral checks for report portability, missing data and Bilibili defaults."""
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))
from bilibili_report import generate
from report_statistics import benchmark, percentile_rank, relative_change


class ReportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='report-test-', dir=Path(__file__).parent)
        self.base = Path(self.temp.name)
        self.root = self.base / 'library'
        self.root.mkdir()
        self.output = self.base / 'output'
        self.items = {}

    def tearDown(self):
        self.temp.cleanup()

    def save(self, path, obj):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(obj, ensure_ascii=False), encoding='utf-8')

    def item(self, bvid='BV1xx411c7mD', page=1, stats=None, state='metadata_only', **overrides):
        key = f'bilibili_{bvid}_p{page}'
        folder = self.root / 'videos' / key
        meta = {'platform': 'bilibili', 'id': bvid, 'page': page, 'title': '测试作品',
                'author': {'name': '另一个账号', 'mid': 987}, 'duration_s': 120,
                'published_at': '2026-12-01T00:00:00Z', 'collected_at': '2026-12-03T00:00:00Z',
                'description': '介绍测试流程与实际结果。',
                'statistics': {'view': 100, 'like': 10, 'favorite': 5, 'reply': 2, 'coin': 1, 'share': 1} if stats is None else stats,
                **overrides}
        self.save(folder / 'metadata.json', meta)
        self.items[key] = {'key': key, 'id': bvid, 'platform': 'bilibili', 'status': state}
        self.save(self.root / 'manifest.json', {'items': self.items, 'sources': []})
        return folder

    def test_missing_transcript_generates_usable_report(self):
        folder = self.item(state='complete')  # Stale queue status must not pretend a file exists.
        before = hashlib.sha256((folder / 'metadata.json').read_bytes()).hexdigest()
        report, out = generate(self.root, self.output)
        r = report['records'][0]
        self.assertEqual(r['transcript_status'], 'pending')
        self.assertEqual(r['like_rate'], .1)
        self.assertEqual(r['like_rate_percentile'], 50)
        self.assertEqual(r['summary_status'], 'description_only')
        self.assertIn('作者简介', r['summary_basis'])
        self.assertNotIn('逐字稿', r['files'])
        self.assertTrue((out / 'index.html').is_file())
        self.assertEqual(before, hashlib.sha256((folder / 'metadata.json').read_bytes()).hexdigest())

    def test_multi_p_counts_once_uses_whole_latest_snapshot(self):
        a = self.item(page=1)
        self.save(a / 'transcript.json', {'source': 'test', 'segments': [{'start': 0, 'end': 1, 'text': '第一P原话'}]})
        self.save(a / 'comments.json', [{'id': '1', 'parent_id': None, 'text': '评论', 'like_count': 3}])
        b = self.item(page=2, stats={'view': 200, 'like': None, 'favorite': 20}, collected_at='2026-12-04T00:00:00Z')
        self.save(b / 'comments.json', [{'id': '1', 'parent_id': None, 'text': '评论', 'like_count': 3}])
        report, _ = generate(self.root, self.output)
        self.assertEqual(len(report['records']), 1)
        r = report['records'][0]
        self.assertEqual(r['view'], 200)
        self.assertIsNone(r['like'])
        self.assertIsNone(r['like_rate'])
        self.assertEqual(r['favorite_rate'], .1)
        self.assertEqual(r['part_count'], 2)
        self.assertEqual(r['transcript_status'], 'partial')
        self.assertEqual(r['comment_roots_sampled'], 1)
        self.assertEqual(r['evidence']['parts'][0]['segments'][0]['text'], '第一P原话')

    def test_refresh_after_transcript_and_summary_no_recollection(self):
        folder = self.item()
        generate(self.root, self.output)
        self.save(folder / 'transcript.json', {'source': 'local', 'segments': [{'start': 1, 'end': 2, 'text': '逐字原文'}]})
        self.save(self.root / 'report-summaries.json', {'BV1xx411c7mD': {'text': '完整概述', 'basis': '根据P1逐字稿整理'}})
        report, _ = generate(self.root, self.output)
        self.assertEqual(report['records'][0]['transcript_status'], 'complete')
        self.assertEqual(report['records'][0]['summary'], '完整概述')
        self.assertEqual(report['summary']['ready_transcript_parts'], 1)

    def test_nullable_counts_invalid_json_and_zero(self):
        folder = self.item(stats={'view': 0, 'like': 0, 'favorite': -1, 'reply': True})
        (folder / 'transcript.json').write_text('{invalid', encoding='utf-8')
        report, _ = generate(self.root, self.output)
        r = report['records'][0]
        self.assertIsNone(r['like_rate'])
        self.assertIsNone(r['favorite'])
        self.assertIsNone(r['reply'])
        self.assertEqual(r['transcript_status'], 'invalid')
        self.assertTrue(report['warnings'])
        self.assertEqual(r['view'], 0)

    def test_empty_and_other_platform_do_not_reuse_stale_files(self):
        self.item()
        self.save(self.root / 'manifest.json', {'items': {}, 'sources': []})
        report, _ = generate(self.root, self.output)
        self.assertEqual(report['records'], [])
        self.save(self.root / 'manifest.json', {'items': {'dy': {'platform': 'douyin', 'key': 'dy'}}})
        report, _ = generate(self.root, self.output)
        self.assertEqual(report['records'], [])
        self.assertEqual(report['summary']['skipped_other_platforms'], 1)

    def test_unknown_date_text_only_and_untrusted_text(self):
        folder = self.item(published_at=None, title='</script><img src=x onerror=alert(1)>', description='=SUM(1,2)')
        (folder / 'transcript.txt').write_text('纯文本原稿', encoding='utf-8')
        report, out = generate(self.root, self.output)
        self.assertEqual(report['records'][0]['transcript_status'], 'text_only')
        html = (out / 'index.html').read_text(encoding='utf-8')
        self.assertNotIn('</script><img', html)
        self.assertIn("'=SUM(1,2)", (out / '视频总表.csv').read_text(encoding='utf-8-sig'))

    def test_refresh_cleans_only_previously_owned_files(self):
        self.item()
        generate(self.root, self.output)
        extra = self.output / 'user-note.txt'
        extra.write_text('keep', encoding='utf-8')
        self.save(self.root / 'manifest.json', {'items': {}})
        generate(self.root, self.output)
        self.assertTrue(extra.is_file())
        self.assertFalse((self.output / 'details/BV1xx411c7mD.json').exists())
        unowned = self.base / 'unowned'
        unowned.mkdir()
        (unowned / 'note').write_text('keep')
        with self.assertRaises(ValueError):
            generate(self.root, unowned)

    def test_statistics_ties_and_zero_reference(self):
        self.assertEqual(benchmark([None, 1, 5, 100])['median'], 5)
        self.assertEqual([percentile_rank(x, [0, 1, 1, 3]) for x in [0, 1, 1, 3]], [0, 50, 50, 100])
        self.assertEqual(percentile_rank(0, [0, 0]), 50)
        self.assertIsNone(percentile_rank(None, [0, 1]))
        self.assertIsNone(relative_change(1, 0))

    def test_default_bili_collect_never_requests_danmaku(self):
        import bili_interactions
        class Net:
            delay = 0
            mode = 'direct'
        folder = self.base / 'comments'
        folder.mkdir()
        with patch.object(bili_interactions, 'sample_danmaku', side_effect=AssertionError('unexpected request')):
            result = bili_interactions.collect(Net(), {}, folder, pages=0)
        self.assertEqual(result['danmaku']['status'], 'disabled')
        self.assertFalse((folder / 'danmaku.json').exists())

    def test_template_tokens_in_input_remain_literal(self):
        self.item(title='__REPORT_DATA__', description='__ASSET_VERSION__')
        report, out = generate(self.root, self.output, title='__REPORT_DATA__')
        html = (out / 'index.html').read_text(encoding='utf-8')
        self.assertIn('<h1>__REPORT_DATA__</h1>', html)
        self.assertEqual(report['records'][0]['description'], '__ASSET_VERSION__')

    def test_douyin_comment_defaults_preserved(self):
        import research
        folder = self.base / 'douyin'
        folder.mkdir()
        with patch.object(research, 'dy_json', return_value={'comments': []}):
            status = research.interactions({'platform': 'douyin', 'id': '123'}, {}, object(), folder, None, 1)
        self.assertEqual(status['comments']['page_limit'], 3)
        self.assertEqual(status['danmaku']['status'], 'unsupported')


if __name__ == '__main__':
    unittest.main()
