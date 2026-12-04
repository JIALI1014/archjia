import json,sys,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'scripts'))
from release_documents import generate
class ReleaseDocumentTests(unittest.TestCase):
 def test_task_catalog_exposes_separate_external_conditions(self):
  values=generate('0.4.4-preview','core',{'tool_count':130,'skill_count':11,'tool_names':['archjia_task_layout_generate']},{'code_tests':{'tests':700,'skipped':2}})
  facts=values['reports/ArchJIA-发布审查摘要.json'];self.assertEqual(len(facts['stage4_acceptance']),9)
  self.assertFalse(facts['real_model_usage_benchmark_passed']);self.assertFalse(facts['annual_simulation_passed']);self.assertFalse(facts['cloud_roundtrip_passed'])
  self.assertIn('Architecture Tasks ArchJIA.cmd',values['README.md']);self.assertIn('第四阶段',values['reports/ArchJIA-发布审查摘要.html'])
 def test_public_facts_follow_build_not_historical_counts(self):
  values=generate('0.4.3-preview','core',{'tool_count':117,'skill_count':11},
   {'code_tests':{'tests':678,'skipped':2}}, {'version':'old','automated_tests':{'tests':607},'items':[{'id':'X','all_implementation_included':True}]})
  data=values['reports/ArchJIA-发布审查摘要.json']
  self.assertEqual(data['automated_tests']['tests'],678);self.assertEqual(data['version'],'0.4.3-preview')
  self.assertNotIn('all_implementation_included',data['items'][0]);self.assertFalse(data['all_behaviors_accepted'])
  self.assertEqual(len(data['stage3_acceptance']),9);self.assertIn('117',values['README.md'])
  self.assertNotIn('607',values['新手小白配置教程.html']);self.assertEqual(data['signature_and_operations']['production_https_feed'],'NOT_CONFIGURED')
if __name__=='__main__':unittest.main()
