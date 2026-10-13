"""Real browser on synthetic HTML tests date provenance and persistent evidence IDs."""
import json
from unittest.mock import patch
from fastapi.testclient import TestClient
import server as gpu_server
import tempfile
import unittest
from pathlib import Path

import _paths  # noqa: F401
import facebook
import evidence_ids as ids
import account_risk
import account_llm
import prepare_prompt_review as review
from playwright.sync_api import sync_playwright

HTML = '''<main role="main">
<article role="article" aria-label="Photo post with 2 Comments"><a href="https://www.facebook.com/person/posts/101"><time datetime="2026-10-13T02:03:04+13:00">13 October 2026</time></a><p dir="auto">POST_ISO</p><img width="80" height="80" alt="fixture image" src="data:image/png;base64,aQ==">
<div aria-label="Comment"><a href="https://www.facebook.com/person/posts/101?comment_id=1" aria-label="2026年10月12日">2天</a><p dir="auto">COMMENT_OWN</p></div></article>
<article role="article"><a href="https://www.facebook.com/person/posts/102" title="2025年2月23日">23 February</a><p dir="auto">POST_TITLE</p></article>
<article role="article"><a href="https://www.facebook.com/person/posts/103" aria-label="2024年3月4日">March 4</a><p dir="auto">POST_ARIA</p></article>
<article role="article"><a href="https://www.facebook.com/person/posts/104">2023年4月5日</a><p dir="auto">POST_LINK</p></article>
<article role="article"><a href="https://www.facebook.com/person/posts/105">3小时前</a><p dir="auto">POST_RELATIVE</p></article>
<article role="article"><abbr data-utime="1690000000">旧时间</abbr><p dir="auto">POST_EPOCH</p></article>
<article role="article"><p dir="auto">POST_EVENT: <a href="https://www.facebook.com/events/42" title="2020年5月6日">2020年5月6日</a> was an event, not the posting date.</p></article>
<article role="article"><p dir="auto">POST_ABSENT</p><time style="display:none" datetime="2000-01-01">hidden</time></article>
<div aria-posinset="1"><a title="1990年5月6日" href="https://www.facebook.com/school">School</a><p dir="auto">PROFILE_EVENT</p></div></main>'''


class BrowserTimeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.playwright=sync_playwright().start();cls.browser=cls.playwright.chromium.launch(channel='msedge',headless=True)
        page=cls.browser.new_page(viewport={'width':1200,'height':2600});page.set_content(HTML)
        cls.data=page.evaluate(facebook.EXTRACT_SCRIPT);page.close()

    @classmethod
    def tearDownClass(cls):cls.browser.close();cls.playwright.stop()

    def item(self,start):return next(item for item in self.data['text'] if item['text'].startswith(start))

    def test_datetime_and_post_media_share_time_but_comment_is_separate(self):
        post=self.item('POST_ISO');comment=self.item('COMMENT_OWN');image=self.data['media'][0]
        self.assertEqual(post['published_at'],'2026-10-13T02:03:04+13:00')
        self.assertEqual(post['context'],'post')
        self.assertEqual(post['date'],image['date'])
        self.assertEqual(post['post_url'],'https://www.facebook.com/person/posts/101')
        self.assertEqual(comment['date'],'2026年10月12日')
        self.assertEqual(comment['context'],'comment')
        self.assertIsNone(comment['published_at'])

    def test_anchor_title_aria_visible_label_and_epoch_are_collected(self):
        for start,expected,source in [('POST_TITLE','2025年2月23日','title'),('POST_ARIA','2024年3月4日','aria-label'),('POST_LINK','2023年4月5日','visible_time_link')]:
            item=self.item(start);self.assertEqual(item['date'],expected);self.assertEqual(item['time_source'],source)
        self.assertEqual(self.item('POST_EPOCH')['published_at'],'2023-07-22T04:26:40.000Z')

    def test_relative_missing_hidden_and_body_event_dates_are_not_guessed(self):
        relative=self.item('POST_RELATIVE');self.assertEqual(relative['date'],'3小时前');self.assertIsNone(relative['published_at'])
        self.assertIsNone(self.item('POST_ABSENT')['date'])
        self.assertIsNone(self.item('POST_EVENT')['date'])
        self.assertIsNone(self.item('PROFILE_EVENT')['date'])
        self.assertEqual(self.item('PROFILE_EVENT')['context'],'profile_or_page')


class EvidenceTests(unittest.TestCase):
    def test_uuid_stability_scope_uniqueness_and_legacy_refs(self):
        first=ids.new_id('E');second=ids.new_id('E');self.assertNotEqual(first,second);self.assertTrue(ids.is_global(first,'E'))
        self.assertEqual(ids.imported_id('job-a','E','E18'),ids.imported_id('job-a','E','E18'))
        self.assertNotEqual(ids.imported_id('job-a','E','E18'),ids.imported_id('job-b','E','E18'))
        prose=account_llm.prose_draft('正文 ['+first+'] [E2]')
        self.assertIn(first,prose);self.assertIn('E2',prose)

    def test_rules_and_bridge_preserve_global_id_and_time_metadata(self):
        identifier=ids.new_id('E');raw={'text':[{'id':identifier,'text':'个人记录与生活分享','date':'2025年2月23日','time_source':'aria-label','source_url':'https://example.invalid/post'}]}
        evidence=account_risk.collect_evidence(raw)
        self.assertEqual(evidence[0]['id'],identifier)
        fact=account_risk.source_fact(evidence[0]);self.assertEqual(fact['date'],'2025年2月23日');self.assertEqual(fact['time_source'],'aria-label')
        report={'account_purpose':{'label':'私人账号'},'narrative':['classification','正文 ['+identifier+']'],'narrative_en':['classification','Body ['+identifier+']'],'source_facts':[fact]}
        material=account_llm.prepare_material(report);self.assertIn(identifier,material['evidence_ids']);self.assertEqual(material['facts'][0]['date'],fact['date'])

    def test_gpu_api_accepts_global_ids_and_forwards_nullable_time_metadata(self):
        identifier=ids.new_id('E');fact={'id':identifier,'text':'Source fact','date':'2025年2月23日','published_at':None,'time_source':'aria-label','captured_at':'2026-10-13T00:00:00+00:00','reposted':False}
        body={'draft':['Source ['+identifier+']'],'evidence_ids':[identifier],'facts':[fact]}
        with TestClient(gpu_server.app) as client,patch.object(gpu_server.sys,'platform','linux'),patch.object(gpu_server.local_account_model,'ready',return_value=True),patch.object(gpu_server,'jobs',{}),patch.object(gpu_server,'account_busy',False),patch.object(gpu_server.local_account_model,'generate',return_value={'model':'explicit-test-double','paragraphs':{},'elapsed_seconds':0}) as generate:
            result=client.post('/account-analysis',json=body)
            self.assertEqual(result.status_code,200,result.text)
            self.assertEqual(generate.call_args.kwargs['facts'],[fact])
            invalid={**body,'facts':[{**fact,'unsupported_field':'no'}]}
            self.assertEqual(client.post('/account-analysis',json=invalid).status_code,422)
            invalid={**body,'evidence_ids':['E_invalid']}
            self.assertEqual(client.post('/account-analysis',json=invalid).status_code,422)
            self.assertEqual(generate.call_count,1)
            legacy={'draft':['Legacy [E1]'],'evidence_ids':['E1'],'facts':[{'id':'E1','text':'Legacy source'}]}
            self.assertEqual(client.post('/account-analysis',json=legacy).status_code,200)
            self.assertEqual(generate.call_count,2)

    def test_same_text_on_distinct_posts_is_not_deduplicated(self):
        evidence=account_risk.collect_evidence({'text':[{'text':'Same original text','source_url':'https://example.invalid/a','date':'2020-01-01'}, {'text':'Same original text','source_url':'https://example.invalid/b','date':'2020-01-02'}]})
        self.assertEqual(len(evidence),2)

    def test_caption_header_date_is_preserved_and_event_date_is_not_used(self):
        metadata=review.caption_time({'caption':'Author 2025年2月23日 · The event was on 2013年12月10日','source_url':'https://example.invalid/photo'})
        self.assertEqual(metadata['date'],'2025年2月23日');self.assertEqual(metadata['time_source'],'caption_header')
        self.assertEqual(review.caption_time({'caption':'The event was on 2013年12月10日'}),{})
        self.assertEqual(review.caption_time({'caption':'Author · The event was on 2013年12月10日'}),{})
        self.assertEqual(review.caption_time({'caption':'Author 2025年2月23日 · A comment', 'time_scope':'comment'}),{})

    def test_missing_comment_time_is_not_filled_from_parent_post_caption(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);source=root/'result.json';body='A long original comment that must keep its own unknown timestamp.'
            source.write_text(json.dumps({'text':[{'text':body,'context':'comment'}], 'media':[{'kind':'image','status':'link_only','caption':'Author 2025年2月23日 · '+body}]}),encoding='utf-8')
            draft=json.loads((review.prepare(source,root/'drafts')/'draft.json').read_text(encoding='utf-8'))
            self.assertFalse(draft['review']['facts'][0].get('date'))

    def test_preparation_keeps_global_ids_across_reload_and_records_legacy_mapping(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);source=root/'result.json';identifier=ids.new_id('E')
            source.write_text(json.dumps({'collection_id':'same-job','text':[{'id':identifier,'text':'New captured fact','date':'2025年2月23日'}, {'text':'Old imported fact'}], 'media':[]}),encoding='utf-8')
            first=json.loads((review.prepare(source,root/'drafts')/'draft.json').read_text(encoding='utf-8'))
            second=json.loads((review.prepare(source,root/'drafts')/'draft.json').read_text(encoding='utf-8'))
            self.assertEqual(first['review']['facts'],second['review']['facts']);self.assertEqual(first['review']['facts'][0]['id'],identifier)
            old=first['review']['facts'][1];self.assertTrue(ids.is_global(old['id'],'E'));self.assertEqual(old['legacy_id'],'E2')


if __name__=='__main__':unittest.main()
