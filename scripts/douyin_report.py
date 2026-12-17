"""Build a portable Douyin offline report from local metadata; no network or ASR."""
import argparse
import csv
import hashlib
import html
import json
from pathlib import Path
import re
from collections import Counter

from bilibili_report_data import date_order, load_json, transcript, within
from report_statistics import benchmark, is_number, percentile_rank, publication_age_days, relative_change

ASSETS = Path(__file__).resolve().parents[1] / 'assets'
MARKER = '.douyin-report.json'
METRICS = {'like': '点赞', 'favorite': '收藏', 'reply': '评论', 'share': '分享'}
NOTES = '''本报告只读取指定资料库，不联网、不采集、不转写、不调用模型。
对照B站报告布局：点赞数量柱状图、四项互动数量百分位曲线、同步滚动、定位、详情与默认前5条目录。
没有公开播放量，不生成以播放量为分母的互动率，不展示投币或评论正文。
有效精确计数优先；精确值缺失时可使用标注后的网页约数。原始显示、精确值和计算使用数量分别保存。
均值、中位数、相对变化和排名按可用数量计算；含约数时不能当成精确名次，并列按计算值处理。
相对变化=本条值/基准-1。基准为零或缺失时不计算。默认中位数，可切换逐作品等权均值。
百分位=(低于本条个数+(并列个数-1)/2)/(有效样本数-1)*100；单样本为50，缺失不参与。
搜索、排序和隐藏曲线不会改变全批比较范围。50分是中位排名，不是互动率或实际差距大小。
按实际发布时间由新到旧编号，缺失时间排后，置顶不影响顺序；北京时间显示，JSON/CSV保留源时间。
横轴作品等间距，数量为采集时快照，不按发布天数校正；不同作品的累积时间不同。
文案摘录来自发布文案，不冒充口播概述；已有逐字稿按文件实际状态只读复用。
生成报告不代表来源范围已经验证完整；覆盖状态与原接口受限记录来自manifest。
'''


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + '.tmp')
    temporary.write_text(text, encoding='utf-8')
    temporary.replace(path)


def encode(value):
    return json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False)


def safe_csv(value):
    return "'" + value if isinstance(value, str) and value.lstrip().startswith(('=', '+', '-', '@')) else value


def nonnegative(value):
    return value if is_number(value) and value >= 0 else None


def metric(meta, key):
    def field(name):
        section = meta.get(name)
        return section.get(key) if isinstance(section, dict) else None
    exact = nonnegative(field('statistics'))
    raw_display = field('statistics_display')
    if not isinstance(raw_display, str):
        raw_display = None
    parsed = None
    has_unit = False
    if raw_display:
        match = re.fullmatch(r'\s*(\d+(?:\.\d+)?)\s*([万亿]?)\s*', raw_display)
        if match:
            has_unit = bool(match[2])
            parsed = float(match[1]) * {'': 1, '万': 10000, '亿': 100000000}[match[2]]
            parsed = nonnegative(parsed)
    estimate = nonnegative(field('statistics_estimate'))
    value = exact if exact is not None else estimate if estimate is not None else parsed
    approximate = value is not None and exact is None and (has_unit or field('statistics_is_approximate') is True)
    display = raw_display
    if exact is not None or display is None:
        display = (str(int(value)) if float(value).is_integer() else format(value, 'g')) if value is not None else None
    return {'value': value, 'exact': exact, 'raw_display': raw_display, 'display': display,
            'approximate': approximate}


def publication_order(record):
    """Keep a date-only observation at the start of its Beijing calendar day for sorting only."""
    stamp = record.get('published_at')
    day = record.get('published_at_beijing')
    if not stamp and isinstance(day, str) and re.fullmatch(r'\d{4}-\d{2}-\d{2}', day):
        stamp = day + 'T00:00:00+08:00'
    return date_order(stamp)


def build_data(root, title=None, *, metadata_only=False):
    warnings = []
    manifest = load_json(root / 'manifest.json', {}, warnings)
    profile = load_json(root / 'profile.json', {}, warnings)
    explicit = isinstance(manifest.get('items'), (dict, list))
    items = manifest.get('items', {})
    if isinstance(items, dict):
        items = list(items.values())
    if not explicit:
        items = [{'key': p.parent.name} for p in sorted((root / 'videos').glob('*/metadata.json'))]
    if not isinstance(items, list):
        items = []
    grouped, skipped = {}, 0
    for item in items:
        if not isinstance(item, dict) or item.get('platform') not in (None, 'douyin'):
            skipped += 1
            continue
        key = item.get('key')
        if not isinstance(key, str) or not key or re.search(r'[/\\]', key) or key in ('.', '..'):
            warnings.append('跳过无效作品路径')
            continue
        folder = root / 'videos' / key
        if not within(root, folder):
            warnings.append('跳过资料库外的作品路径')
            continue
        meta = load_json(folder / 'metadata.json', {}, warnings)
        if not meta:
            warnings.append(key + ': 无可用元数据')
            continue
        if meta.get('platform', item.get('platform')) not in (None, 'douyin'):
            skipped += 1
            continue
        video_id = str(meta.get('id') or item.get('id') or '')
        if not re.fullmatch(r'\d{16,24}', video_id):
            warnings.append(key + ': 无有效抖音作品ID')
            continue
        previous = grouped.get(video_id)
        if previous:
            warnings.append(video_id + ': 重复作品采用采集时间最新的一整份统计')
            if date_order(previous[0].get('collected_at')) >= date_order(meta.get('collected_at')):
                continue
        grouped[video_id] = (meta, item, folder)
    records = []
    for video_id, (meta, item, folder) in grouped.items():
        description = meta.get('description') or meta.get('title') or ''
        if not isinstance(description, str):
            description = ''
        caption = re.sub(r'#[^\s#]+', '', description).strip()
        summary = caption[:220] + ('…' if len(caption) > 220 else '')
        author = meta.get('author') or {}
        if not isinstance(author, dict):
            author = {'name': str(author)}
        # Reuse file validation, but never request a missing transcript.
        existing = ({'status': 'excluded', 'status_label': '本次不载入'}
                    if metadata_only else transcript(folder, item, warnings))
        state = existing['status']
        not_requested = item.get('transcript_status') == 'not_requested' or meta.get('transcript_status') == 'not_requested' or manifest.get('transcripts_requested') is False
        if state == 'pending' and not_requested:
            state, label = 'not_requested', '未获取（按要求）'
        else:
            label = existing['status_label']
        fields = {k: metric(meta, k) for k in METRICS}
        raw_title = meta.get('title')
        if not isinstance(raw_title, str) or not raw_title.strip():
            raw_title = description or video_id
        r = {
            'id': video_id, 'key': item['key'], 'title': raw_title,
            'url': 'https://www.douyin.com/video/' + video_id,
            'author': author.get('name') or '作者未提供', 'description': description,
            'published_at': meta.get('published_at'), 'collected_at': meta.get('collected_at'),
            'duration_s': nonnegative(meta.get('duration_s')), 'pinned': meta.get('pinned') is True,
            'publication_age_days': publication_age_days(meta.get('published_at'), meta.get('collected_at')),
            'summary': summary or '暂无发布文案',
            'summary_basis': '来源：抖音公开发布文案；去掉话题标签并摘录前220字，未据此推断实际口播。',
            'display': {k: f['display'] for k, f in fields.items()},
            'raw_display': {k: f['raw_display'] for k, f in fields.items()},
            'approximate': {k: f['approximate'] for k, f in fields.items()},
            'exact': {k: f['exact'] for k, f in fields.items()},
            'view': None, 'transcript_status': state, 'transcript_status_label': label,
            'transcript': existing,
            **{k: f['value'] for k, f in fields.items()},
        }
        for name in ('published_at_beijing', 'publication_precision', 'author_verification',
                     'metadata_updates', 'missing_fields', 'description_precision'):
            if name in meta:
                r[name] = meta[name]
        if meta.get('description_precision') == 'title_only':
            r['summary_basis'] = '仅取得公开标题，完整发布文案缺失。'
        records.append(r)
    records.sort(key=lambda r: -publication_order(r))
    benchmarks = {k: benchmark([r[k] for r in records]) for k in METRICS}
    for index, r in enumerate(records, 1):
        r['index'] = index
        for k in METRICS:
            r[k + '_percentile'] = percentile_rank(r[k], [v[k] for v in records])
            for basis in ['median', 'mean']:
                r[k + '_vs_' + basis] = relative_change(r[k], benchmarks[k][basis])
    authors = list(dict.fromkeys(r['author'] for r in records))
    default_title = profile.get('name') or (authors[0] if len(authors) == 1 else '抖音视频研究')
    sources = manifest.get('sources', [])
    sources = sources if isinstance(sources, list) else []
    scope = Counter(s.get('status', '未声明') for s in sources if isinstance(s, dict))
    coverage = '来源范围：' + '；'.join(f'{key} {value}项' for key, value in scope.items()) if scope else '来源范围未声明。'
    notes = NOTES
    if metadata_only:
        notes = NOTES.replace('已有逐字稿按文件实际状态只读复用', '本次仅展示作品数据，未读取已有逐字稿')
        coverage = '本次仅展示元数据。' + '、'.join(
            f'{label} {benchmarks[key]["sample_count"]} 条' for key, label in METRICS.items()) + '。' + coverage
    return {
        'schema_version': 'douyin-report-1.0', 'title': title or default_title,
        'subtitle': '抖音 · ' + str(default_title), 'profile': profile,
        'records': records, 'benchmarks': benchmarks, 'comparison_default': 'median',
        'default_timezone': 'Asia/Shanghai', 'notes': notes.splitlines(), 'warnings': warnings,
        'summary': {'scope': coverage + ' 本报告只展示所选有效作品，不能据此推断全账号或最新范围完整。',
                    'selected_videos': len(records), 'skipped_other_platforms': skipped,
                    'transcripts_ready': sum(r['transcript_status'] in ('complete', 'text_only') for r in records),
                    'transcripts_not_requested': sum(r['transcript_status'] == 'not_requested' for r in records),
                    'sources': sources},
    }


def generate(root, output=None, title=None, *, metadata_only=False):
    root = Path(root).resolve()
    if not root.is_dir():
        raise ValueError('资料库不存在')
    output = Path(output).resolve() if output else root / 'report'
    marker = output / MARKER
    if output.exists() and any(output.iterdir()) and not marker.is_file():
        raise ValueError('输出目录非空且没有本生成器标记，拒绝覆盖')
    previous = load_json(marker, {}, [])
    data = build_data(root, title, metadata_only=metadata_only)
    generated = []
    def emit(name, text):
        write(output / name, text)
        generated.append(name)
    for name in ('report.js', 'douyin.css', 'chart-navigation.js'):
        emit('assets/' + name, (ASSETS / 'douyin-report' / name).read_text(encoding='utf-8'))
    emit('assets/report.css', (ASSETS / 'bilibili-report/report.css').read_text(encoding='utf-8'))
    payload = encode(data)
    emit('视频数据.json', payload)
    version = hashlib.sha256(''.join((output / f).read_text(encoding='utf-8') for f in generated).encode()).hexdigest()[:12]
    substitutions = {'REPORT_TITLE': html.escape(data['title']), 'REPORT_SUBTITLE': html.escape(data['subtitle']),
                     'REPORT_DATA': payload.replace('<', r'\u003c').replace('>', r'\u003e').replace('&', r'\u0026'),
                     'ASSET_VERSION': version}
    page = re.sub(r'__(REPORT_TITLE|REPORT_SUBTITLE|REPORT_DATA|ASSET_VERSION)__',
                  lambda m: substitutions[m[1]], (ASSETS / 'douyin-report/template.html').read_text(encoding='utf-8'))
    emit('index.html', page)
    fields = [('index', '编号'), ('id', '作品ID'), ('title', '标题'), ('published_at', '发布时间UTC'),
              ('collected_at', '采集时间UTC'), ('duration_s', '时长秒')]
    for k, label in METRICS.items():
        fields.extend([(k, label + '计算数量_可含约数'), (k + '_display', label + '页面显示'),
                       (k + '_raw_display', label + '原始缩写'), (k + '_exact', label + '精确值_未知留空'),
                       (k + '_approximate', label + '是否约数'), (k + '_vs_median', label + '相对中位数变化'),
                       (k + '_vs_mean', label + '相对均值变化'), (k + '_percentile', label + '百分位0至100')])
    fields.extend([('url', '视频链接'), ('transcript_status_label', '逐字稿状态'), ('description', '发布文案或标题'),
                   ('published_at_beijing', '北京日期或时间'), ('author_verification', '作者核验'),
                   ('missing_fields', '待补字段'), ('metadata_updates', '补查来源、时间及字段')])
    with (output / '视频总表.csv').open('w', encoding='utf-8-sig', newline='') as stream:
        writer = csv.writer(stream)
        writer.writerow([label for k, label in fields])
        for r in data['records']:
            row = dict(r)
            row['missing_fields'] = '、'.join(r.get('missing_fields') or [])
            row['metadata_updates'] = json.dumps(r['metadata_updates'], ensure_ascii=False) if r.get('metadata_updates') else ''
            for k in METRICS:
                row.update({k + '_display': r['display'][k], k + '_raw_display': r['raw_display'][k],
                            k + '_exact': r['exact'][k], k + '_approximate': r['approximate'][k]})
            writer.writerow([safe_csv(row.get(k)) for k, label in fields])
    generated.append('视频总表.csv')
    text = ['# 发布文案与标题', '', '来源为平台发布文案或公开标题。', '']
    for r in data['records']:
        emit('details/' + r['id'] + '.json', encode(r))
        text.extend([f"## #{r['index']:02} {r['title']}", '', r['url'], '', r['description'], ''])
    emit('发布文案.md', '\n'.join(text))
    emit('数据口径.txt', '\n'.join(data['notes']) + '\n')
    for stale in set(previous.get('generated_files', [])) - set(generated):
        target = (output / stale).resolve()
        if target.is_relative_to(output) and target.is_file():
            target.unlink()
    write(marker, encode({'generator': 'douyin-report-1.0', 'generated_files': generated}))
    return data, output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', required=True)
    parser.add_argument('--output')
    parser.add_argument('--title')
    parser.add_argument('--metadata-only', action='store_true', help='不读取、展示或导出已有逐字稿')
    args = parser.parse_args()
    try:
        data, output = generate(args.root, args.output, args.title, metadata_only=args.metadata_only)
    except (OSError, ValueError) as exc:
        parser.exit(2, f'生成失败：{exc}\n')
    print(json.dumps({'ok': True, 'html': str(output / 'index.html'), 'videos': len(data['records']),
                      'warnings': data['warnings']}, ensure_ascii=True))


if __name__ == '__main__':
    main()
