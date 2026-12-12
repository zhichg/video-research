"""Current reader format: evidence, unavailable data, source scope and rendering invariants."""
import copy
import hashlib
import json
from html.parser import HTMLParser
from pathlib import Path
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from breakdown_chart import comparison_rows, chart_svg
from breakdown_data import build_context, load, summary_row
from breakdown_reader import opening_texts
from video_breakdown import prepare, render, validate


class BreakdownTests(unittest.TestCase):
    def test_douyin_rounded_counts_keep_precision_and_exact_zero(self):
        raw = {'platform':'douyin','id':'1222222222222222222','author':{'name':'作者','id':'11111111111'},
               'statistics':{'like':None,'favorite':0,'reply':None,'share':None},
               'statistics_display':{'like':'89.3万','favorite':'2.0万','share':'0'},
               'statistics_estimate':{'like':893000,'favorite':20000},
               'statistics_is_approximate':{'like':True,'favorite':True}}
        row = summary_row(raw)
        self.assertEqual(row['metrics'],{'like':893000,'favorite':0,'reply':None,'share':0})
        self.assertTrue(row['metric_details']['like']['approximate'])
        self.assertFalse(row['metric_details']['favorite']['approximate'])
        self.assertEqual(row['metric_details']['like']['raw_display'],'89.3万')
        for folder,vid,like in [(self.folder,'1222222222222222222',None),(self.peer,'1333333333333333333',10000)]:
            self.save(folder/'metadata.json',{**raw,'id':vid,'statistics':{'like':like}})
        c = build_context('1222222222222222222',root=self.root)
        result = comparison_rows(c)[0]
        self.assertEqual(result['value'],893000)
        self.assertEqual(result['median'],451500)
        self.assertTrue(result['value_approximate'])
        self.assertTrue(result['median_approximate'])
        self.assertIn('约893,000',chart_svg([result]))

    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        self.base=Path(self.temp.name);self.root=self.base/'library';self.output=self.base/'output'
        self.folder=self.root/'videos/bilibili_BV1234567890_p1'
        self.peer=self.root/'videos/bilibili_BV0987654321_p1'
        self.meta={'platform':'bilibili','id':'BV1234567890','page':1,'title':'测试标题',
                   'author':{'name':'作者','mid':1},'published_at':'2026-10-01T00:00:00Z',
                   'collected_at':'2026-12-01T00:00:00Z','duration_s':10,
                   'statistics':{'view':100,'like':5,'favorite':0,'reply':None,'coin':1,'share':2}}
        self.save(self.folder/'metadata.json',self.meta)
        self.save(self.folder/'transcript.json',{'source':'test','segments':[
            {'start':0,'end':2,'text':'这是一句开头原文。'}, {'start':3,'end':5,'text':'这里是最后一句。'}]})
        self.save(self.peer/'metadata.json',{**self.meta,'id':'BV0987654321','statistics':{'view':200,'like':10,'favorite':0,'coin':1,'share':4}})

    def tearDown(self):self.temp.cleanup()

    def save(self,path,value):
        path.parent.mkdir(parents=True,exist_ok=True)
        path.write_text(json.dumps(value,ensure_ascii=False),encoding='utf-8')

    def prepared(self):return prepare(self.output,'BV1234567890',root=self.root)

    def analysis(self,c,sha):
        ref={'type':'metadata','field':'title','quote':c['video']['title']}
        data={'video_id':c['video']['video_id'],'context_sha256':sha,
              'read_parts':[p['key'] for p in c['parts'] if p['available']], 'opening_ranges':[],
              'chapters':[{'key':key,'blocks':[{'body':'具体分析。','evidence':[copy.deepcopy(ref)]}]}
                          for key in ('data','topic','title')], 'unknowns':['缺少真实留存。']}
        if c['parts'][0]['available']:
            p=c['parts'][0]
            if p['segments']:
                segment=p['segments'][0]
                data['opening_ranges']=[{'part_key':p['key'],'start':0,'end':segment['end']}]
                textref={'type':'transcript','part_key':p['key'],'start':segment['start'],'end':segment['end'],'quote':segment['text']}
            else:
                data['opening_ranges']=[{'part_key':p['key'],'end_char':len(p['text'])}]
                textref={'type':'transcript','part_key':p['key'],'quote':p['text']}
            data['chapters'].append({'key':'opening','blocks':[{'table':{'columns':['原句','作用'],'rows':[[textref['quote'],'提出具体问题']]},'evidence':[textref]}]})
        return data

    def render_analysis(self,c,sha,a=None):
        self.save(self.base/'analysis.json',a or self.analysis(c,sha))
        render(self.output/'原文证据.json',self.base/'analysis.json',self.output)
        return (self.output/'index.html').read_text(encoding='utf-8')

    def test_report_single_chart_title_above_and_opening_folded(self):
        before={p:hashlib.sha256(p.read_bytes()).hexdigest() for p in self.root.rglob('*') if p.is_file()}
        c,sha=self.prepared();page=self.render_analysis(c,sha)
        self.assertEqual(page.count('<svg '),1)
        title_section=page.split('<section id="title">')[1].split('</section>')[0]
        self.assertLess(title_section.index('original-title'),title_section.index('具体分析。'))
        class Inspector(HTMLParser):
            def __init__(self):super().__init__();self.opening=[];self.scripts=[]
            def handle_starttag(self,t,attrs):
                d=dict(attrs)
                if t=='details' and d.get('class')=='opening-original':self.opening.append(d)
                if t=='script':self.scripts.append(d)
        parsed=Inspector();parsed.feed(page)
        self.assertEqual(len(parsed.opening),1);self.assertNotIn('open',parsed.opening[0])
        self.assertEqual(len(parsed.scripts),1)
        for name in ['详细拆解.txt','详细拆解.md','数据对照.csv','数据对照.json','chart-scale.js','charts/performance.svg']:
            self.assertTrue((self.output/name).is_file(),name)
        self.assertEqual(before,{p:hashlib.sha256(p.read_bytes()).hexdigest() for p in before})
        self.assertNotIn('展开数据明细',page)
        self.assertNotIn('id="comments"',page)

    def test_source_identity_quotes_and_range_validation(self):
        c,sha=self.prepared()
        for field,value in [('video_id','BV0000000000'),('context_sha256','stale'),('read_parts',[])]:
            a=self.analysis(c,sha);a[field]=value
            with self.assertRaises(ValueError):validate(c,a,sha)
        a=self.analysis(c,sha);a['chapters'][-1]['blocks'][0]['evidence'][0]['quote']='未说过的话'
        with self.assertRaisesRegex(ValueError,'引文不在'):validate(c,a,sha)
        a=self.analysis(c,sha);a['chapters'][-1]['blocks'][0]['evidence'][0].update(start=3,end=5)
        with self.assertRaisesRegex(ValueError,'引文不在'):validate(c,a,sha)
        a=self.analysis(c,sha);a['chapters'][0]['blocks'][0]['evidence']=[{'type':'metric','key':'ctr'}]
        with self.assertRaisesRegex(ValueError,'指标缺失'):validate(c,a,sha)

    def test_opening_is_prefix_and_cannot_cut_timed_sentence(self):
        c,sha=self.prepared();a=self.analysis(c,sha)
        a['opening_ranges'][0]['end']=5
        self.assertEqual(opening_texts(c,a)[0]['text'],'这是一句开头原文。这里是最后一句。')
        a['opening_ranges'][0]['start']=1
        with self.assertRaisesRegex(ValueError,'从0开始'):validate(c,a,sha)
        a=self.analysis(c,sha);a['opening_ranges'][0]['end']=1.5
        with self.assertRaisesRegex(ValueError,'截断原句'):validate(c,a,sha)

    def test_missing_and_plain_text_degrade_without_fake_timestamps(self):
        (self.folder/'transcript.json').unlink()
        c,sha=self.prepared();page=self.render_analysis(c,sha)
        self.assertIn('暂无逐字稿',page);self.assertNotIn('id="opening"',page)
        (self.folder/'transcript.txt').write_text('开头原文。后面正文。',encoding='utf-8')
        c,sha=self.prepared();a=self.analysis(c,sha)
        a['opening_ranges'][0]['end_char']=len('开头原文。')
        validate(c,a,sha)
        self.assertEqual(opening_texts(c,a)[0]['text'],'开头原文。')
        a['opening_ranges'][0]['end']=5
        with self.assertRaisesRegex(ValueError,'时间戳'):validate(c,a,sha)

    def test_refresh_invalidates_only_owned_generated_outputs(self):
        c,sha=self.prepared();self.render_analysis(c,sha)
        self.save(self.output/'analysis.input.json',self.analysis(c,sha))
        (self.output/'charts/keep.svg').write_text('user file',encoding='utf-8')
        (self.output/'notes.txt').write_text('user notes',encoding='utf-8')
        self.save(self.folder/'metadata.json',{**self.meta,'statistics':{'view':120}})
        self.prepared()
        for name in ['index.html','详细拆解.txt','详细拆解.md','数据对照.csv','数据对照.json','charts/performance.svg']:
            self.assertFalse((self.output/name).exists(),name)
        self.assertTrue((self.output/'analysis.input.json').exists())
        self.assertTrue((self.output/'charts/keep.svg').exists())
        self.assertTrue((self.output/'notes.txt').exists())

    def test_unavailable_median_and_zero_are_not_fake_multiples(self):
        c,sha=self.prepared();rows={r['key']:r for r in comparison_rows(c)}
        self.assertEqual(rows['favorite_rate']['value'],0)
        self.assertEqual(rows['favorite_rate']['status'],'zero_reference')
        self.assertIsNone(rows['favorite_rate']['multiple'])
        self.assertIsNone(rows['reply_rate']['value'])
        (self.peer/'metadata.json').unlink()
        c,sha=self.prepared();rows=comparison_rows(c)
        self.assertTrue(all(row['multiple'] is None for row in rows))
        page=self.render_analysis(c,sha)
        self.assertNotIn('data-chart-scale=',page)
        self.assertIn('data-reference-available="false"',page)
        self.assertNotIn('data-role="median-baseline"',page)

    def test_chart_both_modes_start_at_zero_and_keep_values(self):
        c,sha=self.prepared();rows=comparison_rows(c)
        rows[0]['value']=0;rows[0]['multiple']=0
        for scale in ('linear','log'):
            root=ET.fromstring(chart_svg(rows,scale))
            origin=float(root.attrib['data-x-origin'])
            lines=[node for node in root.iter() if node.attrib.get('data-role')=='metric-line']
            self.assertTrue(all(float(line.attrib['x1'])==origin for line in lines))
            zero=next(line for line in lines if line.attrib['data-key']=='view')
            self.assertEqual(float(zero.attrib['x2']),origin)
            self.assertTrue(any(node.text=='0倍' for node in root.iter()))

    def test_current_schema_hypotheses_and_html_escaping(self):
        c,sha=self.prepared();a=self.analysis(c,sha)
        a['chapters'][1]['blocks'][0]['kind']='hypothesis'
        with self.assertRaisesRegex(ValueError,'其他解释'):validate(c,a,sha)
        block=a['chapters'][1]['blocks'][0]
        block.update(alternatives=['也可能与初始分发有关。'],verification='查看曝光与同类作品。',body='<script>alert(1)</script>')
        page=self.render_analysis(c,sha,a)
        self.assertNotIn('<script>alert',page);self.assertIn('&lt;script&gt;',page)
        self.assertNotIn('也可能与初始分发有关。',page)
        a=self.analysis(c,sha);a['chapters'][2]['blocks'][0]['table']={'columns':['A','B'],'rows':[['only one']]}
        with self.assertRaisesRegex(ValueError,'列数不一致'):validate(c,a,sha)
        a=self.analysis(c,sha);a['chapters'].append({'key':'conclusion','blocks':[]})
        with self.assertRaisesRegex(ValueError,'章节无效'):validate(c,a,sha)

    def test_bilibili_comment_quotes_only_real_samples(self):
        self.save(self.folder/'comments.json',[{'id':'c1','text':'实际问题','like_count':0}])
        c,sha=self.prepared();a=self.analysis(c,sha)
        block={'body':'这位观众问了具体问题。','evidence':[{'type':'comment','comment_id':'c1','quote':'实际问题'}]}
        a['chapters'].append({'key':'comments','blocks':[block]});validate(c,a,sha)
        block['evidence'][0]['quote']='伪造问题'
        with self.assertRaisesRegex(ValueError,'评论引文'):validate(c,a,sha)

    def test_douyin_counts_no_play_rates_or_comments(self):
        source=self.base/'dy.json'
        rows=[]
        for index,vid,like in [(1,'1444444444444444444',76),(2,'1555555555555555555',1000)]:
            rows.append({'id':vid,'index':index,'platform':'douyin','author':'同一账号','author_id':'a1','title':'抖音标题',
                         'like':like,'favorite':30,'reply':3,'share':18,'view':0})
        self.save(source,{'records':rows})
        c,sha=prepare(self.output,'#01',report=source)
        self.assertNotIn('view',c['video']['metrics'])
        self.assertFalse(any(k.endswith('_rate') for k in c['video']['metrics']))
        page=self.render_analysis(c,sha)
        self.assertEqual(len(comparison_rows(c)),4)
        self.assertNotIn('收藏率',page);self.assertNotIn('id="comments"',page)
        a=self.analysis(c,sha);a['chapters'].append({'key':'comments','blocks':[{'body':'不能有此模块','evidence':[{'type':'metadata','field':'title','quote':'抖音标题'}]}]})
        with self.assertRaisesRegex(ValueError,'评论章'):validate(c,a,sha)

    def test_latest_whole_multip_snapshot_and_account_scope(self):
        second=self.root/'videos/bilibili_BV1234567890_p2'
        self.save(second/'metadata.json',{**self.meta,'page':2,'collected_at':'2026-12-02T00:00:00Z','statistics':{'view':150}})
        self.save(self.peer/'metadata.json',{**self.meta,'id':'BV0987654321','author':{'name':'另一账号','mid':2},'statistics':{'view':999999}})
        c,_=self.prepared()
        self.assertEqual(c['video']['metrics']['view'],150)
        self.assertIsNone(c['video']['metrics']['like'])
        self.assertEqual(c['comparison']['video_count'],1)
        self.save(self.root/'manifest.json',{'items':{}})
        with self.assertRaises(ValueError):build_context('BV1234567890',root=self.root)

    def test_nonempty_unowned_output_is_refused(self):
        self.output.mkdir();(self.output/'index.html').write_text('user file',encoding='utf-8')
        with self.assertRaisesRegex(ValueError,'输出目录非空'):self.prepared()
        self.assertEqual((self.output/'index.html').read_text(encoding='utf-8'),'user file')

    def test_missing_title_is_not_analyzed_as_video_id(self):
        self.save(self.folder/'metadata.json',{**self.meta,'title':None})
        c,sha=self.prepared();a=self.analysis(c,sha)
        with self.assertRaisesRegex(ValueError,'没有原标题'):validate(c,a,sha)
        a['chapters']=[chapter for chapter in a['chapters'] if chapter['key']!='title']
        for chapter in a['chapters'][:2]:
            chapter['blocks'][0]['evidence']=[{'type':'metric','key':'view'}]
        validate(c,a,sha)
        page=self.render_analysis(c,sha,a)
        self.assertNotIn('id="title"',page)


if __name__=='__main__':unittest.main()
