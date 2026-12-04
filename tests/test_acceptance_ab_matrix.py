"""The matrix must detect geometric divergence and never import an unsafe module."""
import copy,json,sys,tempfile,types,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT),str(ROOT/'scripts')]
import acceptance_ab_matrix as matrix
from core import orthographic

class ABMatrixTests(unittest.TestCase):
 def test_unexpected_import_and_module_actions_fail_before_import(self):
  with tempfile.TemporaryDirectory() as folder:
   path=Path(folder)/'compiler.py'
   for text in ("import subprocess\ndef compile_snapshot(x):return {}\n", "print('side effect')\ndef compile_snapshot(x):return {}\n"):
    path.write_text(text,encoding='utf-8')
    with self.assertRaises(ValueError):matrix.inspect_pure_compiler(path)
 def test_comparison_detects_a_changed_geometry_and_dimension(self):
  case=matrix.cases()[0]
  def compile_copy(snapshot,options):
   snapshot=copy.deepcopy(snapshot);snapshot['schema']='archjia-orthographic-source/1'
   result=orthographic.compile_snapshot(snapshot,options)
   next(e for e in result['plan']['entities'] if e['type']=='line')['end'][0]+=1
   return result
  row,_,_=matrix.compare_case(types.SimpleNamespace(compile_snapshot=compile_copy),case)
  self.assertFalse(row['ok']);self.assertFalse(row['checks']['projected_lines_equal'])
 def test_one_side_rejection_is_never_paired_success(self):
  case=next(c for c in matrix.cases() if c['expected']=='reject')
  row,_,_=matrix.compare_case(types.SimpleNamespace(compile_snapshot=lambda *a:{}),case)
  self.assertFalse(row['ok'])
 def test_matrix_keeps_unavailable_hosts_and_user_exclusions_separate(self):
  rows=matrix.evidence_matrix(ROOT);by_host={r['host']:r for r in rows}
  self.assertEqual(by_host['Revit']['evidence_class'],'User excluded')
  self.assertEqual(by_host['Windows']['evidence_class'],'User deferred')
  for vendor in ('BricsCAD','ZWCAD','GstarCAD'):self.assertEqual(by_host[vendor]['evidence_class'],'Not tested: host absent')
 def test_candidate_binding_is_separate_and_checks_actual_source_bytes(self):
  with tempfile.TemporaryDirectory() as folder:
   root=Path(folder);candidate=root/'candidate';(candidate/'core').mkdir(parents=True);source=candidate/'core/compiler.py';source.write_text('# fixture\n',encoding='utf-8')
   report=root/'acceptance.json';matrix.write(report,{'schema_version':'archjia-behavior-ab-matrix/1','ok':True,'source_freeze':{'core/compiler.py':matrix.sha(source)}})
   manifest=candidate/'package-manifest.json';matrix.write(manifest,{'schema_version':'archjia-distribution/1','product':'ArchJIA','version':'fixture','files':[{'path':'core/compiler.py','sha256':matrix.sha(source)}]})
   original=report.read_bytes();value,binding=matrix.bind_candidate(report,manifest,matrix.sha(manifest))
   self.assertTrue(value['ok']);self.assertNotEqual(binding,report);self.assertEqual(report.read_bytes(),original)
   source.write_text('# changed after manifest\n',encoding='utf-8')
   with self.assertRaises(ValueError):matrix.bind_candidate(report,manifest,matrix.sha(manifest))
   self.assertEqual(len(list(root.glob('candidate-binding-*'))),1)
if __name__=='__main__':unittest.main()
