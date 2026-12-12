"""Build the Bilibili offline HTML report from a local library (stdlib only)."""
import argparse
import csv
import hashlib
import html
import json
import re
from pathlib import Path
import sys

from bilibili_report_data import METRICS, build_data, load_json

ASSETS = Path(__file__).resolve().parents[1] / 'assets' / 'bilibili-report'
MARKER = '.video-research-report.json'
NOTES = '''本报告只读取既有资料库，不采集网络、不调用ASR或外部模型。
播放量为累计次数；点赞率、收藏率、评论率、投币率、分享率分别以对应平台总数除以播放量。缺失或分母为0时为空，不补零。评论样本数不用于计算评论率。
作品按发布时间由新到旧编号，日期缺失排在最后；编号属于本批快照，BV号用于长期关联。横轴为每作品等间距，以日期和标题标注，不表示等长时间间隔。
多P按BV号合并为一个作品，只采用采集时间最新的一份作品统计，既不相加也不逐字段拼接；各P逐字稿分别保存和展示。
单条指标默认比较全批有效作品的中位数，可切换等权均值。相对变化=(本条指标/基准-1)，网页与CSV以百分比显示，JSON保存小数；基准为0时不可计算。
互动曲线默认百分位排名，五项指标分别由低到高排序映射到0–100。公式=(低于本条个数+(相同值个数-1)/2)/(有效样本数-1)*100。并列取平均名次；只有1条时为50；缺失不参与。50分表示中位排名。排名反映相对位置，不反映差距大小；可切回实际比率。
搜索、排序、图例切换不改变基准和排名范围。不同视频统计采集时间可能不同，全部均为快照。
发布天数按各作品采集时间减去发布时间计算，不按打开网页的时间计算；播放量未按发布时长校正。
缺少逐字稿不阻止出报告。文件实际可用状态与采集队列状态分开展示；只有文本时不声称具备字级或段级时间戳。机器逐字稿未人工逐句校对。
无外部概述时展示作者简介摘录，明确标注来源；没有简介则显示待补充。确定性脚本不将标题或作者简介冒充实际口播概述。外部概述依据逐条标明。
高赞评论仅在已采集的有界候选内按点赞排序，回复是有限样本，不保证全站前十或回复全量。仅生成逐字稿和评论阅读区。
生成文件位于报告目录，原始资料不改写。链接依赖原资料库路径；分享报告时应检查本地资料链接是否仍可达。
'''


def write_text(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + '.tmp')
    temporary.write_text(text, encoding='utf-8')
    temporary.replace(path)


def safe_csv(value):
    return "'" + value if isinstance(value, str) and value.lstrip().startswith(('=', '+', '-', '@')) else value


def generate(root, output=None, summaries=None, title=None, timezone='Asia/Shanghai'):
    if timezone != 'Asia/Shanghai':
        raise ValueError('报告统一使用北京时间 Asia/Shanghai')
    root = Path(root).resolve()
    if not root.is_dir():
        raise ValueError('资料库不存在')
    output = Path(output).resolve() if output else root / 'report'
    if output.exists() and any(output.iterdir()) and not (output / MARKER).is_file():
        raise ValueError('输出目录非空且不属于本生成器，请指定一个新的空目录')
    source_summaries = Path(summaries).resolve() if summaries else root / 'report-summaries.json'
    warnings = []
    if summaries and not source_summaries.is_file():
        raise ValueError('指定的概述文件不存在')
    summary_map = load_json(source_summaries, {}, warnings)
    report = build_data(root, output, summary_map, title, timezone)
    report['warnings'] = warnings + report['warnings']
    output.mkdir(parents=True, exist_ok=True)
    previous = load_json(output / MARKER, {}, [])
    generated = []
    def emit(name, text):
        write_text(output / name, text)
        generated.append(name)
    asset_names = ('report.css', 'report.js', 'video-detail.js', 'chart-navigation.js')
    for name in asset_names:
        emit('assets/' + name, (ASSETS / name).read_text(encoding='utf-8'))
    serialized = json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False)
    emit('视频数据.json', serialized)
    fingerprint = hashlib.sha256(''.join((ASSETS / f).read_text(encoding='utf-8') for f in asset_names).encode()).hexdigest()[:12]
    template = (ASSETS / 'template.html').read_text(encoding='utf-8')
    embedded = serialized.replace('<', r'\u003c').replace('>', r'\u003e').replace('&', r'\u0026')
    replacements = {'REPORT_TITLE': html.escape(report['title']), 'REPORT_SUBTITLE': html.escape(report['subtitle']),
                    'REPORT_DATA': embedded, 'ASSET_VERSION': fingerprint}
    template = re.sub(r'__(REPORT_TITLE|REPORT_SUBTITLE|REPORT_DATA|ASSET_VERSION)__',
                      lambda match: replacements[match.group(1)], template)
    emit('index.html', template)
    fields = [('index', '编号'), ('bvid', 'BV号'), ('title', '标题'), ('author', '作者'), ('summary', '内容概述或简介摘录'),
              ('summary_basis', '概述依据'), ('transcript_status_label', '逐字稿状态'), ('part_count', '选中分P数'),
              ('published_at', '发布时间UTC'), ('collected_at', '采集时间UTC'), ('publication_age_days', '采集时发布天数'),
              ('view', '播放量'), ('like', '点赞数'), ('favorite', '收藏数'), ('reply', '评论数'), ('coin', '投币数'), ('share', '分享数')]
    for key, label in [('view', '播放量'), ('like_rate', '点赞率'), ('favorite_rate', '收藏率'), ('reply_rate', '评论率'), ('coin_rate', '投币率'), ('share_rate', '分享率')]:
        if key != 'view':
            fields.append((key, label))
        fields += [(key + '_vs_median', label + '相对中位数变化'), (key + '_vs_mean', label + '相对均值变化'),
                   (key + '_percentile', label + '百分位排名0–100')]
    csv_path = output / '视频总表.csv'
    with csv_path.with_suffix('.csv.tmp').open('w', encoding='utf-8-sig', newline='') as stream:
        writer = csv.writer(stream)
        writer.writerow([label for _, label in fields])
        for r in report['records']:
            writer.writerow([f'{r[key]:.4%}' if r.get(key) is not None and (key.endswith('_rate') or '_vs_' in key)
                             else safe_csv(r.get(key)) for key, _ in fields])
    csv_path.with_suffix('.csv.tmp').replace(csv_path)
    generated.append('视频总表.csv')
    md = ['# ' + report['title'], '', '每条来源分别标明；原始逐字稿未改写。', '']
    for r in report['records']:
        emit('details/' + r['bvid'] + '.json', json.dumps(r, ensure_ascii=False, indent=2, allow_nan=False))
        md += [f"## #{r['index']:02} {r['title']}", '', f"BV号：{r['bvid']} · 逐字稿：{r['transcript_status_label']}",
               '', r['summary'], '', '依据：' + r['summary_basis'], '']
    emit('内容概述.md', '\n'.join(md))
    emit('数据口径.txt', NOTES)
    # Only stale files recorded by this generator may be removed; never traverse outside output.
    for stale in set(previous.get('generated_files', [])) - set(generated):
        target = (output / stale).resolve()
        if target.is_relative_to(output) and target.is_file():
            target.unlink()
    write_text(output / MARKER, json.dumps({'schema': 1, 'generated_files': generated}, ensure_ascii=False, indent=2))
    return report, output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', required=True)
    parser.add_argument('--output')
    parser.add_argument('--summaries', help='Optional BV-keyed JSON: {BV: {text, basis}}')
    parser.add_argument('--title')
    parser.add_argument('--timezone', default='Asia/Shanghai', choices=['Asia/Shanghai'])
    args = parser.parse_args()
    try:
        report, output = generate(args.root, args.output, args.summaries, args.title, args.timezone)
        print(json.dumps({'ok': True, 'html': str(output / 'index.html'), 'videos': len(report['records']),
                          'transcript_parts_ready': report['summary']['ready_transcript_parts'],
                          'warnings': report['warnings']}, ensure_ascii=False))
        return 0
    except (OSError, ValueError) as exc:
        print(json.dumps({'ok': False, 'error': str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == '__main__':
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    raise SystemExit(main())
