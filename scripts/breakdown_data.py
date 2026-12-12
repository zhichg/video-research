"""Read a single video's local evidence; no network, model calls or source writes."""
import hashlib
import json
import re
from pathlib import Path

from bilibili_report_data import date_order, transcript
from douyin_report import metric as douyin_metric
from report_statistics import benchmark, is_number, publication_age_days, relative_change

COUNTS = ('view', 'like', 'favorite', 'reply', 'coin', 'share')
RATES = {k + '_rate': k for k in ('like', 'favorite', 'reply', 'coin', 'share')}


def load(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def valid_id(value):
    return isinstance(value, str) and bool(re.fullmatch(r'BV[A-Za-z0-9]{10}|\d{16,24}', value))


def number(value):
    return value if is_number(value) and value >= 0 else None


def summary_row(raw):
    vid = raw.get('bvid') or raw.get('video_id') or raw.get('id')
    if not valid_id(vid):
        raise ValueError('资料中存在无效作品ID')
    platform = raw.get('platform') or ('bilibili' if vid.startswith('BV') else 'douyin')
    if platform not in ('bilibili', 'douyin'):
        raise ValueError('仅支持B站与抖音')
    author = raw.get('author') or ''
    aid = raw.get('uid') or raw.get('author_id') or ''
    if isinstance(author, dict):
        aid = author.get('mid') or author.get('id') or aid
        author = author.get('name') or ''
    if not isinstance(author, str):
        author = ''
    if author == '未知作者':
        author = ''
    stats = raw.get('statistics') or raw
    metrics = {k: number(stats.get(k)) for k in COUNTS}
    if platform == 'douyin':
        # The current public-interaction report does not use play-based rates.
        details = {k: douyin_metric(raw, k) for k in ('like', 'favorite', 'reply', 'share')}
        metrics = {k: v['value'] for k, v in details.items()}
    else:
        for rate, numerator in RATES.items():
            metrics[rate] = metrics[numerator] / metrics['view'] if metrics[numerator] is not None and metrics['view'] else None
    return {'video_id': vid, 'platform': platform, 'title': str(raw.get('title') or vid),
            'description': str(raw.get('description') or ''), 'author': author,
            'account_id': str(aid), 'published_at': raw.get('published_at'),
            'collected_at': raw.get('collected_at'), 'duration_s': number(raw.get('duration_s')),
            'snapshot_time_basis': raw.get('snapshot_time_basis') or '资料中记录的统计采集时间',
            'metrics': metrics, 'metric_details': details if platform == 'douyin' else {}, '_raw': raw}


def report_rows(path):
    data = load(path)
    if not isinstance(data, dict) or not isinstance(data.get('records'), list):
        raise ValueError('报告必须有records列表')
    return [summary_row(r) for r in data['records'] if isinstance(r, dict)]


def library_rows(root):
    root = Path(root).resolve()
    manifest = load(root / 'manifest.json') if (root / 'manifest.json').is_file() else {}
    items = manifest.get('items', {})
    if isinstance(items, list):
        items = {i.get('key'): i for i in items if isinstance(i, dict)}
    if not isinstance(items, dict):
        raise ValueError('manifest.items结构无效')
    groups = {}
    for path in sorted((root / 'videos').glob('*/metadata.json')):
        if not path.resolve().is_relative_to(root):
            continue
        if 'items' in manifest and path.parent.name not in items:
            continue
        meta = load(path)
        if meta.get('platform') not in ('bilibili', 'douyin'):
            continue
        row = summary_row(meta)
        # Files and transcripts for other videos are not opened.
        row['_folder'] = path.parent
        row['_item'] = items.get(path.parent.name, {})
        groups.setdefault(row['video_id'], []).append(row)
    result = []
    for rows in groups.values():
        latest = max(rows, key=lambda r: date_order(r['collected_at']))
        latest['_library_parts'] = rows
        result.append(latest)
    return result


def normalize_part(raw, fallback_key):
    segments = []
    for segment in raw.get('segments') or []:
        if not isinstance(segment, dict) or not (is_number(segment.get('start')) and is_number(segment.get('end'))
                and 0 <= segment['start'] < segment['end'] and isinstance(segment.get('text'), str)):
            raise ValueError('逐字稿含无效时间段')
        segments.append({k: segment[k] for k in ('start', 'end', 'text')})
    segments.sort(key=lambda s: (s['start'], s['end']))
    text = raw.get('text') or ''
    if not isinstance(text, str):
        raise ValueError('逐字稿text应为文本')
    available = any(s['text'].strip() for s in segments) or bool(text.strip())
    key = raw.get('key') or fallback_key
    if not isinstance(key, str) or not key:
        raise ValueError('缺少分P标识')
    page = raw.get('page', 1)
    if not isinstance(page, int) or isinstance(page, bool) or page < 1:
        raise ValueError('分P编号无效')
    return {'key': key, 'page': page, 'title': str(raw.get('title') or ''),
            'duration_s': number(raw.get('duration_s')), 'segments': segments, 'text': text if not segments else '',
            'source': raw.get('source') or '', 'timestamp_precision': raw.get('timestamp_precision') or '',
            'available': available, 'status': raw.get('status') or ('complete' if available else 'missing')}


def normalize_comments(rows):
    """Preserve only actual local comment text, IDs and counts, including replies."""
    result = {}
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict):
            continue
        if row.get('id') is not None and isinstance(row.get('text'), str) and row['text'].strip():
            cid = str(row['id'])
            result[cid] = {'id': cid, 'text': row['text'], 'parent_id': row.get('parent_id'),
                           'like_count': number(row.get('like_count')), 'reply_count': number(row.get('reply_count'))}
        for child in normalize_comments(row.get('replies')):
            result[child['id']] = child
    return list(result.values())


def target_id(rows, value, from_report):
    if re.fullmatch(r'#\d+', value):
        if not from_report:
            raise ValueError('报告编号须配合--report使用')
        matches = [r['video_id'] for r in rows if r['_raw'].get('index') == int(value[1:])]
        if len(matches) != 1:
            raise ValueError('报告编号没有唯一对应作品')
        return matches[0]
    found = re.findall(r'BV[A-Za-z0-9]{10}|(?<!\d)\d{16,24}(?!\d)', value)
    if len(set(found)) != 1:
        raise ValueError('请提供一个明确的作品ID或视频链接')
    return found[0]


def build_context(value, root=None, report=None, page=None):
    if bool(root) == bool(report):
        raise ValueError('--root和--report须且仅须提供一个')
    source = Path(report or root).resolve()
    rows = report_rows(source) if report else library_rows(source)
    vid = target_id(rows, value, bool(report))
    # Deduplicate snapshots before computing account benchmarks.
    unique = {}
    for row in rows:
        old = unique.get(row['video_id'])
        if old is None or date_order(row['collected_at']) > date_order(old['collected_at']):
            unique[row['video_id']] = row
    if vid not in unique:
        raise ValueError('本地资料没有该作品')
    target = unique[vid]
    notes, raw_parts, comments = [], [], []
    comment_status = 'not_collected'
    if report:
        raw = target['_raw']
        raw_parts = (raw.get('evidence') or {}).get('parts') or raw.get('parts') or []
        if target['platform'] == 'bilibili':
            comments = normalize_comments((raw.get('evidence') or {}).get('comments'))
            comment_status = (raw.get('evidence') or {}).get('comments_status') or 'unknown'
    else:
        by_page = {}
        for row in target['_library_parts']:
            meta = row['_raw']
            p = meta.get('page') or 1
            if page is not None and p != page:
                continue
            if p not in by_page or date_order(row['collected_at']) > date_order(by_page[p]['collected_at']):
                by_page[p] = row
        for p, row in sorted(by_page.items()):
            raw_parts.append({'key': row['_folder'].name, 'page': p, 'title': row['_raw'].get('part_title') or '',
                              'duration_s': row['duration_s'], **transcript(row['_folder'], row['_item'], notes)})
            comment_path = row['_folder'] / 'comments.json'
            if target['platform'] == 'bilibili' and comment_path.is_file() and comment_path.resolve().is_relative_to(source):
                comments.extend(normalize_comments(load(comment_path)))
                comment_status = 'local_sample'
    parts = [normalize_part(p, vid + '_p' + str(p.get('page', 1))) for p in raw_parts if page is None or p.get('page', 1) == page]
    if not parts:
        if page is not None:
            raise ValueError('指定分P不在已收录资料中')
        parts = [normalize_part({'page': 1}, vid + '_p1')]
    if len({p['key'] for p in parts}) != len(parts) or len({p['page'] for p in parts}) != len(parts):
        raise ValueError('分P标识或编号重复')
    parts.sort(key=lambda p: p['page'])
    available = [p for p in parts if p['available']]
    coverage = 'metadata_only' if not available else 'full_text' if len(available) == len(parts) and all(p['status'] in ('complete', 'text_only') for p in parts) else 'partial_text'
    target = {k: v for k, v in target.items() if not k.startswith('_')}
    target['url'] = ('https://www.bilibili.com/video/' if target['platform'] == 'bilibili' else 'https://www.douyin.com/video/') + vid
    target['publication_age_days'] = publication_age_days(target['published_at'], target['collected_at'])
    account = lambda r: (r['platform'], r['account_id'] or r['author'])
    peers = [r for r in unique.values() if account(r) == account(target)] if account(target)[1] else []
    comparisons = {}
    for key, value in target['metrics'].items():
        stats = benchmark([r['metrics'].get(key) for r in peers])
        ordered = sorted((r for r in peers if is_number(r['metrics'].get(key))), key=lambda r: r['metrics'][key])
        middle = ordered[(len(ordered)-1)//2:len(ordered)//2+1] if ordered else []
        comparisons[key] = {**stats, 'vs_median': relative_change(value, stats['median']),
                            'median_approximate': any(r.get('metric_details', {}).get(key, {}).get('approximate') for r in middle),
                            'includes_approximate': any(r.get('metric_details', {}).get(key, {}).get('approximate') for r in peers)}
    return {'schema_version': 1, 'video': target, 'parts': parts, 'coverage': coverage,
            'source': {'kind': 'report' if report else 'library', 'path': str(source),
                       'sha256': digest(source) if report else None},
            'comparison': {'scope': '同账号当前资料快照；包含目标作品，未匹配题材、发布时间、时长或流量来源',
                           'video_count': len(peers), 'metrics': comparisons},
            'comments': normalize_comments(comments), 'comments_status': comment_status,
            'notes': notes, 'timezone': 'Asia/Shanghai',
            'missing_metrics': ['曝光量', '点击率CTR', '观看留存', '平均观看时长', '完播率']}


def timestamp(seconds):
    seconds = int(seconds)
    return f'{seconds // 3600:02}:{seconds // 60 % 60:02}:{seconds % 60:02}'


def transcript_text(context):
    lines = [context['video']['title'], context['video']['video_id'], '']
    for part in context['parts']:
        lines += [f"P{part['page']} · {part['key']} · {part['title']}", '']
        if part['segments']:
            lines += [f"[{timestamp(s['start'])}–{timestamp(s['end'])}] {s['text']}" for s in part['segments']]
        else:
            lines += [part['text'] or '暂无逐字稿']
        lines += ['']
    return '\n'.join(lines)
