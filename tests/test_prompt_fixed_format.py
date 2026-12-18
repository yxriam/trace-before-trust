"""Format contracts and fixed inputs use synthetic bytes, no model calls."""
import copy
import json
import tempfile
import unittest
from pathlib import Path

import _paths  # noqa: F401
import prompt_lab as lab
import prompt_optimizer as opt
from test_prompt_multi_image import pool_suite
from test_prompt_lab import response


def fixed_suite():
    value=pool_suite();case=value['cases'][0];case['select_images']=0;case['media']=case['media'][:5]
    material=json.loads(case['input']);material['media_manifest']=material['media_manifest'][:5]
    material['allowed_evidence_ids']=['E1']+[a['evidence_id'] for a in case['media']]
    case['input']=json.dumps(material);case['checks']=[{'type':'account_warning','values':material['allowed_evidence_ids']}]
    value['settings']['structured_output']=True
    return value


class FormatTests(unittest.TestCase):
    def test_all_fields_are_checked_not_only_first_error(self):
        bad={'account_type':'personal','basis':'wrong','zh':['wrong'],'en':[{'text':'','evidence_ids':['WRONG']}],'extra':0}
        errors=lab.account_format_errors(bad,['E1'])
        self.assertGreaterEqual(len(errors),5)
        self.assertTrue(any('en[0].text' in e for e in errors))
        self.assertTrue(any('en[0].evidence_ids' in e for e in errors))
        feedback=opt.abstract_feedback([{'status':'failed','checks':[{'type':'account_warning','passed':False,'errors':errors}]}])
        self.assertEqual(feedback[0]['format_errors'],errors)

    def test_extra_fields_and_gate_are_rejected(self):
        part={'text':'Visible source text','evidence_ids':['E1']}
        good={'account_type':'personal','basis':[part],'zh':[part],'en':[part]}
        self.assertEqual(lab.account_format_errors(good,['E1']),[])
        good['zh'][0]={'text':'text','evidence_ids':['E1'],'extra':1}
        self.assertTrue(lab.account_format_errors(good,['E1']))
        good={'account_type':'unknown','basis':[part],'zh':[],'en':[]}
        self.assertEqual(lab.account_format_errors(good,['E1']),[])
        good['zh']=[part]
        self.assertTrue(lab.account_format_errors(good,['E1']))

    def test_schema_has_enum_arrays_and_no_extra_properties(self):
        schema=lab.account_schema(['E1','M1'])
        for variant in schema['anyOf']:
            self.assertFalse(variant['additionalProperties'])
            self.assertEqual(set(variant['required']),{'account_type','basis','zh','en'})
            paragraph=variant['properties']['basis']['items']
            self.assertFalse(paragraph['additionalProperties'])
            self.assertEqual(paragraph['properties']['evidence_ids']['items']['enum'],['E1','M1'])
            self.assertEqual(variant['properties']['basis']['type'],'array')
        self.assertEqual(schema['anyOf'][1]['properties']['zh']['maxItems'],0)

    def test_schema_is_sent_only_for_account_contract_and_mode_is_recorded(self):
        class Capture(lab.ModelClient):
            def request(self,path,payload=None):self.payload=payload;return response('{}')
        client=Capture();value=fixed_suite();case=value['cases'][0]
        client.generate('format prompt',case,value['settings'])
        self.assertEqual(client.payload['response_format']['type'],'json_schema')
        self.assertEqual(len([c for c in client.payload['messages'][1]['content'] if c['type']=='image_url']),5)
        self.assertEqual(client.payload['max_tokens'],-1)
        client.generate('format prompt',case,{**value['settings'],'structured_output':False})
        self.assertNotIn('response_format',client.payload)
        case=copy.deepcopy(case);case['checks']=[{'type':'json'}]
        client.generate('generic task',case,value['settings'])
        self.assertNotIn('response_format',client.payload)


class FixedTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name);self.suite=fixed_suite();self.folder=self.root/'drafts'/('a'*32);self.folder.mkdir(parents=True)
        lab.save_json(self.folder/'draft.json',{'suite':self.suite,'review':{'facts':[]},'optimization':{}})
        lab.save_json(self.root/'fixed-input.json',{'draft_id':'a'*32,'material_sha256':lab.material_fingerprint(self.suite['cases']),'text_count':1,'image_count':5,'scope':'format_only'})
        self.state=lab.LabState(lab.DEFAULT_ENDPOINT,lab.DEFAULT_MODEL,self.root/'runs')

    def tearDown(self):self.temp.cleanup()

    def test_same_materials_accept_prompt_changes_but_reject_text_image_order_and_checks(self):
        self.state.check_fixed_input(self.suite)
        changed=copy.deepcopy(self.suite);changed['prompts'][0]['system']='A different generic format instruction'
        self.state.check_fixed_input(changed)
        for mutation in ['text','bytes','order','checks','parameters','reselect']:
            with self.subTest(mutation=mutation):
                changed=copy.deepcopy(self.suite);case=changed['cases'][0]
                if mutation=='text':case['input']+=' changed'
                elif mutation=='bytes':case['media'][0]['sha256']='different'
                elif mutation=='order':case['media'].reverse()
                elif mutation=='checks':case['checks']=[{'type':'json'}]
                elif mutation=='parameters':changed['settings']['max_tokens']=2048
                else:case['select_images']=6
                with self.assertRaises(ValueError):self.state.check_fixed_input(changed)

    def test_new_prompt_is_loaded_but_materials_remain_frozen_and_bad_manifest_stops(self):
        first=self.state.fixed_input();second=self.state.fixed_input()
        self.assertEqual(first['suite']['cases'],second['suite']['cases'])
        manifest=self.root/'fixed-input.json';info=lab.load_json(manifest);info['material_sha256']='wrong';lab.save_json(manifest,info)
        with self.assertRaises(ValueError):self.state.fixed_input()

    def test_every_row_records_actual_material_fingerprint(self):
        part={'text':'Synthetic body','evidence_ids':['E1']};output=json.dumps({'account_type':'personal','basis':[part],'zh':[part],'en':[part]})
        class Fake:
            model='format-test-double';endpoint='http://127.0.0.1:1'
            def metadata(self):return {'data':[{'id':self.model}]}
            def generate(self,*args):return response(output)
        report=lab.run_suite(self.suite,self.root/'runs',Fake())
        row=report['rows'][0]
        self.assertEqual(row['material_sha256'],lab.material_fingerprint(self.suite['cases']))
        self.assertEqual(row['generation_contract'],'json_schema')
        self.assertEqual(row['status'],'passed')


if __name__=='__main__':unittest.main()
