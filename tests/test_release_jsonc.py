"""A byte-pinned npm JSONC exception does not weaken release secret scanning."""
import hashlib
import json
from pathlib import Path
import sys
import unittest
from unittest import mock

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from scripts import build_distribution as dist,release_contract as contract

MEMBER='providers/presentation/node_modules/jszip/tsconfig.json'
EXPECTED='513defa2eb1fc4aed9407b2b08fb21ab1c9c54b043609fe6c2b344891392606d'


class ReleaseJsoncTests(unittest.TestCase):
 def real_bytes(self):
  raw=(ROOT/MEMBER).read_bytes()
  self.assertEqual(hashlib.sha256(raw).hexdigest(),EXPECTED)
  return raw

 def test_exact_upstream_file_passes_both_scanners_without_byte_changes(self):
  raw=self.real_bytes()
  parsed=contract.decode_member(MEMBER,raw)
  self.assertTrue(parsed['compilerOptions']['strict'])
  self.assertEqual(parsed['compilerOptions']['target'],'es2016')
  contract.scan_private({MEMBER:raw})
  self.assertEqual(dist.inspect_selection({MEMBER:raw})['file_count'],1)
  self.assertEqual((ROOT/MEMBER).read_bytes(),raw)

 def test_changed_pin_is_rejected_even_when_replaced_with_valid_json(self):
  for raw in (self.real_bytes()+b'\n',b'{"compilerOptions":{"strict":true}}'):
   with self.subTest(raw_length=len(raw)):
    with self.assertRaisesRegex(ValueError,'Pinned JSONC'):contract.decode_member(MEMBER,raw)
    with self.assertRaises(ValueError):contract.scan_private({MEMBER:raw})
    with self.assertRaises(ValueError):dist.inspect_selection({MEMBER:raw})

 def test_secrets_in_changed_upstream_text_are_not_discarded_with_comments(self):
  for suffix in (b'\n// api_key="sk-simulated-only-not-a-real-secret"\n',
                 b'\n/*\n-----BEGIN PRIVATE KEY-----\nsimulated-test-data\n*/\n'):
   raw=self.real_bytes()+suffix
   with self.subTest(suffix=suffix):
    with self.assertRaisesRegex(ValueError,'Private'):contract.decode_member(MEMBER,raw)
    with self.assertRaisesRegex(ValueError,'Private'):contract.scan_private({MEMBER:raw})
    with self.assertRaises(ValueError):dist.inspect_selection({MEMBER:raw})

 def test_unlisted_jsonc_and_duplicate_fields_remain_strict(self):
  for raw in (self.real_bytes(),b'{"valid":true,}',b'{/* comment */"valid":true}',b'{"a":1,"a":2}'):
   with self.subTest(raw_length=len(raw)):
    with self.assertRaises(ValueError):contract.scan_private({'config/ordinary.json':raw})
    with self.assertRaises(ValueError):dist.inspect_selection({'config/ordinary.json':raw})

 def test_non_utf8_json_cannot_bypass_either_scanner(self):
  for name in (MEMBER,'config/ordinary.json'):
   with self.subTest(name=name):
    with self.assertRaises(ValueError):contract.scan_private({name:b'{"value":"\xff"}'})
    with self.assertRaises(ValueError):dist.inspect_selection({name:b'{"value":"\xff"}'})

 def test_string_slashes_escape_sequences_and_trailing_commas(self):
  # Exercise normalization with a synthetic pinned fixture, without changing
  # the one production allowlisted member or its immutable source bytes.
  raw=b'{"url":"https://example.org/a//b/*literal*/","quote":"say \\"//\\"", /* comment */ "items":[1,2,], // comment\n}'
  with mock.patch.dict(contract.PINNED_JSONC,{MEMBER:hashlib.sha256(raw).hexdigest()}):
   value=contract.decode_member(MEMBER,raw)
  self.assertEqual(value,{'url':'https://example.org/a//b/*literal*/','quote':'say "//"','items':[1,2]})

 def test_recursive_secret_check_applies_after_jsonc_normalization(self):
  raw=b'{/* upstream style comment */"nested":[{"private_key":"simulated-private-content"}],}'
  with mock.patch.dict(contract.PINNED_JSONC,{MEMBER:hashlib.sha256(raw).hexdigest()}):
   with self.assertRaisesRegex(ValueError,'Private'):contract.decode_member(MEMBER,raw)
   with self.assertRaisesRegex(ValueError,'Private'):contract.scan_private({MEMBER:raw})
   with self.assertRaises(ValueError):dist.inspect_selection({MEMBER:raw})


if __name__=='__main__':unittest.main()
