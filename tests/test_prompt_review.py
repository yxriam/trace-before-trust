"""Preparation and review tests use synthetic data, no model calls."""
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

import _paths  # noqa: F401
import prepare_prompt_review as review
import prompts
import prompt_lab as lab


class ReviewTests(unittest.TestCase):
    def test_all_source_facts_and_media_are_preserved_without_analysis_as_fact(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            data = b'synthetic image bytes'
            (root / 'image.jpg').write_bytes(data)
            raw = {'title': 'Synthetic', 'text': [{'text': 'Visible fact', 'date': '2020-01-01', 'source_url': 'https://example.invalid/post'}],
                   'media': [{'kind': 'image', 'filename': 'image.jpg', 'sha256': hashlib.sha256(data).hexdigest()}], 'analysis': {'fiction': 'not source'}}
            source = root / 'result.json'
            source.write_text(json.dumps(raw), encoding='utf-8')
            folder = review.prepare(source, root / 'drafts', 'Safe warning reference')
            draft = json.loads((folder / 'draft.json').read_text(encoding='utf-8'))
            self.assertEqual((folder / 'source-result.json').read_bytes(), source.read_bytes())
            self.assertEqual(draft['review']['raw_text'], raw['text'])
            self.assertEqual(len(draft['suite']['cases']), 2)
            self.assertEqual(draft['review']['facts'][0]['date'], '2020-01-01')
            self.assertNotIn('fiction', draft['suite']['cases'][0]['input'])
            self.assertIn('original_data_uri', draft['review']['media'][0])
            self.assertNotIn('prompts', draft['suite'])
            self.assertNotIn('Safe warning reference', prompts.lab_config()['system'])
            self.assertEqual(lab.validate_suite(prompts.review_defaults(draft)['suite'])['cases'][1]['media'][0]['sha256'], hashlib.sha256(data).hexdigest())

    def test_missing_assets_are_explicit(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / 'result.json'
            source.write_text(json.dumps({'text': [{'text': 'Unchanged'}], 'media': [{'kind': 'image', 'filename': 'absent.jpg'}, {'kind': 'image', 'status': 'link_only'}]}), encoding='utf-8')
            draft = json.loads((review.prepare(source, root / 'drafts') / 'draft.json').read_text(encoding='utf-8'))
            self.assertFalse(draft['review']['media'][0]['available'])
            self.assertFalse(draft['review']['media'][1]['available'])
            self.assertEqual(len(draft['suite']['cases']), 1)

    def test_hash_mismatch_does_not_package_false_integrity(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / 'image.jpg').write_bytes(b'image')
            source = root / 'result.json'
            source.write_text(json.dumps({'media': [{'kind': 'image', 'filename': 'image.jpg', 'sha256': 'wrong'}]}), encoding='utf-8')
            with self.assertRaisesRegex(ValueError, '哈希'):
                review.prepare(source, root / 'drafts')

    def test_cleaning_removes_only_controls_and_preserves_actual_content(self):
        facts, excluded = review.clean_facts([
            {'text': '添加好友', 'source_url': 'https://example.invalid/a'},
            {'text': 'School of Example', 'date': '2020-01-01', 'source_url': 'https://example.invalid/a'},
            {'text': 'My post explains why I chose the About title.', 'source_url': 'https://example.invalid/a'},
            {'text': '查看翻译', 'source_url': 'https://example.invalid/a'},
            {'text': '关于', 'context': 'post', 'source_url': 'https://example.invalid/post'},
            {'text': 'Useful biography\n照片 查看所有照片\nAnother original sentence.', 'source_url': 'https://example.invalid/a'},
        ])
        self.assertEqual([v['id'] for v in facts], ['E2', 'E3', 'E5', 'E6'])
        self.assertEqual(facts[0]['date'], '2020-01-01')
        self.assertEqual(facts[-1]['text'], 'Useful biography\nAnother original sentence.')
        self.assertEqual(facts[2]['text'], '关于')
        self.assertEqual({v['id'] for v in excluded}, {'E1', 'E4', 'E6'})

    def test_identical_text_on_different_sources_or_dates_is_not_discarded(self):
        facts, excluded = review.clean_facts([
            {'text': 'Original fact', 'source_url': 'https://example.invalid/a', 'date': '2020-01-01'},
            {'text': 'Original fact', 'source_url': 'https://example.invalid/a', 'date': '2020-01-02'},
            {'text': 'Original fact', 'source_url': 'https://example.invalid/b', 'date': '2020-01-01'},
            {'text': 'Original fact', 'source_url': 'https://example.invalid/a', 'date': '2020-01-01'},
        ])
        self.assertEqual(len(facts), 3)
        self.assertEqual(excluded[0]['id'], 'E4')

    def test_each_batch_can_only_cite_its_clean_text_and_actual_media(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / 'a.jpg').write_bytes(b'Synthetic A')
            (root / 'b.jpg').write_bytes(b'Synthetic B')
            source = root / 'result.json'
            data = {'text': [{'text': '好友'}, {'text': 'Actual collected biography'}], 'body_text': 'UNWANTED WHOLE PAGE',
                    'analysis': {'text': 'PREVIOUS INFERENCE'}, 'media': [{'kind': 'image', 'filename': 'a.jpg', 'status': 'downloaded'},
                     {'kind': 'image', 'filename': 'b.jpg', 'status': 'downloaded'}, {'kind': 'video', 'status': 'link_only', 'source_url': 'https://example.invalid/video'}]}
            source.write_text(json.dumps(data), encoding='utf-8')
            draft = json.loads((review.prepare(source, root / 'drafts') / 'draft.json').read_text(encoding='utf-8'))
            self.assertEqual(len(draft['suite']['cases']), 2)
            for case in draft['suite']['cases']:
                material = json.loads(case['input'])
                self.assertNotIn('UNWANTED WHOLE PAGE', case['input'])
                self.assertNotIn('PREVIOUS INFERENCE', case['input'])
                self.assertNotIn('M3', material['allowed_evidence_ids'])
                self.assertEqual([v['legacy_id'] for v in material['facts']], ['E2'])
            first = json.loads(draft['suite']['cases'][0]['input'])
            self.assertEqual(first['allowed_evidence_ids'], [draft['review']['facts'][0]['id']])
            self.assertEqual(first['media_manifest'], [])
            self.assertEqual(json.loads(draft['suite']['cases'][1]['input'])['allowed_evidence_ids'], [draft['review']['facts'][0]['id']] + [m['evidence_id'] for m in draft['review']['media'][:2]])
            self.assertEqual(len(draft['suite']['cases'][1]['media']), 2)
            self.assertEqual(draft['suite']['cases'][1]['select_images'], 6)
            self.assertEqual(draft['review']['summary']['pending_media'], 1)

    def test_post_controls_removed_but_translation_and_truncated_text_retained(self):
        facts, excluded = review.clean_facts([
            {'text': '查看翻译', 'context': 'post'},
            {'text': 'Happy new year · 查看原文 · 给翻译评分', 'context': 'post'},
            {'text': '· 查看原文 · 给翻译评分', 'context': 'post'},
            {'text': 'Hi friend… 展开', 'context': 'comment'},
            {'text': '16年', 'context': 'comment'},
            {'text': '2000年', 'context': 'post'},
            {'text': '1 位共同好友', 'context': 'profile_or_page'},
        ])
        self.assertEqual([v['text'] for v in facts], ['Happy new year', 'Hi friend…', '2000年'])
        self.assertTrue(facts[0]['visible_translation'])
        self.assertTrue(excluded)

    def test_parent_and_child_duplicate_nodes_merge_without_changing_original_text(self):
        whole = 'First complete sentence with original words. Second complete sentence with original words.'
        facts, excluded = review.clean_facts([
            {'text': whole, 'context': 'post', 'source_url': 'https://example.invalid/post'},
            {'text': 'First complete sentence with original words.', 'context': 'post', 'source_url': 'https://example.invalid/post'},
            {'text': 'Second complete sentence with original words.', 'context': 'post', 'source_url': 'https://example.invalid/post'},
        ])
        self.assertEqual(len(facts), 1)
        self.assertEqual(facts[0]['text'], whole)
        self.assertEqual(facts[0]['merged_evidence_ids'], ['E2', 'E3'])
        self.assertEqual({v['retained_id'] for v in excluded}, {'E1'})

    def test_visible_time_label_is_metadata_not_discarded_or_dated_by_guess(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / 'result.json'
            source.write_text(json.dumps({'text': [{'text': 'Original content', 'context': 'post'}, {'text': '16年', 'context': 'comment', 'source_url': 'https://example.invalid/comment'}], 'media': []}), encoding='utf-8')
            draft = json.loads((review.prepare(source, root / 'drafts') / 'draft.json').read_text(encoding='utf-8'))
            material = json.loads(draft['suite']['cases'][0]['input'])
            self.assertEqual([v['text'] for v in material['facts']], ['Original content'])
            self.assertEqual(material['time_observations'][0]['label'], '16年')
            self.assertIsNone(material['time_observations'][0]['absolute_date'])
            self.assertIn(material['time_observations'][0]['id'], material['allowed_evidence_ids'])
            self.assertEqual(material['time_observations'][0]['legacy_id'], 'E2')

    def test_other_profile_card_name_does_not_become_subject_biography(self):
        facts, excluded = review.clean_facts([
            {'text': 'Subject biography', 'context': 'profile_or_page', 'source_url': 'https://example.invalid/person'},
            {'text': 'Other profile label', 'context': 'profile_or_page', 'source_url': 'https://example.invalid/other'},
            {'text': 'Actual comment at another source', 'context': 'comment', 'source_url': 'https://example.invalid/other'},
        ], 'https://example.invalid/person')
        self.assertEqual([v['id'] for v in facts], ['E1', 'E3'])
        self.assertEqual(excluded[0]['reason'], 'other_profile_interface_label')

    def test_duplicate_media_keeps_inventory_but_not_duplicate_generation(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            for name in ['a.jpg', 'b.jpg']:
                (root / name).write_bytes(b'Same synthetic bytes')
            source = root / 'result.json'
            source.write_text(json.dumps({'text': [{'text': 'Fact'}], 'media': [{'kind': 'image', 'filename': name, 'status': 'downloaded'} for name in ['a.jpg', 'b.jpg']]}), encoding='utf-8')
            draft = json.loads((review.prepare(source, root / 'drafts') / 'draft.json').read_text(encoding='utf-8'))
            self.assertEqual(len(draft['review']['media']), 2)
            self.assertEqual(len(draft['suite']['cases']), 2)
            self.assertEqual(draft['review']['media'][1]['model_input_status'], 'duplicate_bytes')

    def test_account_warning_enforces_private_gate_and_each_evidence(self):
        check = {'type': 'account_warning', 'values': ['E1']}
        value = {'account_type': 'personal', 'basis': [{'text': 'Visible personal use', 'evidence_ids': ['E1']}],
                 'zh': [{'text': '核验身份。', 'evidence_ids': ['E1']}], 'en': [{'text': 'Verify identity.', 'evidence_ids': ['E1']}]}
        self.assertTrue(lab.evaluate_check(check, json.dumps(value))['passed'])
        value['en'][0]['evidence_ids'] = ['E2']
        self.assertFalse(lab.evaluate_check(check, json.dumps(value))['passed'])
        value['account_type'] = 'business'
        self.assertFalse(lab.evaluate_check(check, json.dumps(value))['passed'])
        value['zh'] = value['en'] = []
        self.assertTrue(lab.evaluate_check(check, json.dumps(value))['passed'])

    def test_paragraph_similarity_does_not_grade_evidence_ids_as_text(self):
        result = lab.evaluate_check({'type': 'similarity', 'path': 'zh', 'reference': 'Check identity', 'threshold': 1},
                                    json.dumps({'zh': [{'text': 'Check identity', 'evidence_ids': ['E999']}]}))
        self.assertTrue(result['passed'])
        self.assertEqual(result['score'], 1)


if __name__ == '__main__':
    unittest.main()
