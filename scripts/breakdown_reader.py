"""Validate and render concise, evidence-backed single-video reports."""
import hashlib
import html
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from breakdown_chart import comparison_rows, chart_svg, number
from breakdown_data import timestamp
from report_statistics import is_number

ASSETS = Path(__file__).resolve().parents[1] / 'assets' / 'video-breakdown'
CHAPTERS = {'data':'数据分析','topic':'选题分析','title':'标题分析','opening':'开头分析',
            'structure':'内容安排','comments':'评论与反馈','ideas':'可尝试的选题'}
KINDS = {'fact':'事实','analysis':'分析','hypothesis':'假设','suggestion':'建议'}


def require_text(value, name):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(name + '须为非空文本')


def opening_texts(context, analysis):
    result, seen = [], set()
    parts = {p['key']:p for p in context['parts']}
    for spec in analysis.get('opening_ranges', []):
        if not isinstance(spec, dict) or spec.get('part_key') not in parts:
            raise ValueError('开头范围的分P无效')
        key = spec['part_key']; part = parts[key]
        if key in seen or not part['available']:
            raise ValueError('开头范围重复或对应文稿不可用')
        seen.add(key)
        if part['segments']:
            end = spec.get('end')
            if spec.get('start',0) != 0 or not is_number(end) or end <= 0:
                raise ValueError('开头须从0开始，end须为有效语音段末尾')
            if not any(abs(end-s['end']) < .001 for s in part['segments']):
                raise ValueError('开头end须对齐来源语音段末尾，不能截断原句')
            text = ''.join(s['text'] for s in part['segments'] if s['start'] < end)
            caption = f'查看开头原文（P{part["page"]} · 00:00—{timestamp(end)}）'
        else:
            end = spec.get('end_char')
            if not isinstance(end,int) or isinstance(end,bool) or not 0 < end <= len(part['text']):
                raise ValueError('纯文本开头须提供有效end_char，不编时间戳')
            if 'start' in spec or 'end' in spec:
                raise ValueError('纯文本开头不接受时间戳')
            text = part['text'][:end]
            caption = f'查看开头原文（P{part["page"]} · 无时间戳）'
        require_text(text, '开头原文')
        result.append({'part_key':key,'caption':caption,'text':text})
    return result


def validate_reader(context, analysis, check_evidence):
    chapters = analysis.get('chapters')
    if not isinstance(chapters,list) or not chapters:
        raise ValueError('须提供chapters分析章节')
    keys = [c.get('key') for c in chapters if isinstance(c,dict)]
    if len(keys) != len(chapters) or len(set(keys)) != len(keys) or set(keys)-set(CHAPTERS):
        raise ValueError('章节无效或重复')
    has_text = any(p['available'] for p in context['parts'])
    has_title = bool(context['video']['title'].strip()) and context['video']['title'] != context['video']['video_id']
    required = {'data'}
    if has_title or has_text: required.add('topic')
    if has_title: required.add('title')
    if has_text: required.add('opening')
    if required-set(keys): raise ValueError('缺少数据、选题、标题或开头等必要章节')
    if not has_text and ('opening' in keys or 'structure' in keys):
        raise ValueError('没有文稿，不能分析开头或正文')
    if not has_title and 'title' in keys:
        raise ValueError('没有原标题，不能把作品ID当成标题分析')
    ranges = analysis.get('opening_ranges', [])
    if not isinstance(ranges,list): raise ValueError('opening_ranges须为列表')
    originals = opening_texts(context,analysis)
    if ('opening' in keys) != bool(originals):
        raise ValueError('开头分析须提供连续的开头原文范围')
    unknowns = analysis.get('unknowns', [])
    if not isinstance(unknowns,list): raise ValueError('unknowns须为列表')
    for item in unknowns: require_text(item,'unknowns条目')
    for chapter in chapters:
        key = chapter['key']; blocks = chapter.get('blocks')
        if not isinstance(blocks,list) or not blocks:
            raise ValueError('章节不能空置或只有占位说明')
        refs = []
        if key == 'comments' and (context['video']['platform'] != 'bilibili' or not context.get('comments')):
            raise ValueError('评论章只接受实际保存的B站评论正文')
        for block in blocks:
            if not isinstance(block,dict): raise ValueError('分析段落须为对象')
            kind = block.get('kind','analysis')
            if kind not in KINDS: raise ValueError('段落kind无效')
            if not any(block.get(k) for k in ('body','table','items')):
                raise ValueError('段落须有具体文字、表格或要点')
            for field in ('heading','body'):
                if field in block: require_text(block[field],field)
            evidence = block.get('evidence')
            if not isinstance(evidence,list) or not evidence:
                raise ValueError('每段分析须关联原文或实际数据')
            for ref in evidence: check_evidence(context,ref)
            refs.extend(evidence)
            if 'items' in block:
                if not isinstance(block['items'],list) or not block['items']:
                    raise ValueError('items须为非空列表')
                for item in block['items']: require_text(item,'要点')
            if 'table' in block:
                if key == 'data':
                    raise ValueError('数据章已有图表，不重复添加数据表')
                table = block['table']
                if not isinstance(table,dict) or not isinstance(table.get('columns'),list) or not table['columns']:
                    raise ValueError('表格须有columns')
                if not isinstance(table.get('rows'),list) or not table['rows']:
                    raise ValueError('表格须有rows')
                for cell in table['columns']: require_text(cell,'表头')
                for row in table['rows']:
                    if not isinstance(row,list) or len(row) != len(table['columns']):
                        raise ValueError('表格列数不一致')
                    for cell in row: require_text(cell,'表格单元格')
            if kind == 'hypothesis':
                alternatives = block.get('alternatives')
                if not isinstance(alternatives,list) or not alternatives:
                    raise ValueError('表现原因的假设须保留其他解释')
                for item in alternatives: require_text(item,'其他解释')
                require_text(block.get('verification'),'验证方法')
        if key in ('opening','structure') and not any(r['type']=='transcript' for r in refs):
            raise ValueError('开头和内容分析须有文稿证据')
        if key == 'title' and not any(r['type']=='metadata' and r.get('field')=='title' for r in refs):
            raise ValueError('标题分析须引用原标题')
        if key == 'comments' and not any(r['type']=='comment' for r in refs):
            raise ValueError('评论分析须引用真实评论')


def esc(value):
    return html.escape(str(value if value is not None else ''),quote=True)


def date(value):
    try:
        result = datetime.fromisoformat(value.replace('Z','+00:00'))
        return result.astimezone(timezone(timedelta(hours=8))).strftime('%Y-%m-%d %H:%M') if result.tzinfo else '未知'
    except (AttributeError,TypeError,ValueError):
        return '未知'


def ordered_chapters(analysis):
    chapters = {c['key']:c for c in analysis['chapters']}
    return [chapters[key] for key in CHAPTERS if key in chapters]


def block_html(block):
    heading = '<h3>'+esc(block['heading'])+'</h3>' if block.get('heading') else ''
    body = '<p><span class="type '+KINDS[block.get('kind','analysis')]+'">'+KINDS[block.get('kind','analysis')]+'</span>'+esc(block['body'])+'</p>' if block.get('body') else ''
    items = '<ul>'+''.join('<li>'+esc(item)+'</li>' for item in block['items'])+'</ul>' if block.get('items') else ''
    table = ''
    if block.get('table'):
        raw = block['table']
        head = ''.join('<th scope="col">'+esc(v)+'</th>' for v in raw['columns'])
        rows = ''.join('<tr>'+''.join('<td>'+esc(v)+'</td>' for v in row)+'</tr>' for row in raw['rows'])
        table = '<div class="table-wrap"><table><thead><tr>'+head+'</tr></thead><tbody>'+rows+'</tbody></table></div>'
    return heading+body+items+table


def source_html(context, analysis):
    refs, seen = [], set()
    for chapter in analysis['chapters']:
        for block in chapter['blocks']:
            for ref in block['evidence']:
                identity = json.dumps(ref,ensure_ascii=False,sort_keys=True)
                if identity in seen: continue
                seen.add(identity)
                if ref['type']=='metric': continue
                if ref['type']=='transcript':
                    label = ref['part_key']+' · '+(timestamp(ref['start'])+'—'+timestamp(ref['end']) if ref.get('start') is not None else '无时间戳')
                else:
                    label = '评论 '+str(ref['comment_id']) if ref['type']=='comment' else '标题或作者文案'
                refs.append('<details><summary>'+esc(label)+'</summary><blockquote>'+esc(ref['quote'])+'</blockquote></details>')
    scope = '<p>统计：'+date(context['video']['collected_at'])+'（北京时间）；'+esc(context['video']['snapshot_time_basis'])+'。</p>'
    scope += '<p>参照范围：'+esc(context['comparison']['scope'])+'。倍数按未舍入数据计算；中位数为0或有效样本不足时不计算倍数。</p>'
    if context.get('comments'):
        scope += f'<p>本地评论正文 {len(context["comments"])} 条（含已保存的回复）；采样状态：{esc(context.get("comments_status"))}。不代表全体观众。</p>'
    scope += '<ul>'+''.join('<li>'+esc(v)+'</li>' for v in analysis.get('unknowns',[]))+'</ul>'
    scope += '<p>缺少：'+'、'.join(esc(v) for v in context['missing_metrics'])+'。原因解释仍需验证；逐字稿未逐句人工听校。</p>'
    links = '<p><a href="原文证据.json">原文证据</a> · <a href="完整逐字稿.txt">完整逐字稿</a> · <a href="数据对照.csv">数据文件</a> · <a href="拆解数据.json">分析JSON</a></p>'
    return '<section id="sources" class="source-appendix"><details><summary>原文与数据来源</summary>'+scope+''.join(refs)+links+'</details></section>'


def reader_html(context, analysis):
    video = context['video']; rows = comparison_rows(context)
    introductions = opening_texts(context,analysis)
    nav, sections = [], []
    for i,chapter in enumerate(ordered_chapters(analysis),1):
        key = chapter['key']; label = CHAPTERS[key]
        nav.append(f'<a href="#{key}"><span>{i:02}</span>{label}</a>')
        lead = ''
        if key == 'data':
            controls = '<div class="chart-scale-switch" role="group" aria-label="坐标刻度"><button type="button" data-chart-scale="linear" aria-pressed="true">线性</button><button type="button" data-chart-scale="log" aria-pressed="false">对数</button></div>' if any(r['multiple'] is not None for r in rows) else ''
            caption = '播放量与互动率' if video['platform']=='bilibili' else '公开互动数量（约数及其计算结果均标“约”）'
            lead = '<figure class="chart-figure" data-performance-chart><div class="chart-toolbar"><figcaption>'+caption+'</figcaption>'+controls+'</div><div class="chart-scroll">'+chart_svg(rows)+'</div></figure>'
        if key == 'title':
            lead = '<div class="original-title"><span>原标题</span><blockquote><p>'+esc(video['title'])+'</p></blockquote></div>'
        if key == 'opening':
            lead = ''.join('<details class="opening-original"><summary>'+esc(row['caption'])+'</summary><div class="original-copy"><p>'+esc(row['text'])+'</p></div></details>' for row in introductions)
        sections.append(f'<section id="{key}"><h2><span>{i:02}</span>{label}</h2>'+lead+''.join(block_html(b) for b in chapter['blocks'])+'</section>')
    hashes = {name:hashlib.sha256((ASSETS/name).read_bytes()).hexdigest()[:12] for name in ('reader.css','chart-scale.js')}
    platform = 'B站' if video['platform']=='bilibili' else '抖音'
    url = ('https://www.bilibili.com/video/' if video['platform']=='bilibili' else 'https://www.douyin.com/video/')+video['video_id']
    duration = timestamp(video['duration_s']) if is_number(video['duration_s']) else '时长未知'
    coverage = '' if context['coverage']=='full_text' else ' · 部分文稿' if context['coverage']=='partial_text' else ' · 暂无逐字稿'
    legend = '<div class="legend"><span><b>[事实]</b> 原文或数据直接支持</span><span><b>[分析]</b> 根据内容作出的判断</span><span><b>[假设]</b> 还需要验证的原因解释</span><span><b>[建议]</b> 可以尝试的做法</span></div>'
    return f'''<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'self' file:; script-src 'self' file:; base-uri 'none'; object-src 'none'"><title>{esc(video['title'])} · 视频分析</title><link rel="stylesheet" href="report.css?v={hashes['reader.css']}"></head><body><div class="layout"><aside><a class="home" href="#top">单视频分析</a>{''.join(nav)}<a href="#sources">原文与数据来源</a></aside><main id="top"><header><div class="eyebrow">{platform} · 单视频拆解报告</div><h1>{esc(video['title'])}</h1><p class="meta">{esc(video['author'])} · {duration} · {esc(video['video_id'])}{coverage}</p>{legend}<div class="downloads"><a href="{url}" target="_blank" rel="noopener noreferrer">原视频 ↗</a><a href="详细拆解.txt">纯文字TXT</a></div></header>{''.join(sections)}{source_html(context,analysis)}</main></div><script src="chart-scale.js?v={hashes['chart-scale.js']}" defer></script></body></html>'''


def reader_text(context, analysis):
    video = context['video']
    lines = [video['title'], video['author']+' · '+video['video_id'], '']
    originals = opening_texts(context,analysis)
    for i,chapter in enumerate(ordered_chapters(analysis),1):
        key = chapter['key']
        lines += ['='*40,f'{i:02}  {CHAPTERS[key]}','='*40,'']
        if key == 'data':
            lines += ['指标｜本视频｜归档中位数｜相对倍数']
            for row in comparison_rows(context):
                ratio = ('约' if row.get('multiple_approximate') else '') + f'{row["multiple"]:.2f}倍' if row['multiple'] is not None else '不可计算'
                lines += ['｜'.join([row['label'],number(row['value'],row['key'],row.get('value_approximate',False)),number(row['median'],row['key'],row.get('median_approximate',False)),ratio])]
            lines += ['']
        if key == 'title': lines += ['原标题：'+video['title'],'']
        if key == 'opening':
            for original in originals: lines += [original['caption'],original['text'],'']
        for block in chapter['blocks']:
            if block.get('heading'): lines += [block['heading'],'']
            if block.get('body'): lines += ['['+KINDS[block.get('kind','analysis')]+'] '+block['body'],'']
            lines += ['• '+item for item in block.get('items',[])]
            if block.get('table'):
                lines += ['｜'.join(block['table']['columns'])]
                lines += ['｜'.join(row) for row in block['table']['rows']]
                lines += ['']
    lines += ['原文与数据来源','统计：'+date(video['collected_at'])+'（北京时间）',context['comparison']['scope']]
    lines += analysis.get('unknowns',[])
    return '\n'.join(lines)+'\n'
