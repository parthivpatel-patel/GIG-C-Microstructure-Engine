"""Authored Registry3 numeric expectations; no provider or conformance-corpus claim."""
import unittest
from decimal import localcontext
from unittest.mock import patch
from .test_inline_set import doc,html,numeric
from .test_xbrl_instance import NS
from .inline_set import (parse_document_set, TRANSFORMATION_PROFILE, ZERO_DASHES,
                         MODERN_REGISTRIES, SCALAR_TRANSFORMATION_PROFILE,
                         SHORT_YEAR_TRANSFORMATION_PROFILE, SEC_TRANSFORMATION_PROFILE,
                         SEC_TRANSFORMS, TRANSFORMS)
from .xbrl_instance import selected_concepts,XBRLError
from .xbrl_collection import FilingCollection

def parse(text,format='ixt:numdotdecimal',attrs='',profile=TRANSFORMATION_PROFILE):
 return parse_document_set([doc('a.xhtml',html(numeric(text,format=format,attrs=attrs),resources=True))],selected_concepts(NS),transformation_profile=profile)

class RegistryNumeric(unittest.TestCase):
 def test_modern_short_year_dates_retain_original_and_exact_normalized_lexical_value(self):
  cases=[
   ('date-month-day-year','2/29/00','2000-02-29'),
   ('date-day-month-year','28-2-1','2001-02-28'),
   ('date-year-month-day','99/12/31','2099-12-31'),
   ('date-monthname-day-year-en','February 29th, 4','2004-02-29'),
   ('date-day-monthname-year-en','31 DEC 99','2099-12-31'),
   ('date-monthname-year-en','Mar 1','2001-03'),
   ('date-year-monthname-en','0 January','2000-01'),
   ('date-year-monthname-en','99 DEC','2099-12'),
   ('date-month-year','3/00','2000-03'),
   ('date-year-month','9/12','2009-12'),
  ]
  for registry in MODERN_REGISTRIES:
   for transform,lexical,expected in cases:
    raw=html('<ix:nonNumeric name="g:AuthoredDate" contextRef="D" format="ixt:'+transform+'">'+lexical+'</ix:nonNumeric>',resources=True)
    raw=raw.replace(TRANSFORMS.encode(),registry.encode())
    source=[doc('date.xhtml',raw)]
    with self.subTest(registry=registry,transform=transform):
     parsed=parse_document_set(source,selected_concepts(NS),transformation_profile=SHORT_YEAR_TRANSFORMATION_PROFILE)
     trace=parsed['document_set']['facts'][0]
     self.assertEqual((trace['extracted_text'],trace['transformed_lexical']),(lexical,expected))
     self.assertEqual(parsed['facts'][0]['lexical_value'],expected)
     with self.assertRaisesRegex(XBRLError,'lexical_subset'):
      parse_document_set(source,selected_concepts(NS),transformation_profile=SCALAR_TRANSFORMATION_PROFILE)

 def test_short_year_profile_rejects_invalid_dates_three_digits_and_legacy_short_year(self):
  for registry,transform,lexical in (
      (MODERN_REGISTRIES[1],'date-month-day-year','2/29/01'),
      (MODERN_REGISTRIES[1],'date-month-day-year','1/1/001'),
      (MODERN_REGISTRIES[1],'date-year-month','0000/2'),
      (MODERN_REGISTRIES[1],'date-year-monthname-en','099 DEC'),
      (MODERN_REGISTRIES[1],'date-year-monthname-en','99 Notamonth'),
      (TRANSFORMS,'datemonthdayyear','1/1/23')):
   raw=html('<ix:nonNumeric name="g:AuthoredDate" contextRef="D" format="ixt:'+transform+'">'+lexical+'</ix:nonNumeric>',resources=True)
   with self.subTest(lexical=lexical), self.assertRaisesRegex(XBRLError,'lexical_subset'):
    parse_document_set([doc('date.xhtml',raw.replace(TRANSFORMS.encode(),registry.encode()))],
                       selected_concepts(NS),transformation_profile=SHORT_YEAR_TRANSFORMATION_PROFILE)

 def test_xml_collapse_and_space_nbsp_grouping_preserve_exact_output(self):
  for lexical,format in [(' 1\t234.50\n','ixt:numdotdecimal'),('1\u00a0234.50','ixt:numdotdecimal'),('1\t234,50','ixt:numcommadecimal'),('1\u00a0234,50','ixt:numcommadecimal')]:
   p=parse(lexical,format);self.assertEqual(p['facts'][0]['value'],'1234.50');self.assertEqual(p['document_set']['transformation_profile'],TRANSFORMATION_PROFILE)
 def test_indian_grouping_and_scale_are_exact_under_low_decimal_precision(self):
  with localcontext()as c:
   c.prec=2
   for lexical in('1,23,45,678.90','1 23 45 678.90','1\u00a023\u00a045\u00a0678.90','12345678.90'):
    self.assertEqual(parse(lexical,'ixt:numdotdecimalin',attrs=' scale="3" sign="-"')['facts'][0]['value'],'-12345678900')
 def test_supported_registered_dash_characters_and_only_reported_dash_become_zero(self):
  for char in ZERO_DASHES:self.assertEqual(parse(' \t'+char+'\n','ixt:zerodash')['facts'][0]['value'],'0')
  for text in('', '--', '−', '\u00a0-', 'N/A', '0'):
   with self.assertRaisesRegex(XBRLError,'lexical_subset'):parse(text,'ixt:zerodash')
 def test_original_text_format_and_raw_source_segments_are_retained(self):
  p=parse('<span>1</span> 23 456.70','ixt:numdotdecimalin');trace=p['document_set']['facts'][0]
  self.assertEqual(trace['extracted_text'],'1 23 456.70');self.assertEqual(trace['transformed_lexical'],'123456.70');self.assertEqual(trace['format'],'{http://www.xbrl.org/inlineXBRL/transformation/2015-02-26}numdotdecimalin');self.assertEqual(trace['segments'],p['facts'][0]['inline_source_segments'])
 def test_legacy_refuses_new_functions_and_new_group_separators(self):
  for text,format in [('-','ixt:zerodash'),('1,23,456','ixt:numdotdecimalin'),('1 234','ixt:numdotdecimal')]:
   with self.assertRaises(XBRLError):parse(text,format,profile=None)
  p=parse('1,234.50',profile=None);self.assertNotIn('transformation_profile',p['document_set'])
 def test_wrong_namespace_unknown_transform_and_profile_fail_closed(self):
  for format in('g:zerodash','ixt:invented'):
   with self.assertRaisesRegex(XBRLError,'transform_unsupported'):parse('-',format)
  for profile in('invented',True):
   with self.assertRaisesRegex(XBRLError,'profile_unsupported'):parse('1',profile=profile)
 def test_signed_exponent_unicode_digits_and_invalid_grouping_reject(self):
  for lexical,format in [('-1,234','ixt:numdotdecimal'),('+1,234','ixt:numdotdecimal'),('1e3','ixt:numdotdecimal'),('１２３','ixt:numdotdecimal'),('1,23.4','ixt:numdotdecimal'),('123,45,678','ixt:numdotdecimalin'),('1,2,345','ixt:numdotdecimalin'),('1 23','ixt:numdotdecimal'),('123.','ixt:numdotdecimal')]:
   with self.subTest(lexical=lexical),self.assertRaisesRegex(XBRLError,'lexical_subset'):parse(lexical,format)
 def test_nil_never_becomes_reported_zero_and_transform_is_disallowed(self):
  with self.assertRaisesRegex(XBRLError,'nil_transform'):parse('-','ixt:zerodash',attrs=' xsi:nil="true"')
  p=parse('',format='',attrs=' xsi:nil="true"');self.assertTrue(p['facts'][0]['nil']);self.assertIsNone(p['facts'][0]['value'])
 def test_mixed_registered_group_separators_are_not_sorted_or_reinterpreted(self):
  self.assertEqual(parse('1,234 567\u00a0890.10')['facts'][0]['value'],'1234567890.10')
  self.assertEqual(parse('12,34 567.80','ixt:numdotdecimalin')['facts'][0]['value'],'1234567.80')
 def test_source_and_output_limits_remain_enforced(self):
  with patch('terminal.stocks.inline_set.MAX_VALUE',4),self.assertRaisesRegex(XBRLError,'value_budget'):parse('1,234')
  with self.assertRaisesRegex(XBRLError,'inline_plain_numeric_profile'):parse('9'*65)
  with patch('terminal.stocks.inline_set.MAX_OUTPUT',32),self.assertRaises(XBRLError):parse('-',format='ixt:zerodash')
 def test_new_profile_keeps_existing_function_values_equal(self):
  for text,format in [('1,234.50','ixt:numdotdecimal'),('1.234,50','ixt:numcommadecimal'),('1234.50','')]:
   self.assertEqual(parse(text,format)['facts'][0]['value'],parse(text,format,profile=None)['facts'][0]['value'])

 def test_collection_propagates_profile_and_bad_later_set_is_atomic(self):
  c=FilingCollection('0000320193');entry={'documents':[doc('a.xhtml',html(numeric('1,23,456.70',format='ixt:numdotdecimalin'),resources=True))],'concepts':selected_concepts(NS),'taxonomy_documents':None}
  c.ingest_inline_set_batch([entry],transformation_profile=TRANSFORMATION_PROFILE)
  filing=next(iter(c._filings.values()));self.assertEqual(filing['facts'][0]['value'],'123456.70');before=c.page()
  bad={'documents':[doc('b.xhtml',html(numeric('--',format='ixt:zerodash'),resources=True))],'concepts':selected_concepts(NS),'taxonomy_documents':None}
  with self.assertRaises(XBRLError):c.ingest_inline_set_batch([entry,bad],transformation_profile=TRANSFORMATION_PROFILE)
  self.assertEqual(c.page(),before)
  with self.assertRaisesRegex(XBRLError,'profile_unsupported'):c.ingest_inline_set_batch([entry],transformation_profile='unknown')

 def test_sec_ixt_nonnumeric_transforms_and_profile_gating(self):
  cases=[
   ('boolballotbox','\u2610','false'),
   ('boolballotbox','\u2611','true'),
   ('boolballotbox','\u2612','true'),
   ('yesnoballotbox','\u2610','No'),
   ('yesnoballotbox','\u2611','Yes'),
   ('duryear','-22.3456','-P22Y4M4D'),
   ('duryear','0','P0D'),
   ('durmonth','22.3456','P22M10D'),
   ('durweek','2','P14D'),
   ('durweek','0','P0D'),
   ('durday','0.000001','P0D'),
   ('durday','1.5','P1DT12H'),
   ('durhour','2.5','PT2H30M'),
   ('durwordsen','Five years, two months','P5Y2M'),
   ('durwordsen','9 years, 2 months and 3 days','P9Y2M3D'),
   ('datequarterend','3rd quarter, 1999','1999-09-30'),
   ('datequarterend','Q1 2024','2024-03-31'),
   ('datequarterend','2024 Q4','2024-12-31'),
   ('entityfilercategoryen','Non-Accelerated Filer','Non-accelerated Filer'),
   ('entityfilercategoryen','Large Accelerated Filer','Large Accelerated Filer'),
   ('exchnameen','The New York Stock Exchange','NYSE'),
   ('exchnameen','The Nasdaq Stock Market LLC','NASDAQ'),
   ('stateprovnameen','California','CA'),
   ('stateprovnameen','Ontario','ON'),
   ('countrynameen','United States of America','US'),
   ('edgarprovcountryen','Ontario','A6'),
   ('edgarprovcountryen','Delaware','DE'),
  ]
  for transform,lexical,expected in cases:
   raw=html('<ix:nonNumeric name="g:AuthoredText" contextRef="D" format="ixtsec:'+transform+'">'+lexical+'</ix:nonNumeric>',resources=True)
   raw=raw.replace(b'xmlns:ixt=',f'xmlns:ixtsec="{SEC_TRANSFORMS}" xmlns:ixt='.encode())
   source=[doc('sec.xhtml',raw)]
   with self.subTest(transform=transform,lexical=lexical):
    parsed=parse_document_set(source,selected_concepts(NS),transformation_profile=SEC_TRANSFORMATION_PROFILE)
    self.assertEqual(parsed['facts'][0]['lexical_value'],expected)
    self.assertEqual(parsed['document_set']['transformation_profile'],SEC_TRANSFORMATION_PROFILE)
    with self.assertRaisesRegex(XBRLError,'transform_unsupported'):
     parse_document_set(source,selected_concepts(NS),transformation_profile=SHORT_YEAR_TRANSFORMATION_PROFILE)
  for transform,bad in (('boolballotbox','X'),('duryear','abc'),('durwordsen','five widgets'),
                        ('datequarterend','5th quarter 2024'),('exchnameen','Unknown Exchange'),
                        ('stateprovnameen','Atlantis'),('entityfilercategoryen','Small Filer')):
   raw=html('<ix:nonNumeric name="g:AuthoredText" contextRef="D" format="ixtsec:'+transform+'">'+bad+'</ix:nonNumeric>',resources=True)
   raw=raw.replace(b'xmlns:ixt=',f'xmlns:ixtsec="{SEC_TRANSFORMS}" xmlns:ixt='.encode())
   with self.subTest(bad_transform=transform,bad=bad), self.assertRaisesRegex(XBRLError,'lexical_subset'):
    parse_document_set([doc('bad.xhtml',raw)],selected_concepts(NS),transformation_profile=SEC_TRANSFORMATION_PROFILE)

 def test_sec_numwordsen_numeric_and_fraction_components(self):
  for lexical,attrs,expected in (
      ('zero','','0'),
      ('none','','0'),
      ('nineteen hundred forty-four','','1944'),
      ('two hundred and fifty thousand',' scale="3" sign="-"','-250000000'),
  ):
   raw=html(numeric(lexical,format='ixtsec:numwordsen',attrs=attrs),resources=True)
   raw=raw.replace(b'xmlns:ixt=',f'xmlns:ixtsec="{SEC_TRANSFORMS}" xmlns:ixt='.encode())
   parsed=parse_document_set([doc('num.xhtml',raw)],selected_concepts(NS),transformation_profile=SEC_TRANSFORMATION_PROFILE)
   self.assertEqual(parsed['facts'][0]['value'],expected)
  frac=('<ix:fraction name="g:Fraction" contextRef="D" unitRef="USD" id="f">'
        '<ix:numerator format="ixtsec:numwordsen">six</ix:numerator>/'
        '<ix:denominator format="ixtsec:numwordsen">four</ix:denominator></ix:fraction>')
  raw=html(frac+numeric('1'),resources=True).replace(b'xmlns:ixt=',f'xmlns:ixtsec="{SEC_TRANSFORMS}" xmlns:ixt='.encode())
  parsed=parse_document_set([doc('frac.xhtml',raw)],selected_concepts(NS),transformation_profile=SEC_TRANSFORMATION_PROFILE)
  self.assertEqual(parsed['unsupported_nodes'][0]['exact_value'],{'numerator':'3','denominator':'2'})
  for bad in ('','minus five','thousand','one point five','forty zillion'):
   raw=html(numeric(bad,format='ixtsec:numwordsen'),resources=True).replace(b'xmlns:ixt=',f'xmlns:ixtsec="{SEC_TRANSFORMS}" xmlns:ixt='.encode())
   with self.subTest(bad=bad), self.assertRaisesRegex(XBRLError,'lexical_subset'):
    parse_document_set([doc('bad.xhtml',raw)],selected_concepts(NS),transformation_profile=SEC_TRANSFORMATION_PROFILE)

 def test_modern_locale_monthname_dates_in_v5(self):
  cases=[
   ('date-day-monthname-year-fr','1er février 2024','2024-02-01'),
   ('date-day-monthname-fr','29 fév','--02-29'),
   ('date-monthname-year-fr','décembre 25','2025-12'),
   ('date-day-monthname-year-de','31. März 2023','2023-03-31'),
   ('date-year-monthname-de','2024 Okt','2024-10'),
   ('date-day-monthname-year-es','15 septiembre 24','2024-09-15'),
   ('date-monthname-year-es','enero 2025','2025-01'),
  ]
  for transform,lexical,expected in cases:
   raw=html('<ix:nonNumeric name="g:AuthoredDate" contextRef="D" format="ixt:'+transform+'">'+lexical+'</ix:nonNumeric>',resources=True)
   raw=raw.replace(TRANSFORMS.encode(),MODERN_REGISTRIES[1].encode())
   parsed=parse_document_set([doc('loc.xhtml',raw)],selected_concepts(NS),transformation_profile=SEC_TRANSFORMATION_PROFILE)
   self.assertEqual(parsed['facts'][0]['lexical_value'],expected)
  bad_raw=html('<ix:nonNumeric name="g:AuthoredDate" contextRef="D" format="ixt:date-day-monthname-year-fr">31 février 2024</ix:nonNumeric>',resources=True)
  bad_raw=bad_raw.replace(TRANSFORMS.encode(),MODERN_REGISTRIES[1].encode())
  with self.assertRaisesRegex(XBRLError,'lexical_subset'):
   parse_document_set([doc('bad.xhtml',bad_raw)],selected_concepts(NS),transformation_profile=SEC_TRANSFORMATION_PROFILE)

 def test_nested_fraction_outer_nil_and_cross_target_fail_closed(self):
  inner='<ix:fraction name="g:Fraction" contextRef="D" unitRef="USD" id="inner"><ix:numerator>1</ix:numerator><ix:denominator>2</ix:denominator></ix:fraction>'
  outer_nil='<ix:fraction name="g:Fraction" contextRef="D" unitRef="USD" id="outer" xsi:nil="true">'+inner+'</ix:fraction>'
  with self.assertRaisesRegex(XBRLError,'nested_fraction_nil'):
   parse_document_set([doc('nil.xhtml',html(outer_nil,resources=True))],selected_concepts(NS))
  inner_t='<ix:fraction name="g:Fraction" contextRef="D" unitRef="USD" id="inner" target="alt"><ix:numerator>1</ix:numerator><ix:denominator>2</ix:denominator></ix:fraction>'
  outer_t='<ix:fraction name="g:Fraction" contextRef="D" unitRef="USD" id="outer" target="main">'+inner_t+'</ix:fraction>'
  with self.assertRaisesRegex(XBRLError,'nested_fraction_target'):
   parse_document_set([doc('tgt.xhtml',html(outer_t,resources=True))],selected_concepts(NS),target_name='main')

