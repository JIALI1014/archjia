"""Retained upstream skill licenses and adapted local source are distinct."""
import copy,json,sys,unittest
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT/'scripts')]
import build_distribution as dist

def encode(value):return json.dumps(value).encode()

def fixture():
 name='archjia-sketchup-design';prefix='skills/'+name+'/'
 license=b'MIT License\nCopyright original author\n'
 repository='https://github.com/example/architect-skill';commit='a'*40
 originals={'SKILL.md':b'original upstream instructions','LICENSE':license}
 info={'schema_version':'archjia-adapted-skill-source/1','skill':name,'source_repository':repository,'commit':commit,'license':'MIT','license_file':'LICENSE','source_files':[{'path':path,'sha256':dist.digest(raw),'bytes':len(raw),'url':repository+'/blob/'+commit+'/'+path} for path,raw in originals.items()],'adapted_files':['SKILL.md'],'changes':['Adapted to existing document-bound bridge; retained original MIT license.']}
 return {prefix+'SKILL.md':b'ArchJIA local adapted instructions',prefix+'LICENSE':license,prefix+'UPSTREAM.json':encode(info)}

class AdaptedSkillDistributionTests(unittest.TestCase):
 def test_new_metadata_discovery_enforces_source_for_new_quality_skills(self):
  values=fixture();old='archjia-sketchup-design';new='archjia-new-quality'
  values={key.replace(old,new):value for key,value in values.items()}
  metadata='skills/'+new+'/UPSTREAM.json';info=json.loads(values[metadata]);info['skill']=new;values[metadata]=encode(info)
  rows=dist.adapted_skill_sources(values)
  self.assertEqual(rows[0]['skill'],new)
  values['skills/'+new+'/LICENSE']+=b'changed'
  with self.assertRaisesRegex(ValueError,'original license differs'):dist.adapted_skill_sources(values)

 def test_license_is_verified_without_comparing_adapted_skill_to_original_digest(self):
  values=fixture();rows=dist.adapted_skill_sources(values)
  self.assertEqual(len(rows),1);self.assertTrue(rows[0]['original_license_verified'])
  self.assertNotEqual(dist.digest(values['skills/archjia-sketchup-design/SKILL.md']),rows[0]['metadata']['source_files'][0]['sha256'])
  result=dist.validate_dependencies(values)
  self.assertEqual(result['adapted_skills_checked'],1)
  self.assertTrue(result['adapted_skill_original_licenses_verified'])

 def test_missing_or_modified_original_license_is_rejected(self):
  values=fixture();key='skills/archjia-sketchup-design/LICENSE';del values[key]
  with self.assertRaisesRegex(ValueError,'original license missing'):dist.adapted_skill_sources(values)
  values=fixture();values[key]+=b'changed copyright\n'
  with self.assertRaisesRegex(ValueError,'original license differs'):dist.validate_dependencies(values)

 def test_unpinned_or_missing_provenance_and_modification_receipts_are_rejected(self):
  key='skills/archjia-sketchup-design/UPSTREAM.json'
  for mutate in (lambda value:value.update(commit='main'),lambda value:value.update(changes=[]),lambda value:value['source_files'][0].update(url='https://github.com/example/architect-skill/blob/main/SKILL.md')):
   values=fixture();info=json.loads(values[key]);mutate(info);values[key]=encode(info)
   with self.assertRaises(ValueError):dist.adapted_skill_sources(values)
  values=fixture();del values[key]
  with self.assertRaisesRegex(ValueError,'provenance/entrypoint missing'):dist._sbom(values,'0.4.5-preview')

 def test_sbom_records_pinned_repository_license_and_modification_scope(self):
  values=fixture();info=json.loads(values['skills/archjia-sketchup-design/UPSTREAM.json'])
  sbom=dist._sbom(values,'0.4.5-preview');row=next(item for item in sbom['packages'] if item['name']=='archjia-sketchup-design (adapted skill)')
  self.assertEqual(row['downloadLocation'],info['source_repository']+'/tree/'+info['commit'])
  self.assertEqual(row['versionInfo'],info['commit']);self.assertEqual(row['licenseDeclared'],'MIT')
  self.assertIn(info['changes'][0],row['comment']);self.assertIn('bound separately',row['sourceInfo'])
  self.assertFalse(row['filesAnalyzed'])

 def test_optional_payload_without_skills_skips_adapted_skill_checks(self):
  self.assertEqual(dist.adapted_skill_sources({'runtime/node/LICENSE':b'node license'}),[])
  self.assertEqual(dist.validate_dependencies({})['adapted_skills_checked'],0)

if __name__=='__main__':unittest.main()
