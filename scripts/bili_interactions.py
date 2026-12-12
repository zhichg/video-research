"""Bounded Bilibili comments. Legacy danmaku helpers are not called by collect."""
from __future__ import annotations

import hashlib
import json
import math
import re
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import urlencode


RISK_CODES = {-352, -401, -403, 401, 403, 412, 429}


def api_data(payload):
    if payload.get('code') != 0:
        raise ValueError('Bilibili API code=' + str(payload.get('code')))
    return payload.get('data') or {}


def is_risk(exc):
    return getattr(exc, 'code', None) in RISK_CODES or any(
        re.search(r'(?:code=|Error )' + str(code) + r'\b', str(exc)) for code in RISK_CODES)


def comment_row(row, root=None):
    return {'id': str(row['rpid']), 'parent_id': root, 'reply_to_id': str(row.get('parent') or root) if root else None,
            'like_count': row.get('like'), 'reply_count': row.get('rcount'),
            'created_unix': row.get('ctime'), 'text': row.get('content', {}).get('message', '')}


def sample_comments(net, meta, pages, limit, reply_limit, sign):
    roots, page_evidence, threads, offset = {}, [], [], ''
    error, reply_blocked = None, None
    for _ in range(pages if limit else 0):
        try:
            params = sign({'type': 1, 'oid': meta['aid'], 'mode': 3, 'plat': 1,
                           'pagination_str': json.dumps({'offset': offset}, separators=(',', ':')),
                           'web_location': 1315875})
            data = api_data(net.json('https://api.bilibili.com/x/v2/reply/wbi/main?' + urlencode(params)))
            cursor = data.get('cursor') or {}
            pinned = data.get('top_replies') or []
            if not isinstance(pinned, list):
                pinned = []
            batch = [r for r in (data.get('replies') or []) + pinned if not r.get('root') and not r.get('parent')]
            roots.update({str(r['rpid']): comment_row(r) for r in batch})
            page_evidence.append({'cursor': cursor, 'candidate_ids': [str(r['rpid']) for r in batch]})
            next_offset = (cursor.get('pagination_reply') or {}).get('next_offset')
            if cursor.get('is_end') or not next_offset or next_offset == offset:
                break
            offset = next_offset
        except Exception as exc:
            error = exc
            break
    selected = sorted(roots.values(), key=lambda r: (-(r['like_count'] or 0), r['id']))[:limit]
    rows = []
    for root in selected:
        rows.append(root)
        children, reply_error = [], None
        if root['reply_count'] and reply_limit and not reply_blocked and not is_risk(error or ''):
            try:
                data = api_data(net.json('https://api.bilibili.com/x/v2/reply/reply?' + urlencode({
                    'type': 1, 'oid': meta['aid'], 'root': root['id'], 'pn': 1, 'ps': reply_limit})))
                unique = {str(r['rpid']): comment_row(r, root['id']) for r in data.get('replies') or []}
                children = list(unique.values())[:reply_limit]
            except Exception as exc:
                reply_error = str(exc)
                if is_risk(exc):
                    reply_blocked = reply_error
        elif root['reply_count'] and (reply_blocked or is_risk(error or '')):
            reply_error = 'Skipped after comment endpoint risk block'
        rows.extend(children)
        threads.append({'root_id': root['id'], 'returned_replies': len(children),
                        'reported_replies': root['reply_count'], 'requested_limit': reply_limit,
                        'scope': 'first reply page sample', 'error': reply_error})
    return rows, {'status': ('partial' if selected else 'blocked') if error or reply_blocked else 'sample',
                  'scope': 'bounded popular candidates, locally sorted by likes; not global top N',
                  'requested_roots': limit, 'page_limit': pages, 'candidate_count': len(roots),
                  'selected_roots': len(selected), 'count': len(rows), 'reply_limit_per_root': reply_limit,
                  'complete': False, 'pages': page_evidence, 'threads': threads,
                  'error': str(error) if error else None, 'reply_endpoint_blocked': reply_blocked}


def varint(buf, pos):
    value = 0
    for shift in range(0, 70, 7):
        if pos >= len(buf):
            raise ValueError('Truncated protobuf varint')
        byte = buf[pos]
        pos += 1
        value |= (byte & 127) << shift
        if not byte & 128:
            return value, pos
    raise ValueError('Oversized protobuf varint')


def fields(buf):
    pos = 0
    while pos < len(buf):
        tag, pos = varint(buf, pos)
        num, wire = tag >> 3, tag & 7
        if not num:
            raise ValueError('Invalid protobuf tag')
        if wire == 0:
            value, pos = varint(buf, pos)
        elif wire in (1, 2, 5):
            length = {1: 8, 5: 4}.get(wire)
            if wire == 2:
                length, pos = varint(buf, pos)
            if pos + length > len(buf):
                raise ValueError('Truncated protobuf field')
            value, pos = buf[pos:pos + length], pos + length
        else:
            raise ValueError('Unsupported protobuf wire type')
        yield num, wire, value


def parse_dm(payload):
    if payload.lstrip().startswith(b'{'):
        api_data(json.loads(payload))
        raise ValueError('Expected protobuf, received JSON')
    rows = []
    for num, wire, value in fields(payload):
        if (num, wire) != (1, 2):
            continue
        obj = {n: v for n, _, v in fields(value)}
        if 7 in obj:
            dmid = obj.get(12, b'').decode('utf-8') or str(obj.get(1, ''))
            if not dmid:
                raise ValueError('Missing danmaku ID')
            rows.append({'id': dmid, 'time_s': obj.get(2, 0) / 1000,
                         'text': obj[7].decode('utf-8')})
    return rows


def peak_windows(points, step, duration, count=3, radius=30):
    if step <= 0 or duration <= 0 or not points or not count:
        return []
    selected = []
    for index in sorted(range(len(points)), key=lambda i: points[i], reverse=True):
        center = index * step
        if not math.isfinite(points[index]) or points[index] <= 0 or center > duration:
            continue
        start, end = max(0, center - radius), min(duration, center + radius)
        if any(start < w['end_s'] and end > w['start_s'] for w in selected):
            continue
        selected.append({'time_s': center, 'value': points[index], 'start_s': start, 'end_s': end})
        if len(selected) == count:
            break
    return selected


def choose_samples(rows, limit):
    # Diverse original texts; counts are computed before this biased sample.
    unique = {row['text']: row for row in sorted(rows, key=lambda r: (r['time_s'], r['id']))}
    digits, other = [], []
    for row in unique.values():
        (digits if re.fullmatch(r'[0-9\s]+', row['text']) else other).append(row)

    def spread(items, cap):
        if len(items) <= cap:
            return items
        if not cap:
            return []
        return [items[round(i * (len(items) - 1) / max(1, cap - 1))] for i in range(cap)]

    digit_cap = min(3, len(digits), limit)
    return spread(other, limit - digit_cap) + spread(digits, digit_cap)


def sample_danmaku(net, meta, folder, save, peak_count=3, per_peak=12):
    duration = meta.get('duration_s') or 0
    status = {'status': 'sample', 'complete_history': False, 'official': {}, 'requests': []}
    windows, pool = [], []
    try:
        raw = net.json('https://bvc.bilivideo.com/pbp/data?' + urlencode({
            'aid': meta['aid'], 'cid': meta['cid'], 'bvid': meta['id'], 'r': 'loader'}))
        modules = raw.get('modules') or []
        curve = next((m.get('params', {}).get('data', {}) for m in modules if m.get('name') == 'pbp'), raw)
        points, step = curve.get('events', {}).get('default') or [], curve.get('step_sec') or 0
        if any(not isinstance(p, (int, float)) or not math.isfinite(p) or p < 0 for p in points):
            raise ValueError('Invalid official curve values')
        status['official'] = {'available': bool(points) and step > 0, 'step_sec': step,
                              'point_count': len(points), 'debug': curve.get('debug')}
        save(folder / 'high_energy.raw.json', raw)
        if status['official']['available']:
            status['curve_source'] = 'official_high_energy'
            windows = peak_windows(points, step, duration, peak_count)
    except Exception as exc:
        status['official'] = {'available': False, 'error': str(exc)}
    if status['official'].get('available'):
        indices = sorted({i for w in windows for i in range(int(w['start_s'] // 360) + 1,
                                                          int(max(w['start_s'], w['end_s'] - .001) // 360) + 2)})
        for index in indices:
            try:
                payload = net.bytes('https://api.bilibili.com/x/v2/dm/web/seg.so?' + urlencode({
                    'type': 1, 'oid': meta['cid'], 'pid': meta['aid'], 'segment_index': index}))
                pool.extend(parse_dm(payload))
                status['requests'].append({'segment': index, 'status': 'ok',
                                           'sha256': hashlib.sha256(payload).hexdigest()})
            except Exception as exc:
                status['requests'].append({'segment': index, 'status': 'blocked', 'error': str(exc)})
                status['status'] = 'partial'
                if is_risk(exc):
                    break
    else:
        # One bounded current-pool read. Full texts are never persisted.
        status['curve_source'] = 'local_current_xml_counts'
        try:
            payload = net.bytes('https://api.bilibili.com/x/v1/dm/list.so?' + urlencode({'oid': meta['cid']}))
            for elem in ET.fromstring(payload).findall('d'):
                parts = elem.attrib['p'].split(',')
                if len(parts) >= 8:
                    pool.append({'id': parts[7], 'time_s': float(parts[0]), 'text': elem.text or ''})
            pool = list({r['id']: r for r in pool}.values())
            bins = [0] * max(1, math.ceil(duration / 30))
            for row in pool:
                if 0 <= row['time_s'] <= duration:
                    bins[min(int(row['time_s'] // 30), len(bins) - 1)] += 1
            save(folder / 'danmaku.density.json', {'source': 'local current XML, not official curve',
                                                  'step_sec': 30, 'counts': bins, 'observed_count': len(pool)})
            windows = peak_windows(bins, 30, duration, peak_count)
            status['fallback_observed_count'] = len(pool)
            status['low_sample_size'] = len(pool) < 30
            if status['low_sample_size']:
                windows = []
        except Exception as exc:
            status.update(status='blocked', error=str(exc))
    pool = list({r['id']: r for r in pool if 0 <= r['time_s'] <= duration}.values())
    retained, peaks = {}, []
    for window in windows:
        observed = [r for r in pool if window['start_s'] <= r['time_s'] < window['end_s']]
        sample = choose_samples(observed, per_peak)
        retained.update({r['id']: r for r in sample})
        peaks.append({**window, 'observed_count': len(observed),
                      'numeric_count': sum(bool(re.fullmatch(r'[0-9\s]+', r['text'])) for r in observed),
                      'sample_ids': [r['id'] for r in sample]})
    samples = sorted(retained.values(), key=lambda r: (r['time_s'], r['id']))
    save(folder / 'danmaku.peaks.json', {'curve_source': status.get('curve_source'), 'peaks': peaks,
                                      'selection': 'up to 3 nonoverlapping high-value windows; +/-30 seconds',
                                      'sample_selection': 'distinct texts spread in time, at most 3 pure-digit texts per window; not random'})
    status.update(count=len(samples), peak_count=len(peaks), per_peak_limit=per_peak,
                  scope='peak-window text samples only; observed counts are from returned current data')
    if not windows and status['status'] != 'blocked':
        status['status'] = 'no_peak'
    return samples, status


def collect(net, meta, folder, pages=1, limit=10, reply_limit=5):
    from research import now, safe_error, save, write_csv

    # Fewer requests, modest pacing, no background retry or identity switching.
    net.delay = max(net.delay, 1.2)
    status = {'profile': 'bilibili_sample_v2', 'collected_at': now(), 'comments': {'status': 'disabled'}}
    if pages and limit:
        try:
            import yt_dlp
            with yt_dlp.YoutubeDL({'quiet': True, 'no_warnings': True, 'cachedir': False,
                                   **({'proxy': ''} if net.mode == 'direct' else {})}) as ydl:
                ie = ydl.get_info_extractor('BiliBili')
                rows, comments = sample_comments(net, meta, pages, limit, reply_limit,
                                                 lambda params: ie._sign_wbi(params, str(meta['aid'])))
            save(folder / 'comments.json', rows)
            write_csv(folder / 'comments.csv', rows, ['id', 'parent_id', 'reply_to_id', 'text', 'like_count', 'created_unix', 'reply_count'])
            status['comments'] = comments
        except Exception as exc:
            status['comments'] = {'status': 'blocked', 'error': safe_error(exc), 'complete': False}
    # Current Bilibili workflow only collects comments. Keep historical files intact.
    status['danmaku'] = {'status': 'disabled', 'reason': 'not part of the default Bilibili report'}
    # Sanitize error strings consistently with the main collector.
    def scrub(value):
        if isinstance(value, dict):
            return {k: (safe_error(v) if k in {'error', 'reply_endpoint_blocked'} and isinstance(v, str) else scrub(v)) for k, v in value.items()}
        if isinstance(value, list):
            return [scrub(v) for v in value]
        return value
    status = scrub(status)
    save(folder / 'interactions.status.json', status)
    return status
