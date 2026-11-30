"""Authored source fixtures for Dimensions 1.0 §2.2 and §3.1 empty cubes."""
import unittest
from .test_xbrl_cross_role import edited, fixture, inputs, proof, rehash, ROLES, NS
from .test_xbrl_dimensions import arc
from .xbrl_collection import FilingCollection
from .xbrl_dimensions import corroborate, EMPTY_CUBE_PROFILE, MULTIPLE_CONTEXT_PROFILE
from .xbrl_instance import selected_financials, XBRLError


def empty_fixture(*, member=None, closed=True, negative=False, target=None, axis_arc=None):
 entry=fixture(member)
 source=entry['documents'][1]['raw']
 old=arc('all','assets','cube',f'xd:closed="true" xd:contextElement="segment" xd:targetRole="{ROLES[1]}"')
 attrs=f'xd:closed="{str(closed).lower()}" xd:contextElement="segment"'
 if target is not None:
  attrs+=f' xd:targetRole="{target}"'
 assignment=arc('notAll' if negative else 'all','assets','cube',attrs)
 axis=arc('hypercube-dimension','cube','axis',f'xd:targetRole="{ROLES[2]}"')
 assert source.count(old.encode())==source.count(axis.encode())==1
 edited(entry,1,source.replace(old.encode(),assignment.encode()).replace(axis.encode(),(axis_arc or '').encode()))
 return entry


def derive(entry,profile=EMPTY_CUBE_PROFILE):
 parsed,dts=inputs(entry)
 return corroborate(parsed,dts,profile=profile,documents=entry['documents'],instance_uri=entry['instance_uri'])


class EmptyHypercube(unittest.TestCase):
 def test_closed_local_empty_cube_accepts_dimensionless_context(self):
  entry=empty_fixture()
  result=derive(entry)
  self.assertEqual(result['schema'],'gig.sec.xbrl.dimensional_instance.v22')
  validated=proof(result)
  self.assertFalse(validated['complete_drs_validation'])
  self.assertEqual(validated['profile'],EMPTY_CUBE_PROFILE)
  assignment=validated['facts'][0]['alternatives'][0]['assignments'][0]
  self.assertTrue(assignment['hypercube_valid'])
  self.assertEqual((assignment['extra_dimensions'],assignment['used_defaults']),([],{}))
  self.assertEqual(selected_financials(result)['history']['assets'][0]['value'],'1000')
  with self.assertRaisesRegex(XBRLError,'dimension_budget_or_missing'):
   derive(entry,profile=MULTIPLE_CONTEXT_PROFILE)

 def test_closed_empty_positive_and_negative_have_opposite_outcomes(self):
  with self.assertRaisesRegex(XBRLError,'no_valid_base'):
   derive(empty_fixture(member='North'))
  with self.assertRaisesRegex(XBRLError,'no_valid_base'):
   derive(empty_fixture(negative=True))
  result=derive(empty_fixture(member='North',negative=True))
  assignment=proof(result)['facts'][0]['alternatives'][0]['assignments'][0]
  self.assertFalse(assignment['hypercube_valid'])
  self.assertEqual(assignment['failure_reason'],'drs_mixed_cross_closed_extra_dimension')
  self.assertEqual(assignment['extra_dimensions'],['{'+NS+'}RegionAxis'])
  self.assertFalse(selected_financials(result)['history']['assets'])

 def test_open_empty_requires_corroborated_extra_member(self):
  result=derive(empty_fixture(member='North',closed=False))
  assignment=proof(result)['facts'][0]['alternatives'][0]['assignments'][0]
  self.assertTrue(assignment['hypercube_valid'])
  self.assertEqual(assignment['extra_dimensions'],['{'+NS+'}RegionAxis'])
  with self.assertRaisesRegex(XBRLError,'no_valid_base'):
   derive(empty_fixture(member='North',closed=False,negative=True))

 def test_absent_target_role_axis_and_other_role_axis_are_not_local_empty(self):
  axis=arc('hypercube-dimension','cube','axis',f'xd:targetRole="{ROLES[2]}"')
  prohibited=arc('hypercube-dimension','cube','axis',f'xd:targetRole="{ROLES[2]}" priority="1" use="prohibited"')
  for entry in (empty_fixture(target=ROLES[1]),empty_fixture(axis_arc=axis),empty_fixture(axis_arc=prohibited)):
   with self.assertRaisesRegex(XBRLError,'empty_cube_source_scope'):
    derive(entry)

 def test_collection_replaces_no_context_or_value_and_revalidates_retained_proof(self):
  entry=empty_fixture()
  collection=FilingCollection('0000320193')
  collection.ingest_dts_batch([entry],dimensional_profile=EMPTY_CUBE_PROFILE)
  result=next(iter(collection._filings.values()))
  parsed,_=inputs(entry)
  for field in ('contexts','source','facts'):
   self.assertEqual(result[field],parsed[field])
  proof(result)['facts'][0]['alternatives'][0]['assignments'][0]['hypercube_valid']=False
  rehash(result)
  with self.assertRaisesRegex(XBRLError,'dimensional_result_contract'):
   selected_financials(result)

 def test_inline_collection_revalidates_local_empty_cube_with_original_documents(self):
  from .test_inline_set import doc, html
  entry=empty_fixture()
  source=entry['raw'].decode()
  resources=source[source.index('<x:context'):source.index('<g:Assets')]
  page=html('',resources=True).decode()
  page=page[:page.index('<x:context')]+resources+page[page.index('</ix:resources>'):]
  facts=html('<ix:nonFraction name="g:Assets" contextRef="I" unitRef="USD">1000</ix:nonFraction>')
  collection=FilingCollection('0000320193')
  collection.ingest_inline_set_batch([{'documents':[doc('resources.xhtml',page.encode()),doc('facts.xhtml',facts)],
                                       'concepts':entry['concepts'],'taxonomy_documents':entry['documents']}],
                                     dimensional_profile=EMPTY_CUBE_PROFILE)
  result=next(iter(collection._filings.values()))
  self.assertEqual(result['schema'],'gig.sec.xbrl.dimensional_inline_set.v22')
  self.assertEqual(selected_financials(result)['history']['assets'][0]['value'],'1000')
