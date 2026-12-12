"""Prepare local evidence and render the current concise single-video report."""
import argparse
import csv
import io
import json
import re
from pathlib import Path

from breakdown_data import build_context, digest, load, transcript_text, valid_id
from report_statistics import is_number
from breakdown_chart import comparison_rows, chart_svg, number
from breakdown_reader import validate_reader, reader_html, reader_text, ASSETS

MARKER = '.video-breakdown.json'
GENERATED = {'index.html', 'report.css', 'chart-scale.js', '详细拆解.txt', '详细拆解.md',
             '数据对照.json', '数据对照.csv', 'charts/performance.svg', '拆解数据.json'}


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + '.tmp')
    temporary.write_text(text, encoding='utf-8')
    temporary.replace(path)


def save(path, value):
    write(path, json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False))


def owned_output(output, vid):
    output = Path(output).resolve()
    if output.exists() and any(output.iterdir()):
        if not (output / MARKER).is_file():
            raise ValueError('输出目录非空且不属于详细拆解生成器，请换新目录')
        marker = load(output / MARKER)
        if marker.get('video_id') != vid:
            raise ValueError('输出目录属于另一个视频，请换新目录')
    output.mkdir(parents=True, exist_ok=True)
    return output


def prepare(output, video, root=None, report=None, page=None):
    context = build_context(video, root, report, page)
    output = owned_output(output, context['video']['video_id'])
    old_marker = load(output / MARKER) if (output / MARKER).is_file() else {}
    old_files = set(old_marker.get('generated_files', [])) & GENERATED
    old_hash = digest(output / '原文证据.json') if (output / '原文证据.json').is_file() else None
    save(output / '原文证据.json', context)
    current_hash = digest(output / '原文证据.json')
    write(output / '完整逐字稿.txt', transcript_text(context))
    if old_hash and old_hash != current_hash:
        for name in old_files:
            (output / name).unlink(missing_ok=True)
        old_files = set()
    save(output / MARKER, {'video_id': context['video']['video_id'], 'context_sha256': current_hash,
                           'generated_files': sorted(old_files)})
    return context, current_hash


def text(value, name):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(name + '须为非空文本')
    return value


def compact(value):
    return re.sub(r'\s+', '', value)


def evidence(context, item):
    if not isinstance(item, dict):
        raise ValueError('证据须为对象')
    kind = item.get('type')
    if kind == 'metric':
        key = item.get('key')
        if key not in context['video']['metrics'] or not is_number(context['video']['metrics'][key]):
            raise ValueError('指标缺失或不受支持：' + str(key))
        return
    quote = text(item.get('quote'), '引文')
    if kind == 'comment':
        if context['video']['platform'] != 'bilibili':
            raise ValueError('抖音拆解不使用评论正文')
        comment = next((c for c in context.get('comments', []) if c['id'] == str(item.get('comment_id'))), None)
        if not comment or compact(quote) not in compact(comment['text']):
            raise ValueError('评论引文与来源不符')
        return
    if kind == 'metadata':
        key = item.get('field')
        if key not in ('title', 'description', 'author', 'published_at'):
            raise ValueError('元数据字段无效')
        if compact(quote) not in compact(str(context['video'].get(key) or '')):
            raise ValueError('元数据引文与来源不符')
        return
    if kind != 'transcript':
        raise ValueError('证据type无效')
    part = next((p for p in context['parts'] if p['key'] == item.get('part_key')), None)
    if not part or not part['available']:
        raise ValueError('对应分P无可读逐字稿')
    if part['segments']:
        start, end = item.get('start'), item.get('end')
        if not (is_number(start) and is_number(end) and 0 <= start < end):
            raise ValueError('有时间戳的引文须提供有效start/end')
        ceiling = max(part['duration_s'] or 0, max(s['end'] for s in part['segments']))
        if end > ceiling + .01:
            raise ValueError('引文超出所选分P时间范围')
        source = ''.join(s['text'] for s in part['segments'] if s['start'] < end and s['end'] > start)
    else:
        if item.get('start') is not None or item.get('end') is not None:
            raise ValueError('纯文本稿不能附加估计时间戳')
        source = part['text']
    if compact(quote) not in compact(source):
        raise ValueError('逐字稿引文不在指定时间段内：' + part['key'])


def validate(context, analysis, context_hash):
    if not isinstance(analysis, dict) or analysis.get('video_id') != context['video']['video_id']:
        raise ValueError('分析目标与原文证据不一致')
    if not valid_id(context['video']['video_id']) or context['video']['platform'] not in ('bilibili','douyin'):
        raise ValueError('平台或作品ID无效')
    if analysis.get('context_sha256') != context_hash:
        raise ValueError('原文证据已变化或哈希不符，请重新阅读后更新分析')
    available = {p['key'] for p in context['parts'] if p['available']}
    declared = analysis.get('read_parts')
    if not isinstance(declared, list) or not all(isinstance(k,str) for k in declared) or set(declared) != available:
        raise ValueError('read_parts须声明读完所有可用分P')
    validate_reader(context, analysis, evidence)


def render(context_path, analysis_path, output):
    context_path, analysis_path = Path(context_path).resolve(), Path(analysis_path).resolve()
    context, analysis = load(context_path), load(analysis_path)
    context_hash = digest(context_path)
    validate(context, analysis, context_hash)
    page, plain, rows = reader_html(context, analysis), reader_text(context, analysis), comparison_rows(context)
    output = owned_output(output, context['video']['video_id'])
    target = output / '原文证据.json'
    if target.resolve() != context_path:
        target.write_bytes(context_path.read_bytes())
    write(output / '完整逐字稿.txt', transcript_text(context))
    write(output / '详细拆解.txt', plain)
    title, _, rest = plain.partition('\n')
    write(output / '详细拆解.md', '# '+title+'\n'+rest)
    save(output / '数据对照.json', rows)
    save(output / '拆解数据.json', {'context_sha256':context_hash, 'video_id':context['video']['video_id'], 'analysis':analysis})
    table = io.StringIO(newline='')
    writer = csv.writer(table, lineterminator='\n')
    writer.writerow(['指标','本视频计算值','归档中位数计算值','相对倍数','有效样本数','状态','本条含约数','参照含约数'])
    for row in rows:
        writer.writerow([row['label'],row['value'],row['median'],row['multiple'],row['sample_count'],row['status'],row['value_approximate'],row['median_approximate']])
    write(output / '数据对照.csv', '\ufeff'+table.getvalue())
    write(output / 'charts' / 'performance.svg', chart_svg(rows))
    write(output / 'report.css', (ASSETS / 'reader.css').read_text(encoding='utf-8'))
    write(output / 'chart-scale.js', (ASSETS / 'chart-scale.js').read_text(encoding='utf-8'))
    write(output / 'index.html', page)
    save(output / MARKER, {'video_id':context['video']['video_id'], 'context_sha256':context_hash,
                           'generated_files':sorted(GENERATED)})
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    prepare_cmd = commands.add_parser('prepare')
    sources = prepare_cmd.add_mutually_exclusive_group(required=True)
    sources.add_argument('--root')
    sources.add_argument('--report')
    prepare_cmd.add_argument('--video', required=True)
    prepare_cmd.add_argument('--part', type=int)
    prepare_cmd.add_argument('--output', required=True)
    render_cmd = commands.add_parser('render')
    render_cmd.add_argument('--context', required=True)
    render_cmd.add_argument('--analysis', required=True)
    render_cmd.add_argument('--output', required=True)
    args = parser.parse_args()
    try:
        if args.command == 'prepare':
            context, sha = prepare(args.output, args.video, args.root, args.report, args.part)
            result = {'ok':True, 'video_id':context['video']['video_id'], 'context_sha256':sha,
                      'coverage':context['coverage'], 'parts':[{'key':p['key'],'available':p['available'],'segments':len(p['segments'])} for p in context['parts']],
                      'context':str(Path(args.output).resolve() / '原文证据.json')}
        else:
            out = render(args.context, args.analysis, args.output)
            result = {'ok':True, 'html':str(out / 'index.html')}
        print(json.dumps(result, ensure_ascii=False))
        return 0
    except (OSError, ValueError, TypeError, KeyError) as exc:
        print(json.dumps({'ok':False,'error':str(exc)}, ensure_ascii=False))
        return 1


if __name__ == '__main__':
    main()
