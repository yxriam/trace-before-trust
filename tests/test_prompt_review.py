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
