"""Douyin portability, source precision, missing values and output ownership."""
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))
from douyin_report import generate


class DouyinReportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        self.base = Path(self.temp.name)
        self.root = self.base / 'library'
        self.root.mkdir()
        self.out = self.base / 'output'
        self.items = {}

    def tearDown(self):
        self.temp.cleanup()

    def save(self, path, obj):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(obj, ensure_ascii=False), encoding='utf-8')

    def item(self, number=1, stats=None, **overrides):
        video_id = str(7000000000000000000 + number)
        key = 'douyin_' + video_id
        folder = self.root / 'videos' / key
        meta = {'platform': 'douyin', 'id': video_id, 'title': '其他作者的测试视频',
                'description': '完整发布文案\n第二行内容 #测试话题', 'author': {'name': '另一位作者'},
                'url': 'https://www.douyin.com/video/' + video_id,
                'published_at': f'2026-12-{number:02}T00:00:00Z',
                'collected_at': '2026-12-10T00:00:00Z', 'duration_s': 120,
                'statistics': stats if stats is not None else {'like': 100, 'favorite': 20, 'reply': 4, 'share': 2},
                **overrides}
        self.save(folder / 'metadata.json', meta)
        self.items[key] = {'key': key, 'id': video_id, 'platform': 'douyin', 'status': 'metadata_only'}
        self.save(self.root / 'manifest.json', {'items': self.items, 'sources': [{'status': 'limited'}]})
        return folder

    def test_different_creator_count_order_and_read_only_sources(self):
        self.item(1)
        self.item(2, pinned=True)
        self.item(3)
        before = {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in self.root.rglob('*') if p.is_file()}
        with patch('socket.socket', side_effect=AssertionError('offline generator must not connect')):
            data, out = generate(self.root, self.out)
        self.assertEqual(data['title'], '另一位作者')
        self.assertEqual(len(data['records']), 3)
        self.assertEqual([r['id'] for r in data['records']], [str(7000000000000000000 + n) for n in (3, 2, 1)])
        self.assertEqual(data['summary']['sources'], [{'status': 'limited'}])
        self.assertEqual(before, {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in self.root.rglob('*') if p.is_file()})
        self.assertTrue((out / 'index.html').is_file())
        self.assertFalse((self.root / 'index.html').exists())

    def test_missing_zero_and_invalid_counts_remain_distinct(self):
        self.item(stats={'like': 0, 'favorite': None, 'reply': -1, 'share': True, 'view': 999})
        data, _ = generate(self.root, self.out)
        r = data['records'][0]
        self.assertEqual(r['like'], 0)
        self.assertEqual(r['like_percentile'], 50)
        self.assertIsNone(r['like_vs_median'])
        for k in ('favorite', 'reply', 'share', 'view'):
            self.assertIsNone(r[k])
        self.assertIsNone(r['favorite_percentile'])
        self.assertEqual(data['benchmarks']['favorite']['sample_count'], 0)

    def test_rounded_display_and_exact_counts_are_separate(self):
        self.item(1, stats={'like': None}, statistics_display={'like': '1.5万'})
        self.item(2, stats={'like': 18001}, statistics_display={'like': '1.8万'})
        self.item(3, stats={'like': 15000})
        data, _ = generate(self.root, self.out)
        rows = {r['id']: r for r in data['records']}
        rounded = rows[str(7000000000000000001)]
        exact = rows[str(7000000000000000002)]
        self.assertEqual(rounded['like'], 15000)
        self.assertIsNone(rounded['exact']['like'])
        self.assertTrue(rounded['approximate']['like'])
        self.assertEqual(rounded['display']['like'], '1.5万')
        self.assertEqual(exact['like'], 18001)
        self.assertFalse(exact['approximate']['like'])
        self.assertEqual(exact['raw_display']['like'], '1.8万')
        self.assertEqual(exact['display']['like'], '18001')
        self.assertEqual(rounded['like_percentile'], 25)
        self.assertEqual(data['benchmarks']['like']['median'], 15000)

    def test_actual_transcript_files_override_stale_queue_status(self):
        folder = self.item()
        key = folder.name
        self.items[key]['transcript_status'] = 'not_requested'
        self.save(self.root / 'manifest.json', {'items': self.items, 'transcripts_requested': False})
        data, _ = generate(self.root, self.out)
        self.assertEqual(data['records'][0]['transcript_status'], 'not_requested')
        self.save(folder / 'transcript.json', {'source': 'existing', 'segments': [{'start': 0, 'end': 2, 'text': '已有原文'}]})
        data, _ = generate(self.root, self.out)
        r = data['records'][0]
        self.assertEqual(r['transcript_status'], 'complete')
        self.assertEqual(r['transcript']['segments'][0]['text'], '已有原文')
        self.assertEqual(data['summary']['transcripts_ready'], 1)

    def test_comments_are_not_loaded_and_untrusted_text_is_escaped(self):
        folder = self.item(title='</script><img src=x onerror=alert(1)>', description='=SUM(1,2)')
        (folder / 'comments.json').write_text('not valid JSON and not needed', encoding='utf-8')
        data, out = generate(self.root, self.out)
        self.assertFalse(data['warnings'])
        self.assertNotIn('comments', data['records'][0])
        page = (out / 'index.html').read_text(encoding='utf-8')
        self.assertNotIn('</script><img', page)
        self.assertIn("'=SUM(1,2)", (out / '视频总表.csv').read_text(encoding='utf-8-sig'))

    def test_empty_manifest_skips_other_platform_and_output_guard(self):
        self.item()
        self.save(self.root / 'manifest.json', {'items': {}, 'sources': []})
        data, _ = generate(self.root, self.out)
        self.assertEqual(data['records'], [])
        self.save(self.root / 'manifest.json', {'items': {'other': {'platform': 'bilibili'}}})
        data, _ = generate(self.root, self.out)
        self.assertEqual(data['summary']['skipped_other_platforms'], 1)
        unrelated = self.base / 'unrelated'
        unrelated.mkdir()
        (unrelated / 'keep.txt').write_text('keep', encoding='utf-8')
        with self.assertRaises(ValueError):
            generate(self.root, unrelated)
        self.assertEqual((unrelated / 'keep.txt').read_text(), 'keep')

    def test_duplicate_id_uses_one_whole_latest_snapshot(self):
        first = self.item(1)
        meta = json.loads((first / 'metadata.json').read_text(encoding='utf-8'))
        other = self.root / 'videos/douyin_duplicate'
        self.save(other / 'metadata.json', {**meta, 'statistics': {'like': 200, 'reply': None}, 'collected_at': '2026-12-11T00:00:00Z'})
        self.items[other.name] = {'key': other.name, 'platform': 'douyin'}
        self.save(self.root / 'manifest.json', {'items': self.items})
        data, _ = generate(self.root, self.out)
        self.assertEqual(len(data['records']), 1)
        self.assertEqual(data['records'][0]['like'], 200)
        self.assertIsNone(data['records'][0]['favorite'])


if __name__ == '__main__':
    unittest.main()
