"""Single-chart account comparison for the reader report; all geometry starts at zero."""
from html import escape
import math

from report_statistics import is_number

METRICS = {
    'bilibili': [('view','播放量'),('favorite_rate','收藏率'),('like_rate','点赞率'),
                 ('coin_rate','投币率'),('share_rate','分享率'),('reply_rate','评论率')],
    'douyin': [('like','点赞量'),('favorite','收藏量'),('reply','评论数'),('share','分享数')],
}


def number(value, key, approximate=False):
    if not is_number(value):
        return '—'
    result = f'{value:.2%}' if key.endswith('_rate') else f'{value:,.1f}'.removesuffix('.0')
    return ('约' if approximate else '') + result


def comparison_rows(context):
    rows = []
    benchmarks = context['comparison']['metrics']
    for key, label in METRICS[context['video']['platform']]:
        value = context['video']['metrics'].get(key)
        stats = benchmarks.get(key, {})
        count = stats.get('sample_count', 0)
        median = stats.get('median') if count >= 2 else None
        multiple = value / median if is_number(value) and is_number(median) and median > 0 else None
        status = ('missing_value' if not is_number(value) else 'insufficient_reference' if median is None
                  else 'zero_reference' if median == 0 else 'comparable')
        value_approximate = context['video'].get('metric_details', {}).get(key, {}).get('approximate') is True
        median_approximate = stats.get('median_approximate') is True
        rows.append({'key':key,'label':label,'value':value,'median':median,'multiple':multiple,
                     'value_approximate':value_approximate, 'median_approximate':median_approximate,
                     'multiple_approximate':value_approximate or median_approximate,
                     'sample_count':count,'status':status})
    return rows


def chart_svg(rows, scale='linear'):
    if scale not in ('linear','log'):
        raise ValueError('不支持的坐标刻度')
    left, width = 420, 450
    multiples = [r['multiple'] for r in rows if is_number(r['multiple'])]
    peak = max(1, max(multiples, default=0))
    maximum = max(2, 2**math.ceil(math.log2(peak))) if peak <= 8 else math.ceil(peak/10)*10
    reference = bool(multiples)
    def x(value):
        ratio = math.log1p(value)/math.log1p(maximum) if scale == 'log' else value/maximum
        return left + width*ratio
    ticks = [maximum*i/4 for i in range(5)]
    if scale == 'log':
        ticks, tick = [0], 1
        while tick < maximum*.72:
            ticks.append(tick); tick *= 2
        ticks.append(maximum)
    bottom = 94 + max(0,len(rows)-1)*62 + 28
    height = bottom + 60
    label = ('本视频 ÷ 中位数 · 线性刻度' if scale == 'linear' else '本视频 ÷ 中位数 · 对数刻度 log(1＋倍数)') if reference else '缺少有效账号参照，仅列已知数据'
    description = '；'.join(f'{r["label"]}：{number(r["value"],r["key"],r.get("value_approximate",False))}，中位数{number(r["median"],r["key"],r.get("median_approximate",False))}，'+(f'{r["multiple"]:.2f}倍' if r['multiple'] is not None else '倍数不可用') for r in rows)
    svg = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1000 {height}" role="img" aria-labelledby="performance-title performance-description" class="data-chart" data-scale="{scale}" data-x-origin="{left}" data-plot-width="{width}" data-max="{maximum}" data-reference-available="{str(reference).lower()}">',
           '<title id="performance-title">本视频与账号归档中位数对照</title>',
           '<desc id="performance-description">横线从0倍起画，1倍为账号中位数。'+escape(description)+'</desc>',
           '<g font-family="Microsoft YaHei, Segoe UI, sans-serif">',
           '<text x="10" y="34" font-size="12" fill="#617d8b">指标</text>',
           '<text x="173" y="34" text-anchor="middle" font-size="12" fill="#617d8b">本视频</text>',
           '<text x="289" y="34" text-anchor="middle" font-size="12" fill="#617d8b">归档中位数</text>',
           f'<text data-role="scale-label" x="645" y="18" text-anchor="middle" font-size="11" fill="#617d8b">{label}</text>',
           '<text x="943" y="34" text-anchor="middle" font-size="12" fill="#617d8b">相对倍数</text>',
           '<g data-role="axis-ticks">']
    if reference:
        for tick in ticks:
            position = x(tick)
            svg += [f'<line x1="{position:.3f}" x2="{position:.3f}" y1="72" y2="{bottom+4}" stroke="#e3eaed"/>',
                    f'<text x="{position:.3f}" y="{bottom+34}" text-anchor="middle" font-size="11" fill="#748c99">{tick:g}倍</text>']
    svg.append('</g>')
    if reference:
        svg += [f'<line data-role="median-baseline" x1="{x(1):.3f}" x2="{x(1):.3f}" y1="67" y2="{bottom+8}" stroke="#173947" stroke-width="2.5"/>',
                f'<text data-role="median-baseline-label" x="{x(1):.3f}" y="57" text-anchor="middle" font-size="12" font-weight="600" fill="#173947">1倍参考线</text>']
    for i,row in enumerate(rows):
        key, value, multiple = row['key'], row['value'], row['multiple']
        y = 94+i*62
        color = '#188779' if multiple is None or multiple >= 1 else '#bd773b'
        svg += [f'<line x1="0" x2="994" y1="{y+28}" y2="{y+28}" stroke="#edf2f3"/>',
                f'<text x="10" y="{y+5}" font-size="14" fill="#294857">{escape(row["label"])}</text>',
                f'<text x="173" y="{y+5}" text-anchor="middle" font-size="14" fill="#294857">{number(value,key,row.get("value_approximate",False))}</text>',
                f'<text x="289" y="{y+5}" text-anchor="middle" font-size="13" fill="#748c99">{number(row["median"],key,row.get("median_approximate",False))}</text>']
        if multiple is not None:
            position = x(multiple)
            svg += [f'<line data-role="metric-line" data-key="{key}" data-value="{multiple!r}" x1="{left}" x2="{position:.3f}" y1="{y}" y2="{y}" stroke="{color}" stroke-width="6"/>',
                    f'<circle data-key="{key}" data-series="multiple" data-value="{multiple!r}" data-current="{value!r}" data-median="{row["median"]!r}" cx="{position:.3f}" cy="{y}" r="6" fill="{color}" stroke="#fff" stroke-width="2"><title>{escape(row["label"])}：{multiple:.2f}倍</title></circle>']
        ratio = ('约' if row.get('multiple_approximate') else '') + f'{multiple:.2f}倍' if multiple is not None else '基准为0' if row['status']=='zero_reference' else '—'
        svg.append(f'<text x="943" y="{y+5}" text-anchor="middle" font-size="15" font-weight="600" fill="{color}">{ratio}</text>')
    return ''.join(svg) + '</g></svg>'
