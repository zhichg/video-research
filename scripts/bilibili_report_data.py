"""Normalize local Bilibili libraries for offline reports. No network or ASR calls."""
import json
import os
import re
from collections import Counter
from datetime import datetime
from pathlib import Path

from report_statistics import benchmark, is_number, percentile_rank, publication_age_days, relative_change

METRICS = {'like_rate': 'like', 'favorite_rate': 'favorite', 'reply_rate': 'reply',
           'coin_rate': 'coin', 'share_rate': 'share'}
STATE_LABELS = {'complete': '已完成', 'text_only': '仅纯文本', 'partial': '部分完成',
                'processing': '处理中', 'pending': '待获取', 'failed': '失败', 'invalid': '文件无效'}


def load_json(path, default, warnings):
    if not path.is_file():
        return default
    try:
        value = json.loads(path.read_text(encoding='utf-8-sig'))
        if not isinstance(value, type(default)):
            warnings.append(f'{path.name}: 结构无效，未载入')
            return default
        return value
    except (ValueError, OSError) as exc:
        warnings.append(f'{path.name}: {type(exc).__name__}，未载入')
        return default


def within(root, path):
    return path.resolve().is_relative_to(root.resolve())


def transcript(folder, item, warnings):
    path = folder / 'transcript.json'
    raw = load_json(path, {}, warnings)
    segments, invalid = [], False
    if not isinstance(raw, dict):
        raw, invalid = {}, True
    rows = raw.get('segments', [])
    if not isinstance(rows, list):
        rows, invalid = [], True
    for s in rows:
        if not isinstance(s, dict) or not (is_number(s.get('start')) and is_number(s.get('end'))
                and 0 <= s['start'] < s['end'] and isinstance(s.get('text'), str)):
            invalid = True
            break
        segments.append({'start': s['start'], 'end': s['end'], 'text': s['text']})
    if invalid:
        segments = []
    text = raw.get('text') if isinstance(raw.get('text'), str) else ''
    txt = folder / 'transcript.txt'
    if not text and txt.is_file():
        text = txt.read_text(encoding='utf-8-sig', errors='replace')
    if segments and any(s['text'].strip() for s in segments):
        state = 'complete'
    elif text.strip():
        state = 'text_only'
    elif path.is_file():
        state = 'invalid'
    elif item.get('status') == 'transcribing':
        state = 'processing'
    elif item.get('status') in ('failed', 'local_asr_failed'):
        state = 'failed'
    else:
        state = 'pending'
    return {'status': state, 'status_label': STATE_LABELS[state], 'segments': segments,
            'text': text if not segments else '', 'source': raw.get('source'),
            'timestamp_precision': raw.get('timestamp_precision'),
            'chars': sum(len(s['text']) for s in segments) if segments else len(text.strip())}


def date_order(value):
    try:
        parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
        return parsed.timestamp() if parsed.tzinfo else float('-inf')
    except (ValueError, TypeError, AttributeError, OSError):
        return float('-inf')


def build_data(root, output, summaries=None, title=None, timezone='Asia/Shanghai'):
    root, output = Path(root).resolve(), Path(output).resolve()
    warnings = []
    manifest = load_json(root / 'manifest.json', {}, warnings)
    legacy = load_json(root / '研究数据.json', {}, warnings)
    legacy_rows = {r.get('key'): r for r in legacy.get('records', []) if isinstance(r, dict)}
    explicit_items = isinstance(manifest.get('items'), (dict, list))
    items = manifest.get('items', {})
    if isinstance(items, dict):
        items = list(items.values())
    if not items and not explicit_items:
        items = [{'key': p.parent.name, 'platform': 'bilibili'} for p in sorted((root / 'videos').glob('*/metadata.json'))]
    summaries = summaries or {}
    groups, skipped = {}, 0
    for item in items:
        if not isinstance(item, dict) or item.get('platform') not in (None, 'bilibili'):
            skipped += 1
            continue
        key = item.get('key', '')
        if not isinstance(key, str) or not key or Path(key).name != key:
            warnings.append('跳过资料库外或无效的作品路径')
            continue
        folder = root / 'videos' / key
        if not within(root, folder):
            warnings.append('跳过资料库外或无效的作品路径')
            continue
        meta = load_json(folder / 'metadata.json', {}, warnings)
        old = legacy_rows.get(key, {})
        if meta.get('platform', item.get('platform')) not in (None, 'bilibili'):
            skipped += 1
            continue
        bvid = meta.get('id') or old.get('bvid') or item.get('id')
        if not bvid:
            found = re.search(r'BV[A-Za-z0-9]{10}', key + ' ' + item.get('url', ''))
            bvid = found.group() if found else None
        if not isinstance(bvid, str) or not re.fullmatch(r'BV[A-Za-z0-9]{10}', bvid):
            warnings.append(f'{key}: 无有效BV号，跳过')
            continue
        raw_meta = load_json(folder / 'platform.raw.json', {}, warnings).get('metadata', {})
        if not isinstance(raw_meta, dict):
            raw_meta = {}
        author = meta.get('author') or raw_meta.get('uploader') or {}
        if not isinstance(author, dict):
            author = {'name': str(author)}
        stats = meta.get('statistics', {})
        if not isinstance(stats, dict):
            stats = {}
        values = {k: stats.get(k, old.get(k)) for k in ('view', 'like', 'favorite', 'reply', 'coin', 'share', 'danmaku')}
        values = {k: v if is_number(v) and v >= 0 else None for k, v in values.items()}
        page = meta.get('page') or old.get('page') or 1
        page = page if isinstance(page, int) and not isinstance(page, bool) and page > 0 else 1
        page_meta = next((p for p in raw_meta.get('pages', []) if isinstance(p, dict) and p.get('page') == page), {}) if isinstance(raw_meta.get('pages', []), list) else {}
        part = {'key': key, 'page': page,
                'title': meta.get('part_title') or page_meta.get('title') or '', 'duration_s': meta.get('duration_s'),
                **transcript(folder, item, warnings), 'files': {}}
        for label, filename in [('逐字稿', 'transcript.txt'), ('带时间戳逐字稿', 'transcript.md'),
                                ('字幕 SRT', 'transcript.srt'), ('元数据', 'metadata.json')]:
            target = folder / filename
            if target.is_file() and within(root, target):
                from urllib.parse import quote
                try:
                    part['files'][label] = quote(Path(os.path.relpath(target, output)).as_posix(), safe='/:')
                except ValueError:
                    part['files'][label] = target.resolve().as_uri()
        interaction = load_json(folder / 'interactions.status.json', {}, warnings)
        comments = load_json(folder / 'comments.json', [], warnings)
        row = {'key': key, 'bvid': bvid, 'title': meta.get('title') or old.get('title') or bvid,
               'author': author.get('name') or old.get('author') or '未知作者',
               'uid': str(author.get('mid') or old.get('uid') or ''),
               'published_at': meta.get('published_at') or old.get('published_at'),
               'collected_at': meta.get('collected_at') or old.get('collected_at'),
               'duration_s': raw_meta.get('duration_seconds') or meta.get('duration_s'),
               'description': meta.get('description') or raw_meta.get('description') or old.get('description') or '',
               'tags': raw_meta.get('tags') or old.get('tags') or [], 'source_index': old.get('index'),
               'url': 'https://www.bilibili.com/video/' + bvid, **values}
        for text_key in ('title', 'author', 'description'):
            if not isinstance(row[text_key], str):
                row[text_key] = '' if text_key == 'description' else bvid
        if not is_number(row['duration_s']) or row['duration_s'] < 0:
            row['duration_s'] = None
        group = groups.setdefault(bvid, {'snapshots': [], 'parts': [], 'comments': {}, 'comment_statuses': []})
        group['snapshots'].append(row)
        group['parts'].append(part)
        comment_meta = interaction.get('comments', {})
        group['comment_statuses'].append(comment_meta.get('status', 'not_collected') if isinstance(comment_meta, dict) else 'not_collected')
        for c in comments if isinstance(comments, list) else []:
            if isinstance(c, dict) and c.get('id') is not None and isinstance(c.get('text'), str):
                cleaned = {k: c.get(k) for k in ('id', 'parent_id', 'reply_to_id', 'text', 'like_count', 'reply_count')}
                for count in ('like_count', 'reply_count'):
                    if not is_number(cleaned[count]) or cleaned[count] < 0:
                        cleaned[count] = None
                group['comments'][str(c['id'])] = cleaned
    records = []
    for bvid, group in groups.items():
        # One internally consistent whole-work snapshot; never sum or mix multi-P statistics.
        snapshots = sorted(group['snapshots'], key=lambda r: date_order(r['collected_at']), reverse=True)
        r = dict(snapshots[0])
        r['parts'] = sorted(group['parts'], key=lambda p: p['page'])
        r['part_count'] = len(r['parts'])
        r['statistics_note'] = '作品级统计，多P只计一次；采用采集时间最新的一份作品统计快照，缺失字段仍为空。'
        r['publication_age_days'] = publication_age_days(r['published_at'], r['collected_at'])
        states = [p['status'] for p in r['parts']]
        ready = sum(s in ('complete', 'text_only') for s in states)
        r['transcript_status'] = ('complete' if ready == len(states) and all(s == 'complete' for s in states)
                                  else 'text_only' if ready == len(states) else 'partial' if ready
                                  else 'processing' if 'processing' in states else 'failed' if 'failed' in states
                                  else 'invalid' if 'invalid' in states else 'pending')
        r['transcript_status_label'] = STATE_LABELS[r['transcript_status']]
        r['transcript_chars'] = sum(p['chars'] for p in r['parts'])
        sample = list(group['comments'].values())
        roots = sorted([c for c in sample if not c.get('parent_id')], key=lambda c: -(c.get('like_count') or 0))
        for c in roots:
            c['replies'] = [reply for reply in sample if str(reply.get('parent_id')) == str(c['id'])]
        cs = group['comment_statuses']
        comment_state = 'partial' if 'partial' in cs else 'blocked' if 'blocked' in cs else 'sample' if 'sample' in cs else 'not_collected'
        r['comment_roots_sampled'], r['comment_replies_sampled'] = len(roots), sum(len(c['replies']) for c in roots)
        r['comments_status'] = comment_state
        r['evidence'] = {'parts': r['parts'], 'comments': roots, 'comments_status': comment_state,
                         'comment_root_count': r['comment_roots_sampled'], 'comment_reply_count': r['comment_replies_sampled']}
        external = summaries.get(bvid, {})
        if isinstance(external, str):
            external = {'text': external, 'basis': '外部概述，依据未声明'}
        if isinstance(external, dict) and isinstance(external.get('text'), str) and external['text'].strip():
            r['summary'], r['summary_basis'] = external['text'], external.get('basis') if isinstance(external.get('basis'), str) and external['basis'].strip() else '外部概述，依据未声明'
            r['summary_status'] = 'provided'
        elif r['description'].strip():
            r['summary'] = r['description'].strip()[:260] + ('…' if len(r['description'].strip()) > 260 else '')
            r['summary_basis'], r['summary_status'] = '作者简介摘录；未据逐字稿生成内容概述', 'description_only'
        else:
            r['summary'] = '逐字稿已就绪，内容概述待生成。' if ready else '暂无内容概述，逐字稿待获取。'
            r['summary_basis'], r['summary_status'] = '无可用概述', 'pending'
        for rate, count in METRICS.items():
            r[rate] = r[count] / r['view'] if is_number(r['view']) and r['view'] > 0 and is_number(r[count]) else None
        r['files'] = {f'P{p["page"]} {name}' if len(r['parts']) > 1 else name: rel
                      for p in r['parts'] for name, rel in p['files'].items()}
        r['files']['单视频研究数据'] = f'details/{bvid}.json'
        records.append(r)
    records.sort(key=lambda r: (date_order(r['published_at']), r['bvid']), reverse=True)
    for i, r in enumerate(records, 1):
        r['index'] = i
    benchmarks = {}
    for key in ['view', *METRICS]:
        values = [r[key] for r in records]
        benchmarks[key] = benchmark(values)
        for r in records:
            r[key + '_vs_mean'] = relative_change(r[key], benchmarks[key]['mean'])
            r[key + '_vs_median'] = relative_change(r[key], benchmarks[key]['median'])
            r[key + '_percentile'] = percentile_rank(r[key], values)
    authors = sorted(set(r['author'] for r in records))
    work_title = title or (authors[0] if len(authors) == 1 else 'B站视频对比研究')
    statuses = Counter(r['transcript_status'] for r in records)
    summary = {'collected_unique_videos': len(records), 'selected_parts': sum(r['part_count'] for r in records),
               'statuses': dict(statuses), 'comment_statuses': dict(Counter(r['comments_status'] for r in records)),
               'ready_transcript_parts': sum(p['status'] in ('complete', 'text_only') for r in records for p in r['parts']),
               'scope': '本次资料库中选定的B站作品；不据此推断账号全部公开作品。', 'skipped_other_platforms': skipped}
    return {'title': work_title, 'subtitle': 'B站 · ' + (' / '.join(authors) if authors else '尚无可用作品'),
            'summary': summary, 'records': records, 'benchmarks': benchmarks, 'warnings': warnings,
            'default_timezone': timezone, 'comparison_default': 'median', 'schema_version': 'bilibili-report-1.0'}
