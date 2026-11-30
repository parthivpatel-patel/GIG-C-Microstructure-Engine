"""Independent authored document-set/text/numeric/provenance expectations."""
import copy,hashlib,unittest
from unittest.mock import patch
from .test_xbrl_instance import xml,manifest,NS
from .inline_set import parse_document_set,TRANSFORMS
from .xbrl_instance import selected_concepts,selected_financials,XBRLError
from .xbrl_collection import FilingCollection
from .test_xbrl_binding import declaration
BASE='https://authored.invalid/'
def html(facts,*,resources=False,reference=True):
 source=xml().decode();start=source.index('<x:context');end=source.index('<g:Revenues');res=source[start:end]if resources else''
 refs='<ix:references><l:schemaRef xl:type="simple" xl:href="authored.xsd"/></ix:references>'if resources and reference else''
 header='<ix:header>'+refs+('<ix:resources>'+res+'</ix:resources>'if resources else'')+'</ix:header>'
 return ('<html xmlns="http://www.w3.org/1999/xhtml" xmlns:ix="http://www.xbrl.org/2013/inlineXBRL" xmlns:x="http://www.xbrl.org/2003/instance" xmlns:g="'+NS+'" xmlns:iso="http://www.xbrl.org/2003/iso4217" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" xmlns:l="http://www.xbrl.org/2003/linkbase" xmlns:xl="http://www.w3.org/1999/xlink" xmlns:ixt="'+TRANSFORMS+'"><body>'+header+facts+'</body></html>').encode()
def doc(name,raw,**metadata):return {'uri':BASE+name,'raw':raw,'manifest':manifest(raw,**metadata)}
def numeric(text='1,234.50',*,format='ixt:numdotdecimal',attrs=''):
 return '<ix:nonFraction name="g:Revenues" contextRef="D" unitRef="USD" decimals="2"'+(' format="'+format+'"'if format else'')+attrs+'>'+text+'</ix:nonFraction>'
def documents():
 return [doc('a.xhtml',html(numeric('<span>1,234</span>.50')+'<ix:nonNumeric name="g:AuthoredText" contextRef="D" continuedAt="tail" id="narrative">A<b>B</b><ix:exclude>excluded</ix:exclude>C</ix:nonNumeric>',resources=True)),doc('b.xhtml',html('<ix:continuation id="tail">D<span>E</span></ix:continuation>'))]
def parse(docs=None):return parse_document_set(documents()if docs is None else docs,selected_concepts(NS))
def batch(docs=None):
 raw=declaration(period='duration',name='Revenues');return {'documents':documents()if docs is None else docs,'concepts':selected_concepts(NS),'taxonomy_documents':[{'uri':BASE+'authored.xsd','raw':raw,'sha256':hashlib.sha256(raw).hexdigest()}]}
class InlineSet(unittest.TestCase):
 def test_cross_document_chain_markup_exclusion_and_raw_provenance(self):
  docs=documents();before=copy.deepcopy(docs);p=parse(docs);self.assertEqual(p['schema'],'gig.sec.xbrl.inline_set.v1');self.assertEqual(p['facts'][0]['value'],'1234.50');self.assertEqual(p['facts'][1]['lexical_value'],'ABCDE');self.assertEqual(len(p['facts'][1]['inline_source_segments']),2);self.assertEqual(p['document_set']['documents'][0]['source']['source_sha256'],hashlib.sha256(docs[0]['raw']).hexdigest());self.assertIsNone(p['source']['received_at']);self.assertEqual(p['source']['source_hash_kind'],'DERIVED_DOCUMENT_SET_MANIFEST_V1');self.assertEqual(docs,before)
 def test_ordered_text_does_not_move_child_text_to_the_end(self):
  p=parse([doc('a.xhtml',html(numeric('<b>1</b>2<i>3</i>.40'),resources=True))]);self.assertEqual(p['facts'][0]['value'],'123.40')
 def test_supported_transforms_scale_sign_and_decimal_precision(self):
  from decimal import localcontext
  for text,format,expected in [('1,234.50','ixt:numdotdecimal','-1234500'),('1.234,50','ixt:numcommadecimal','-1234500')]:
   with localcontext()as c:
    c.prec=2;p=parse([doc('a.xhtml',html(numeric(text,format=format,attrs=' scale="3" sign="-"'),resources=True))]);self.assertEqual(p['facts'][0]['value'],expected)
 def test_unknown_transform_bad_grouping_and_numeric_exclude_reject(self):
  for fact in(numeric('1,23.4'),numeric('1',format='g:unknown'),numeric('<ix:exclude>1</ix:exclude>2'),numeric('1',attrs=' continuedAt="tail"')):
   with self.assertRaises(XBRLError):parse([doc('a.xhtml',html(fact,resources=True))])
 def test_missing_wrong_kind_cycle_reuse_and_orphan_continuations_reject(self):
  root='<ix:nonNumeric name="g:AuthoredText" contextRef="D" continuedAt="tail">A</ix:nonNumeric>'
  for suffix in('', '<div id="tail">B</div>','<ix:continuation id="tail" continuedAt="tail">B</ix:continuation>','<ix:continuation id="tail">B</ix:continuation>'+root,'<ix:continuation id="orphan">B</ix:continuation>'):
   with self.subTest(suffix=suffix[:30]),self.assertRaises(XBRLError):parse([doc('a.xhtml',html(root+suffix,resources=True))])
 def test_shared_resources_and_financial_attribution_are_exact(self):
  p=parse([doc('a.xhtml',html('',resources=True)),doc('b.xhtml',html(numeric()))]);f=selected_financials(p);row=f['history']['revenue'][0];self.assertEqual(row['value'],'1234.50');self.assertEqual(row['source_document_sha256s'],sorted(d['manifest']['source_sha256']for d in [doc('a.xhtml',html('',resources=True)),doc('b.xhtml',html(numeric()))]));self.assertIsNone(row['source_instance_sha256']);self.assertEqual(row['source_document_set_sha256'],p['document_set']['sha256']);self.assertTrue(row['source_xml_fact_ids'])
 def test_input_order_is_not_a_filing_chronology_and_output_is_deterministic(self):
  docs=documents();self.assertEqual(parse(docs),parse(list(reversed(docs))))
 def test_document_hash_scope_identity_and_duplicate_ids_reject(self):
  for kind in('hash','issuer','accession','duplicate_uri','duplicate_id'):
   docs=documents()
   if kind=='hash':docs[1]['manifest']['source_sha256']='0'*64
   elif kind=='issuer':docs[1]['manifest']['issuer_cik']='0000000001'
   elif kind=='accession':docs[1]['manifest']['accession']='0000000123-24-000002'
   elif kind=='duplicate_uri':docs[1]['uri']=docs[0]['uri']
   else:docs[1]=doc('b.xhtml',html('<div id="narrative"/>'))
   with self.subTest(kind=kind),self.assertRaises(ValueError):parse(docs)
 def test_permission_for_every_document_precedes_any_xml(self):
  docs=documents();docs[1]['manifest']['origin']='OBSERVED_OFFICIAL_RESPONSE'
  with patch('terminal.stocks.inline_set.parse_xml',side_effect=AssertionError('NO_UNAUTHORIZED_XML'))as parser:
   with self.assertRaisesRegex(XBRLError,'not_approved'):parse(docs)
   parser.assert_not_called()
 def test_nested_facts_active_markup_named_targets_and_escape_are_explicitly_unsupported(self):
  for fact in(numeric('<ix:nonFraction name="g:Revenues" contextRef="D" unitRef="USD">1</ix:nonFraction>'),numeric('<script>1</script>'),numeric('1',attrs=' target="other"'),'<ix:nonNumeric name="g:AuthoredText" contextRef="D" escape="true"><b>text</b></ix:nonNumeric>'):
   with self.assertRaises(XBRLError):parse([doc('a.xhtml',html(fact,resources=True))])
 def test_explicit_targets_keep_facts_references_and_dts_authority_separate(self):
  from .xbrl_binding import bind_declarations
  from .xbrl_calculation_report import _source_fact
  from .xbrl_dts import discover_inline_set
  from .xbrl_dts_source_audit import audit_inline_dts_sources
  facts=numeric('17')+numeric('29',attrs=' target="Supplement"')
  raw=html(facts,resources=True).replace(b'</ix:references>',
   b'</ix:references><ix:references target="Supplement" id="supplement"><l:schemaRef xl:type="simple" xl:href="supplement.xsd"/></ix:references>')
  docs=[doc('mixed.xhtml',raw)]
  with self.assertRaisesRegex(XBRLError,'named_target_unsupported'):parse(docs)
  concepts=selected_concepts(NS)
  default=parse_document_set(docs,concepts,target_name='')
  supplement=parse_document_set(docs,concepts,target_name='Supplement')
  self.assertEqual([fact['value']for fact in default['facts']],['17'])
  self.assertEqual([fact['value']for fact in supplement['facts']],['29'])
  self.assertFalse(default['conflicts'] or supplement['conflicts'])
  self.assertEqual(default['source'],supplement['source'])
  self.assertNotEqual(default['facts'][0]['source_fact_id'],supplement['facts'][0]['source_fact_id'])
  _source_fact(supplement,supplement['facts'][0])
  target=supplement['document_set']['target']
  self.assertEqual((target['name'],target['root_id']),('Supplement','supplement'))
  self.assertEqual(target['references'][0]['document_sha256'],docs[0]['manifest']['source_sha256'])
  self.assertEqual([r['uri']for r in default['document_set']['schema_references']],[BASE+'authored.xsd'])
  self.assertEqual([r['uri']for r in supplement['document_set']['schema_references']],[BASE+'supplement.xsd'])
  entry=batch(docs);entry['taxonomy_documents'][0]['uri']=BASE+'supplement.xsd'
  graph=discover_inline_set(supplement,entry['taxonomy_documents'])
  self.assertEqual(graph['inline_target'],target)
  with self.assertRaisesRegex(XBRLError,'inline_target_scope'):bind_declarations(default,graph)
  receipt=audit_inline_dts_sources(supplement,graph,docs,entry['taxonomy_documents'],
   concepts=concepts,target_name='Supplement')
  self.assertEqual(receipt['inline_target'],target)
  with self.assertRaises(XBRLError):
   audit_inline_dts_sources(supplement,graph,docs,entry['taxonomy_documents'],concepts=concepts,target_name='')
  collection=FilingCollection('0000320193')
  collection.ingest_inline_set_batch([entry],target_name='Supplement')
  self.assertEqual(collection.at_acceptance_time('2024-02-02T00:00:00Z')['history']['revenue'][0]['value'],'29')

 def test_explicit_targets_fail_closed_on_missing_and_malformed_authority(self):
  raw=html(numeric('1',attrs=' target="Other"'),resources=True).replace(
   b'<ix:references>',b'<ix:references target="Other">')
  for altered,target,diagnostic in (
   (raw,'Missing','selected_target_missing'),
   (raw,'x:Other','target_name'),
   (raw.replace(b'target="Other"',b'target=""'),'Other','target_attribute'),
   (raw.replace(b'<ix:references target="Other">',b'<ix:references>'),'Other','target_references_required'),
   (raw.replace(b'contextRef="D"',b'contextRef="missing"'),'Other','target_resource_reference'),
   (raw.replace(b'<ix:resources>',b'<ix:resources target="Other">'),'Other','target_attribute'),
   (raw.replace(b'</ix:references>',b'</ix:references><ix:references target="Other"/>'),'Other','target_reference_contract'),
  ):
   with self.subTest(diagnostic=diagnostic),self.assertRaisesRegex(XBRLError,diagnostic):
    parse_document_set([doc('a.xhtml',altered)],selected_concepts(NS),target_name=target)

 def test_inline_fraction_exact_value_original_components_and_oim_refusal(self):
  from .xbrl_binding import bind_declarations
  from .xbrl_calculation_report import bind_calculation_report
  from .xbrl_dimensional_calculation import bind_dimensional_calculation_report
  from .xbrl_dts import discover_inline_set
  from .xbrl_dts_source_audit import audit_inline_dts_sources
  from .xbrl_instance import digest
  fraction='<ix:fraction name="g:Fraction" contextRef="D" unitRef="USD" id="f">'
  fraction+='<span><ix:numerator format="ixt:numdotdecimal" scale="-3">1,000</ix:numerator></span>'
  fraction+='/<ix:denominator sign="-">3</ix:denominator></ix:fraction>'
  docs=[doc('fraction.xhtml',html(fraction+numeric('2'),resources=True))]
  concepts=selected_concepts(NS);parsed=parse(docs)
  row,=parsed['unsupported_nodes']
  self.assertEqual(row['exact_value'],{'numerator':'-1','denominator':'3'})
  self.assertEqual(row['components']['numerator']['extracted_text'],'1,000')
  self.assertEqual(row['components']['numerator']['transformed_lexical'],'1.000')
  self.assertEqual(row['components']['denominator']['transformed_lexical'],'-3')
  self.assertEqual(row['components']['denominator']['source']['document_sha256'],docs[0]['manifest']['source_sha256'])
  self.assertEqual(parsed['document_set']['fraction_scope']['sha256'],digest([row]))
  self.assertEqual(selected_financials(parsed)['history']['revenue'][0]['value'],'2')
  declaration_bytes=declaration(period='duration',name='Revenues')
  self.assertIn(b'</s:schema>',declaration_bytes)
  declaration_bytes=declaration_bytes.replace(b'</s:schema>',
    b'<s:element name="Fraction" id="fraction" type="x:fractionItemType" substitutionGroup="x:item" x:periodType="duration"/></s:schema>')
  taxonomy=[{'uri':BASE+'authored.xsd','raw':declaration_bytes,'sha256':hashlib.sha256(declaration_bytes).hexdigest()}]
  graph=discover_inline_set(parsed,taxonomy)
  bound=bind_declarations(parsed,graph)
  self.assertEqual(bound['dts_corroboration']['inline_fraction_declarations'][0]['source_fact_id'],row['source_fact_id'])
  receipt=audit_inline_dts_sources(parsed,graph,docs,taxonomy,concepts=concepts)
  self.assertEqual(receipt['fraction_scope']['sha256'],digest([row]))
  for calculate in (bind_calculation_report,bind_dimensional_calculation_report):
   with self.assertRaisesRegex(XBRLError,'xbrlxe:unsupportedFraction'):calculate(parsed,graph)
  wrong=declaration_bytes.replace(b'fractionItemType',b'decimalItemType')
  graph=discover_inline_set(parsed,[{'uri':BASE+'authored.xsd','raw':wrong,'sha256':hashlib.sha256(wrong).hexdigest()}])
  with self.assertRaisesRegex(XBRLError,'fraction_declaration_unsupported'):bind_declarations(parsed,graph)
  def restricted(name,base):
   return (f'<s:complexType name="{name}"><s:complexContent>'
     f'<s:restriction base="{base}"><s:sequence><s:element ref="x:numerator"/>'
     '<s:element ref="x:denominator"/></s:sequence>'
     '<s:attributeGroup ref="x:essentialNumericItemAttrs"/>'
     '</s:restriction></s:complexContent></s:complexType>').encode()

  schema=declaration_bytes.replace(b'type="x:fractionItemType"',b'type="g:Outer"')
  schema=schema.replace(b'<s:schema ',f'<s:schema xmlns:g="{NS}" '.encode())
  schema=schema.replace(b'</s:schema>',restricted('Outer','g:Inner')+
                        restricted('Inner','x:fractionItemType')+b'</s:schema>')
  def graph_for(raw):
   docs=[{'uri':BASE+'authored.xsd','raw':raw,'sha256':hashlib.sha256(raw).hexdigest()}]
   return discover_inline_set(parsed,docs),docs
  graph,taxonomy=graph_for(schema)
  derived=bind_declarations(parsed,graph)['dts_corroboration']['inline_fraction_declarations'][0]
  self.assertEqual([item['type'] for item in derived['restriction_path']],
                   ['{'+NS+'}Outer','{'+NS+'}Inner'])
  self.assertTrue(all(x['source_documents']==[BASE+'authored.xsd'] for x in derived['restriction_path']))
  audited=audit_inline_dts_sources(parsed,graph,docs,taxonomy,concepts=concepts)
  self.assertEqual(audited['fraction_scope']['sha256'],digest([row]))
  essential=b'<s:attributeGroup ref="x:essentialNumericItemAttrs"/>'
  item=b'<s:attributeGroup ref="x:itemAttrs"/>'
  fact=b'<s:attributeGroup ref="x:factAttrs"/>'
  unit=b'<s:attribute name="unitRef" type="s:IDREF" use="required"/>'
  context=b'<s:attribute name="contextRef" type="s:IDREF" use="required"/>'
  for attributes in (item+unit, unit+fact+context):
   with self.subTest(attributes=attributes):
    expansion=schema.replace(essential,attributes)
    expanded_graph,expanded_docs=graph_for(expansion)
    self.assertEqual(bind_declarations(parsed,expanded_graph)['dts_corroboration']
                     ['inline_fraction_declarations'][0]['restriction_path'],derived['restriction_path'])
    audit_inline_dts_sources(parsed,expanded_graph,docs,expanded_docs,concepts=concepts)

  qualified_schema=schema.replace(b'<s:schema ',b'<s:schema attributeFormDefault="qualified" ')
  explicit_unit=unit.replace(b'use="required"',b'use="required" form="unqualified"')
  expanded_graph,_=graph_for(qualified_schema.replace(essential,item+explicit_unit))
  self.assertEqual(bind_declarations(parsed,expanded_graph)['dts_corroboration']
                   ['inline_fraction_declarations'][0]['restriction_path'],derived['restriction_path'])
  for rejected in (
   qualified_schema.replace(essential,item+unit),
   schema.replace(essential,item+unit.replace(b'type="s:IDREF"',b'type="s:string"')),
   schema.replace(essential,item+unit.replace(b'use="required"',b'use="optional"')),
   schema.replace(essential,fact+unit),
   schema.replace(essential,item+unit+unit),
   schema.replace(essential,fact+unit+context+b'<s:anyAttribute namespace="##other" processContents="lax"/>'),
  ):
   with self.subTest(rejected=rejected):
    rejected_graph,_=graph_for(rejected)
    with self.assertRaisesRegex(XBRLError,'fraction_declaration_unsupported'):
     bind_declarations(parsed,rejected_graph)

  def explicit_occurrences(raw):
   return raw.replace(b'<s:sequence>',b'<s:sequence maxOccurs="+01">').replace(
    b'ref="x:numerator"',b'ref="x:numerator" minOccurs="1" maxOccurs="1"')
  explicit=explicit_occurrences(schema)
  explicit_graph,_=graph_for(explicit)
  self.assertEqual(bind_declarations(parsed,explicit_graph)['dts_corroboration']
                   ['inline_fraction_declarations'][0]['restriction_path'],derived['restriction_path'])

  foreign_ns='urn:authored:fractions'
  foreign=(f'<s:schema xmlns:s="http://www.w3.org/2001/XMLSchema" xmlns:x="http://www.xbrl.org/2003/instance" '
           f'targetNamespace="{foreign_ns}">').encode()+restricted('Inner','x:fractionItemType')+b'</s:schema>'
  imported=explicit.replace(b'<s:schema ',f'<s:schema xmlns:r="{foreign_ns}" '.encode()).replace(
   b'base="g:Inner"',b'base="r:Inner"').replace(
    explicit_occurrences(restricted('Inner','x:fractionItemType')),b'')
  imported=imported.replace(b'<s:element ',f'<s:import namespace="{foreign_ns}" schemaLocation="other.xsd"/><s:element '.encode(),1)
  taxa=[{'uri':BASE+name,'raw':source,'sha256':hashlib.sha256(source).hexdigest()}
        for name,source in (('authored.xsd',imported),('other.xsd',foreign))]
  imported_graph=discover_inline_set(parsed,taxa)
  imported_receipt=bind_declarations(parsed,imported_graph)['dts_corroboration']['inline_fraction_declarations'][0]
  self.assertEqual(imported_receipt['restriction_path'][-1],
                   {'type':'{'+foreign_ns+'}Inner','source_documents':[BASE+'other.xsd']})
  audit_inline_dts_sources(parsed,imported_graph,docs,taxa,concepts=concepts)
  from copy import deepcopy
  missing_edge=deepcopy(imported_graph)
  missing_edge['discovery_edges']=[row for row in missing_edge['discovery_edges'] if row['kind']!='import']
  missing_edge.pop('canonical_sha256')
  missing_edge['canonical_sha256']=digest(missing_edge)
  with self.assertRaisesRegex(XBRLError,'fraction_import_unresolved'):
   bind_declarations(parsed,missing_edge)
  from .xbrl_types import BOUNDS_PROFILE,_resolve
  bad_numeric=schema.replace(b'base="x:fractionItemType"',b'base="s:decimal"')
  numeric_graph,_=graph_for(bad_numeric)
  with self.assertRaisesRegex(XBRLError,'dts_selected_type_unsupported'):
   _resolve('{'+NS+'}Outer',numeric_graph['type_declarations'],BOUNDS_PROFILE)
  for incompatible,reason in (
   (schema.replace(b'base="x:fractionItemType"',b'base="g:Outer"'),'fraction_derivation_cycle'),
   (schema.replace(b'ref="x:numerator"',b'ref="x:numerator" minOccurs="0"'),'fraction_declaration_unsupported'),
   (schema.replace(b'<s:restriction',b'<s:extension').replace(b'</s:restriction>',b'</s:extension>'),
    'fraction_declaration_unsupported'),
  ):
   graph,_=graph_for(incompatible)
   with self.assertRaisesRegex(XBRLError,reason):bind_declarations(parsed,graph)


 def test_inline_fraction_adversarial_and_nil(self):
  start='<ix:fraction name="g:Fraction" contextRef="D" unitRef="USD"'
  end='</ix:fraction>'
  numerator='<ix:numerator>.5</ix:numerator>'
  denominator='<ix:denominator>1.</ix:denominator>'
  for authored,diagnostic in (
   (start+'>'+numerator+denominator.replace('1.','0')+end,'zero_denominator'),
   (start+'>'+numerator+end,'components_required'),
   (start+'>'+numerator+numerator+denominator+end,'fraction_component'),
   (start+'>'+numerator.replace('.5','-1')+denominator+end,'component_lexical'),
   (start+' decimals="1">'+numerator+denominator+end,'fraction_attributes'),
   (start+' xsi:nil="true">'+numerator+denominator+end,'fraction_component'),
   (start+'>'+numerator+denominator+end+numerator,'component_location'),
  ):
   with self.subTest(diagnostic=diagnostic),self.assertRaisesRegex(XBRLError,diagnostic):
    parse([doc('a.xhtml',html(authored,resources=True))])
  parsed=parse([doc('nil.xhtml',html(start+' xsi:nil="true"/>'+start+'>'+numerator+denominator+end,resources=True))])
  missing,present=parsed['unsupported_nodes']
  self.assertTrue(missing['nil']);self.assertIsNone(missing['exact_value'])
  self.assertEqual(present['exact_value'],{'numerator':'1','denominator':'2'})

 def test_nested_fractions_use_exact_descendant_values_with_same_unit(self):
  open_fraction='<ix:fraction name="g:Fraction" contextRef="D" unitRef="USD"'
  nested=open_fraction+' id="inner"><ix:numerator scale="-3">7</ix:numerator><ix:denominator>3</ix:denominator></ix:fraction>'
  raw=html(open_fraction+' id="outer"><span>'+nested+'</span></ix:fraction>',resources=True)
  parsed=parse([doc('nested.xhtml',raw)]);outer,inner=parsed['unsupported_nodes']
  self.assertEqual([r['source']['id']for r in (outer,inner)],['outer','inner'])
  self.assertEqual(outer['exact_value'],{'numerator':'7','denominator':'3000'})
  self.assertEqual(outer['exact_value'],inner['exact_value'])
  self.assertEqual(outer['components'],inner['components'])
  self.assertNotEqual(outer['source_fact_id'],inner['source_fact_id'])
  for marker,replacement,diagnostic in (
   (b'id="inner"',b'id="inner" xsi:nil="true"','nested_fraction_nil'),
   (b'unitRef="USD" id="inner"',b'unitRef="other" id="inner"','nested_fraction_unit'),
   (b'</span></ix:fraction>',b'</span><ix:denominator>8</ix:denominator></ix:fraction>','fraction_component'),
  ):
   with self.subTest(diagnostic=diagnostic),self.assertRaisesRegex(XBRLError,diagnostic):
    parse([doc('invalid.xhtml',raw.replace(marker,replacement))])

 def test_shared_and_target_specific_footnotes_follow_fact_targets(self):
  facts=numeric('17',attrs=' id="main"')+numeric('29',attrs=' id="supplement" target="Supplement"')
  notes=('<ix:footnote id="shared" xml:lang="en" continuedAt="end">Shared </ix:footnote>'
         '<ix:footnote id="private" xml:lang="en">Supplement only</ix:footnote>')
  raw=html(facts+notes,resources=True).replace(b'</ix:references>',
   b'</ix:references><ix:references target="Supplement"><l:schemaRef xl:type="simple" xl:href="authored.xsd"/></ix:references>')
  raw=raw.replace(b'</ix:resources>',
   b'<ix:relationship fromRefs="main supplement" toRefs="shared" order="2"/><ix:relationship fromRefs="supplement" toRefs="private"/></ix:resources>')
  tail=doc('b.xhtml',html('<ix:continuation id="end">note</ix:continuation>'))
  docs=[doc('a.xhtml',raw),tail]
  for target,wanted in [('',{'shared'}),('Supplement',{'shared','private'})]:
   result=parse_document_set(docs,selected_concepts(NS),target_name=target)
   footprint=result['document_set']['footnotes']
   self.assertEqual({n['id']for n in footprint['notes']},wanted)
   self.assertEqual({r['footnote_id']for r in footprint['relationships']},wanted)
   self.assertEqual({r['source_fact_id']for r in footprint['relationships']},{result['facts'][0]['source_fact_id']})
   self.assertEqual(footprint['notes'][0]['text'],'Shared note')
   self.assertEqual(footprint['notes'][0]['segments'][-1]['document_uri'],tail['uri'])
  # The default projection must still reject an invalid sibling relationship.
  for marker,replacement,diagnostic in (
   (b'fromRefs="supplement" toRefs="private"',b'fromRefs="missing" toRefs="private"','relationship_endpoints'),
   (b'fromRefs="supplement" toRefs="private"',b'fromRefs="supplement" toRefs="shared"','relationship_duplicate'),
  ):
   bad=doc('a.xhtml',raw.replace(marker,replacement))
   with self.subTest(diagnostic=diagnostic),self.assertRaisesRegex(XBRLError,diagnostic):
    parse_document_set([bad,tail],selected_concepts(NS),target_name='')

 def test_nil_and_fact_kind_conflicts_never_become_zero_or_numeric_facts(self):
  p=parse([doc('a.xhtml',html(numeric('',format='',attrs=' xsi:nil="true"'),resources=True))]);self.assertTrue(p['facts'][0]['nil']);self.assertFalse(selected_financials(p)['history']['revenue'])
  for fact in('<ix:nonNumeric name="g:Revenues" contextRef="D">100</ix:nonNumeric>',numeric().replace(' unitRef="USD"','')):
   with self.assertRaises(XBRLError):parse([doc('a.xhtml',html(fact,resources=True))])
 def test_document_node_value_chain_and_output_limits_fail_closed(self):
  with self.assertRaises(XBRLError):parse(documents()*5)
  for target,value,code in [('MAX_SET_BYTES',1,'byte_budget'),('MAX_NODES',1,'node_budget'),('MAX_VALUE',2,'value_budget'),('MAX_CHAIN',0,'chain_budget'),('MAX_OUTPUT',1,'trace_budget')]:
   with patch('terminal.stocks.inline_set.'+target,value),self.subTest(target=target),self.assertRaisesRegex(XBRLError,code):parse()
 def test_batch_dts_numeric_and_vintage_selection_work_without_network(self):
  from .xbrl_types import PROFILE
  c=FilingCollection('0000320193')
  with patch('socket.socket.connect',side_effect=AssertionError('NO_NETWORK')):r=c.ingest_inline_set_batch([batch()],numeric_profile=PROFILE)
  self.assertEqual(r['filings'],1);view=c.at_acceptance_time('2024-02-02T00:00:00Z');self.assertEqual(view['history']['revenue'][0]['value'],'1234.50');proof=view['selected_input_coverage'][0]['xbrl_coverage']['dts_corroboration'];self.assertFalse(proof['schema_type_validation']);self.assertEqual(proof['numeric_value_validation']['facts'][0]['value_validation'],'VALIDATED_BOUNDED_NUMERIC_PROFILE')
 def test_invalid_later_filing_does_not_publish_partial_batch(self):
  c=FilingCollection('0000320193');first=batch();c.ingest_inline_set_batch([first]);before=c.page();bad=batch();bad['documents'][0]['raw']=b'<malformed'
  with self.assertRaises(ValueError):c.ingest_inline_set_batch([batch(),bad])
  self.assertEqual(c.page(),before)
 def test_amendment_vintage_uses_acceptance_not_collection_order(self):
  c=FilingCollection('0000320193');old=batch();new=batch()
  for document in new['documents']:document['manifest'].update(accession='0000000123-24-000002',form='10-K/A',filed='2024-02-10',accepted_at='2024-02-10T12:00:00Z',amends_accession='0000000123-24-000001')
  new['documents'][0]['raw']=new['documents'][0]['raw'].replace(b'1,234',b'2,234');new['documents'][0]['manifest']['source_sha256']=hashlib.sha256(new['documents'][0]['raw']).hexdigest();c.ingest_inline_set_batch([new,old]);self.assertEqual(c.at_acceptance_time('2024-02-02T00:00:00Z')['history']['revenue'][0]['value'],'1234.50');self.assertEqual(c.at_acceptance_time('2024-02-10T12:00:00Z')['history']['revenue'][0]['value'],'2234.50')
 def test_large_scale_is_explicit_bounded_and_independent_of_legacy_plain_profile(self):
  p=parse([doc('a.xhtml',html(numeric('1.25',format='',attrs=' scale="9"'),resources=True))]);self.assertEqual(p['facts'][0]['value'],'1250000000')
  with self.assertRaises(XBRLError):parse([doc('a.xhtml',html(numeric('1',format='',attrs=' scale="19"'),resources=True))])
 def test_dts_graph_cannot_bind_another_document_set_or_bypass_observed_gate(self):
  from .xbrl_dts import discover_inline_set
  from .xbrl_binding import bind_declarations
  from .xbrl_instance import digest
  p=parse();graph=discover_inline_set(p,batch()['taxonomy_documents']);bad=copy.deepcopy(graph);bad.pop('canonical_sha256');bad['document_set_sha256']='0'*64;bad['canonical_sha256']=digest(bad)
  with self.assertRaisesRegex(XBRLError,'source_scope'):bind_declarations(p,bad)
  q=copy.deepcopy(p);q.pop('canonical_sha256');q['origin']='OBSERVED_OFFICIAL_RESPONSE';q['source']['origin']=q['origin'];q['canonical_sha256']=digest(q)
  with patch('terminal.stocks.xbrl_dts._supplied_documents',side_effect=AssertionError('NO_UNAUTHORIZED_TAXONOMY'))as parser:
   with self.assertRaisesRegex(XBRLError,'not_approved'):discover_inline_set(q,batch()['taxonomy_documents'])
   parser.assert_not_called()
 def test_conflicting_values_keep_actual_source_fact_identifiers(self):
  p=parse([doc('a.xhtml',html(numeric('100')+numeric('101'),resources=True))]);self.assertEqual(set(p['conflicts'][0]['source_fact_ids']),{r['source_fact_id']for r in p['facts']});self.assertFalse(selected_financials(p)['history']['revenue'])
 def test_continuation_limit_applies_to_actual_chain_length(self):
  def chain(count):return '<ix:nonNumeric name="g:AuthoredText" contextRef="D" continuedAt="c0">A</ix:nonNumeric>'+''.join('<ix:continuation id="c'+str(i)+'"'+(' continuedAt="c'+str(i+1)+'"'if i+1<count else'')+'>B</ix:continuation>'for i in range(count))
  self.assertEqual(len(parse([doc('a.xhtml',html(chain(32),resources=True))])['facts'][0]['lexical_value']),33)
  with self.assertRaisesRegex(XBRLError,'chain_budget'):parse([doc('a.xhtml',html(chain(33),resources=True))])
 def test_numeric_profile_requires_explicit_dts_and_preflights_total_bytes(self):
  from .xbrl_types import PROFILE
  e=batch();e['taxonomy_documents']=None;c=FilingCollection('0000320193')
  with self.assertRaisesRegex(XBRLError,'requires_dts'):c.ingest_inline_set_batch([e],numeric_profile=PROFILE)
  with patch('terminal.stocks.xbrl_collection.MAX_BATCH_BYTES',1),patch('terminal.stocks.inline_set.parse_document_set',side_effect=AssertionError('NO_OVER_BUDGET_PARSING'))as parser:
   with self.assertRaisesRegex(XBRLError,'byte_budget'):c.ingest_inline_set_batch([batch()])
   parser.assert_not_called()
 def test_inline_set_accepts_explicit_simple_content_v2_without_promoting_schema_validity(self):
  from .xbrl_types import PROFILE,COMPLEX_PROFILE
  e=batch();document=e['taxonomy_documents'][0];raw=document['raw'].replace(b'<s:schema',('<s:schema xmlns:t="'+NS+'"').encode(),1).replace(b'type="x:monetaryItemType"',b'type="t:RevenueAmount"').replace(b'</s:schema>',b'<s:complexType name="RevenueAmount"><s:simpleContent><s:extension base="x:monetaryItemType"/></s:simpleContent></s:complexType></s:schema>');document.update(raw=raw,sha256=hashlib.sha256(raw).hexdigest())
  c=FilingCollection('0000320193')
  with self.assertRaisesRegex(XBRLError,'type_profile_unsupported'):c.ingest_inline_set_batch([e],numeric_profile=PROFILE)
  self.assertEqual(c.page()['total'],0);c.ingest_inline_set_batch([e],numeric_profile=COMPLEX_PROFILE);view=c.at_acceptance_time('2024-02-02T00:00:00Z');proof=view['selected_input_coverage'][0]['xbrl_coverage']['dts_corroboration'];self.assertFalse(proof['schema_type_validation']);self.assertEqual(proof['numeric_value_validation']['profile'],COMPLEX_PROFILE)
