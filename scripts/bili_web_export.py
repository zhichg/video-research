"""Audit one metadata-only Bilibili browser run and export a compact CSV."""
from pathlib import Path
from datetime import datetime, timezone, timedelta
import json
import sys
from research import write_csv

def load(path):
    return json.loads(path.read_text(encoding='utf-8'))

def export(root, uid, limit):
    manifest = load(root / 'manifest.json')
    source = manifest['sources'][0]
    rows, pending, missing = [], [], {}
    fields = 'view like favorite reply coin share danmaku'.split()
    for item in manifest['items'].values():
        key = item['key']
        folder = root / 'videos' / key
        meta = load(folder / 'metadata.json')
        if str(meta['author']['mid']) != uid or meta['id'] != item['id']:
            raise ValueError('author or BV mismatch')
        if any(folder.glob('transcript*')) or any(folder.glob('platform-subtitle*')):
            raise ValueError('unexpected transcript files')
        if item.get('pending') or meta['source'] != 'detail':
            pending.append(meta['id'])
        values = {k:meta['statistics'].get(k) for k in fields}
        row = dict(bvid=meta['id'], author=meta['author']['name'], uid=uid, title=meta['title'],
                   published_at_beijing=datetime.fromisoformat(meta['published_at']).astimezone(
                       timezone(timedelta(hours=8))).strftime('%Y-%m-%d %H:%M:%S'),
                   duration_s=meta['duration_s'], **values, url=meta['url'], collected_at=meta['collected_at'])
        for k, value in row.items():
            if value is None or value == '':
                missing.setdefault(k, []).append(meta['id'])
        rows.append(row)
    rows.sort(key=lambda row:row['published_at_beijing'],reverse=True)
    unique = len({r['bvid'] for r in rows})
    ok = unique == len(rows) == limit and not pending and not missing and source['status']=='limited'
    audit = dict(uid=uid, requested=limit, unique=unique, pages=source['pages'], profile_total=source['total'],
                 pending=pending, missing=missing, complete=ok, transcript='not_requested')
    if rows:
        write_csv(root / 'overview.csv', rows, list(rows[0]))
    (root / 'metadata-status.json').write_text(json.dumps(audit,indent=2), encoding='utf-8')
    print(json.dumps(audit))
    return ok

if __name__ == '__main__':
    sys.exit(0 if export(Path(sys.argv[1]), sys.argv[2], int(sys.argv[3])) else 2)
