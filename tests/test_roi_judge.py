"""ROI report, agent and judge section (AG04, JD04): which numbers are quotable is decided from the stored metrics."""
import unittest

import _paths  # noqa: F401
import roi_report

AGENT = {'runs': [{'status': 'ok', 'runs': 9, 'avg_steps': 4.0}],
         'judge_calibration': {'accuracy': 0.958, 'kappa': 0.917, 'recall_unsupported': 0.917},
         'judge_holdout': {'accuracy': 0.875, 'kappa': 0.75, 'recall_unsupported': 0.833, 'recall_supported': 0.917},
         'judge_holdout_prompt': 'v14sha',
         'agent_faithfulness_sessions': [{'at': '2026-11-26T04:00:00Z', 'supported_rate': 0.5, 'consistency': None, 'prompt_sha': None},
                                         {'at': '2026-11-27T13:00:00Z', 'supported_rate': 0.143, 'consistency': 1.0, 'prompt_sha': None},
                                         {'at': '2026-12-15T00:54:00Z', 'supported_rate': 0.542, 'consistency': 1.0, 'prompt_sha': 'v14sha', 'unique_statements': None},
                                         {'at': '2026-12-15T02:00:00Z', 'supported_rate': 0.8, 'consistency': 1.0, 'prompt_sha': 'v14sha', 'unique_statements': 8}]}


class AgentSection(unittest.TestCase):
    def test_holdout_is_the_quotable_judge_number_and_the_tuning_set_is_labelled_as_such(self):
        text = '\n'.join(roi_report.agent_lines(AGENT))
        self.assertIn('留出', text)
        self.assertIn('0.875', text)
        self.assertIn('调参', text)

    def test_only_sessions_with_a_stable_judge_are_quotable(self):
        text = '\n'.join(roi_report.agent_lines(AGENT))
        self.assertIn('0.8（2026-12-15，评审稳定且是留出集测过的那版提示词）', text)
        self.assertIn('0.5（2026-11-26，评审未做稳定性检查，不作结论）', text)
        # identical statements got different verdicts on 2026-12-15: a score without that check is not quotable
        self.assertIn('0.542（2026-12-15，没有检查相同陈述的判法是否一致，不作结论）', text)
        # stable is not accurate: a stable judge on an untested prompt version (the strict v1) is not quotable
        self.assertIn('0.143（2026-11-27，评审稳定但提示词版本未在留出集上测过，不作结论）', text)

    def test_without_holdout_no_external_judge_number_is_claimed(self):
        text = '\n'.join(roi_report.agent_lines({**AGENT, 'judge_holdout': {}}))
        self.assertIn('尚未在留出集上测', text)


class Script(unittest.TestCase):
    def test_everything_is_defined_before_the_script_entry_point(self):   # NameError on 2026-12-15 real run
        source = open(roi_report.__file__, encoding='utf-8').read()
        self.assertTrue(source.rstrip().endswith("if __name__ == '__main__':\n    main()"))


if __name__ == '__main__':
    unittest.main()
