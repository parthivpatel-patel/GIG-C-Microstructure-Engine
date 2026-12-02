"""Tests for all-ELR issuer statement reconstruction and corpus completeness reporting."""
import hashlib
import unittest
from .xbrl_instance import X, L, XL, I, parse_instance, selected_concepts, XBRLError
from .xbrl_dts import discover
from .xbrl_binding import bind_declarations
from .xbrl_collection import FilingCollection
from .xbrl_issuer_elr_statements import (
    SCHEMA as ELR_SCHEMA,
    reconstruct_issuer_elr_statements,
)
from .xbrl_corpus_completeness import (
    SCHEMA as CORPUS_SCHEMA,
    evaluate_corpus_completeness,
)
from .test_xbrl_instance import manifest, NS

XS = 'http://www.w3.org/2001/XMLSchema'
SCHEMA_URI = 'https://issuer.example/taxonomy/elr.xsd'
PRE_URI = 'https://issuer.example/taxonomy/elr_pre.xml'
LAB_URI = 'https://issuer.example/taxonomy/elr_lab.xml'
INSTANCE_URI = 'https://issuer.example/filing/elr.xml'
ROLE_INC = 'https://issuer.example/role/StatementsOfOperations'
ROLE_CF = 'https://issuer.example/role/CashFlows'
doc = lambda u, raw: {'uri': u, 'raw': raw, 'sha256': hashlib.sha256(raw).hexdigest()}


class ElrAndCorpusTests(unittest.TestCase):
    def test_all_elr_reconstruction_preserves_roletypes_order_and_preferred_labels(self):
        schema = (
            f'<xs:schema xmlns:xs="{XS}" xmlns:xbrli="{X}" xmlns:link="{L}" xmlns:xlink="{XL}" '
            f'xmlns:g="{NS}" targetNamespace="{NS}" elementFormDefault="qualified">'
            f'<xs:annotation><xs:appinfo>'
            f'<link:roleType roleURI="{ROLE_INC}" id="roleInc">'
            f'<link:definition>0010 - Statement - Operations</link:definition>'
            f'<link:usedOn>link:presentationLink</link:usedOn></link:roleType>'
            f'<link:roleType roleURI="{ROLE_CF}" id="roleCf">'
            f'<link:definition>0020 - Statement - Cash Flows</link:definition>'
            f'<link:usedOn>link:presentationLink</link:usedOn></link:roleType>'
            f'<link:linkbaseRef xlink:type="simple" xlink:href="elr_pre.xml" '
            f'xlink:role="http://www.xbrl.org/2003/role/presentationLinkbaseRef" '
            f'xlink:arcrole="http://www.w3.org/1999/xlink/properties/linkbase"/>'
            f'<link:linkbaseRef xlink:type="simple" xlink:href="elr_lab.xml" '
            f'xlink:role="http://www.xbrl.org/2003/role/labelLinkbaseRef" '
            f'xlink:arcrole="http://www.w3.org/1999/xlink/properties/linkbase"/>'
            f'</xs:appinfo></xs:annotation>'
            f'<xs:element name="IncomeAbstract" id="inc_abs" type="xbrli:stringItemType" abstract="true" substitutionGroup="xbrli:item" xbrli:periodType="duration"/>'
            f'<xs:element name="Revenues" id="rev" type="xbrli:monetaryItemType" substitutionGroup="xbrli:item" xbrli:periodType="duration" xbrli:balance="credit"/>'
            f'<xs:element name="CostOfRevenue" id="cor" type="xbrli:monetaryItemType" substitutionGroup="xbrli:item" xbrli:periodType="duration" xbrli:balance="debit"/>'
            f'<xs:element name="NetIncomeLoss" id="ni" type="xbrli:monetaryItemType" substitutionGroup="xbrli:item" xbrli:periodType="duration" xbrli:balance="credit"/>'
            f'<xs:element name="CashAbstract" id="cf_abs" type="xbrli:stringItemType" abstract="true" substitutionGroup="xbrli:item" xbrli:periodType="duration"/>'
            f'<xs:element name="CashAndCashEquivalentsAtCarryingValue" id="cash" type="xbrli:monetaryItemType" substitutionGroup="xbrli:item" xbrli:periodType="instant" xbrli:balance="debit"/>'
            f'</xs:schema>'
        ).encode('utf-8')
        pre = (
            f'<link:linkbase xmlns:link="{L}" xmlns:xlink="{XL}">'
            f'<link:roleRef roleURI="{ROLE_INC}" xlink:type="simple" xlink:href="elr.xsd#roleInc"/>'
            f'<link:roleRef roleURI="{ROLE_CF}" xlink:type="simple" xlink:href="elr.xsd#roleCf"/>'
            f'<link:presentationLink xlink:type="extended" xlink:role="{ROLE_INC}">'
            f'<link:loc xlink:type="locator" xlink:href="elr.xsd#inc_abs" xlink:label="abs"/>'
            f'<link:loc xlink:type="locator" xlink:href="elr.xsd#rev" xlink:label="rev"/>'
            f'<link:loc xlink:type="locator" xlink:href="elr.xsd#cor" xlink:label="cor"/>'
            f'<link:loc xlink:type="locator" xlink:href="elr.xsd#ni" xlink:label="ni"/>'
            f'<link:presentationArc xlink:type="arc" xlink:arcrole="http://www.xbrl.org/2003/arcrole/parent-child" xlink:from="abs" xlink:to="rev" order="1"/>'
            f'<link:presentationArc xlink:type="arc" xlink:arcrole="http://www.xbrl.org/2003/arcrole/parent-child" xlink:from="abs" xlink:to="cor" order="2" preferredLabel="http://www.xbrl.org/2009/role/negatedLabel"/>'
            f'<link:presentationArc xlink:type="arc" xlink:arcrole="http://www.xbrl.org/2003/arcrole/parent-child" xlink:from="abs" xlink:to="ni" order="3" preferredLabel="http://www.xbrl.org/2003/role/totalLabel"/>'
            f'</link:presentationLink>'
            f'<link:presentationLink xlink:type="extended" xlink:role="{ROLE_CF}">'
            f'<link:loc xlink:type="locator" xlink:href="elr.xsd#cf_abs" xlink:label="cf"/>'
            f'<link:loc xlink:type="locator" xlink:href="elr.xsd#cash" xlink:label="cash_b"/>'
            f'<link:loc xlink:type="locator" xlink:href="elr.xsd#cash" xlink:label="cash_e"/>'
            f'<link:presentationArc xlink:type="arc" xlink:arcrole="http://www.xbrl.org/2003/arcrole/parent-child" xlink:from="cf" xlink:to="cash_b" order="1" preferredLabel="http://www.xbrl.org/2003/role/periodStartLabel"/>'
            f'<link:presentationArc xlink:type="arc" xlink:arcrole="http://www.xbrl.org/2003/arcrole/parent-child" xlink:from="cf" xlink:to="cash_e" order="2" preferredLabel="http://www.xbrl.org/2003/role/periodEndLabel"/>'
            f'</link:presentationLink>'
            f'</link:linkbase>'
        ).encode('utf-8')
        lab = (
            f'<link:linkbase xmlns:link="{L}" xmlns:xlink="{XL}">'
            f'<link:labelLink xlink:type="extended" xlink:role="http://www.xbrl.org/2003/role/link">'
            f'<link:loc xlink:type="locator" xlink:href="elr.xsd#rev" xlink:label="rev"/>'
            f'<link:label xlink:type="resource" xlink:label="l_rev" xlink:role="http://www.xbrl.org/2003/role/label" xml:lang="en-US">Net Sales</link:label>'
            f'<link:labelArc xlink:type="arc" xlink:arcrole="http://www.xbrl.org/2003/arcrole/concept-label" xlink:from="rev" xlink:to="l_rev"/>'
            f'<link:loc xlink:type="locator" xlink:href="elr.xsd#cor" xlink:label="cor"/>'
            f'<link:label xlink:type="resource" xlink:label="l_cor" xlink:role="http://www.xbrl.org/2009/role/negatedLabel" xml:lang="en-US">(Cost of Sales)</link:label>'
            f'<link:labelArc xlink:type="arc" xlink:arcrole="http://www.xbrl.org/2003/arcrole/concept-label" xlink:from="cor" xlink:to="l_cor"/>'
            f'</link:labelLink>'
            f'</link:linkbase>'
        ).encode('utf-8')
        inst = (
            f'<xbrli:xbrl xmlns:xbrli="{X}" xmlns:link="{L}" xmlns:xlink="{XL}" '
            f'xmlns:xsi="{I}" xmlns:iso4217="http://www.xbrl.org/2003/iso4217" xmlns:g="{NS}">'
            f'<link:schemaRef xlink:type="simple" xlink:href="{SCHEMA_URI}"/>'
            f'<xbrli:context id="D24"><xbrli:entity><xbrli:identifier scheme="http://www.sec.gov/CIK">0000320193</xbrli:identifier></xbrli:entity>'
            f'<xbrli:period><xbrli:startDate>2024-01-01</xbrli:startDate><xbrli:endDate>2024-12-31</xbrli:endDate></xbrli:period></xbrli:context>'
            f'<xbrli:context id="I24"><xbrli:entity><xbrli:identifier scheme="http://www.sec.gov/CIK">0000320193</xbrli:identifier></xbrli:entity>'
            f'<xbrli:period><xbrli:instant>2024-12-31</xbrli:instant></xbrli:period></xbrli:context>'
            f'<xbrli:unit id="USD"><xbrli:measure>iso4217:USD</xbrli:measure></xbrli:unit>'
            f'<g:Revenues contextRef="D24" unitRef="USD" decimals="0">1000</g:Revenues>'
            f'<g:CostOfRevenue contextRef="D24" unitRef="USD" decimals="0">400</g:CostOfRevenue>'
            f'<g:NetIncomeLoss contextRef="D24" unitRef="USD" decimals="0">600</g:NetIncomeLoss>'
            f'<g:CashAndCashEquivalentsAtCarryingValue contextRef="I24" unitRef="USD" decimals="0">250</g:CashAndCashEquivalentsAtCarryingValue>'
            f'</xbrli:xbrl>'
        ).encode('utf-8')
        docs = [doc(SCHEMA_URI, schema), doc(PRE_URI, pre), doc(LAB_URI, lab)]
        parsed = parse_instance(inst, manifest(inst), selected_concepts(NS))
        dts = discover(inst, INSTANCE_URI, parsed['source']['source_sha256'], docs)
        bound = bind_declarations(parsed, dts)
        out = reconstruct_issuer_elr_statements(bound, dts, docs, label_language='en-US')
        self.assertEqual(out['schema'], ELR_SCHEMA)
        self.assertEqual(out['elr_count'], 2)
        by_role = {e['role_uri']: e for e in out['elrs']}
        inc = by_role[ROLE_INC]
        self.assertEqual(inc['role_type']['definition'], '0010 - Statement - Operations')
        self.assertEqual(inc['status'], 'AVAILABLE')
        hier = inc['hierarchy']
        self.assertEqual([h['depth'] for h in hier], [0, 1, 1, 1])
        self.assertTrue(hier[2]['is_negated_display'])
        self.assertTrue(hier[3]['is_total'])
        self.assertEqual(len(inc['periods']), 1)
        self.assertEqual(inc['periods'][0]['rows'][1]['value'], '1000')
        cf = by_role[ROLE_CF]
        self.assertTrue(cf['hierarchy'][1]['is_period_start'])
        self.assertTrue(cf['hierarchy'][2]['is_period_end'])

    def test_corpus_completeness_complete_missing_amendment_and_mismatch(self):
        raw = (
            f'<xbrli:xbrl xmlns:xbrli="{X}" xmlns:link="{L}" xmlns:xlink="{XL}" '
            f'xmlns:xsi="{I}" xmlns:iso4217="http://www.xbrl.org/2003/iso4217" xmlns:g="{NS}">'
            f'<link:schemaRef xlink:type="simple" xlink:href="{SCHEMA_URI}"/>'
            f'<xbrli:context id="D24"><xbrli:entity><xbrli:identifier scheme="http://www.sec.gov/CIK">0000320193</xbrli:identifier></xbrli:entity>'
            f'<xbrli:period><xbrli:startDate>2024-01-01</xbrli:startDate><xbrli:endDate>2024-12-31</xbrli:endDate></xbrli:period></xbrli:context>'
            f'<xbrli:unit id="USD"><xbrli:measure>iso4217:USD</xbrli:measure></xbrli:unit>'
            f'<g:Revenues contextRef="D24" unitRef="USD" decimals="0">1000</g:Revenues>'
            f'</xbrli:xbrl>'
        ).encode('utf-8')
        m1 = manifest(raw, accession='0000320193-25-000010', form='10-K', filed='2025-02-01', accepted_at='2025-02-01T16:30:00Z')
        m2 = manifest(raw, accession='0000320193-25-000020', form='10-K/A', filed='2025-03-01', accepted_at='2025-03-01T16:30:00Z', amends_accession='0000320193-25-000010')
        col = FilingCollection('0000320193')
        col.ingest_batch([
            {'raw': raw, 'manifest': m1, 'concepts': selected_concepts(NS)},
            {'raw': raw, 'manifest': m2, 'concepts': selected_concepts(NS)},
        ])
        receipt_sha = 'a' * 64
        meta_complete = {
            'cik': '0000320193',
            'receipt_sha256': receipt_sha,
            'filings': [
                {'accession': '0000320193-25-000010', 'form': '10-K', 'filed': '2025-02-01', 'accepted_at': '2025-02-01T16:30:00Z'},
                {'accession': '0000320193-25-000020', 'form': '10-K/A', 'filed': '2025-03-01', 'accepted_at': '2025-03-01T16:30:00Z', 'amends_accession': '0000320193-25-000010'},
                {'accession': '0000320193-25-000099', 'form': '8-K', 'filed': '2025-03-05'},
            ],
        }
        rep = evaluate_corpus_completeness(col, meta_complete, form_family='10-K', start_date='2025-01-01', end_date='2025-12-31')
        self.assertEqual(rep['schema'], CORPUS_SCHEMA)
        self.assertTrue(rep['corpus_complete_for_supplied_metadata'])
        self.assertEqual(rep['present_count'], 2)
        self.assertEqual(rep['missing_count'], 0)
        self.assertEqual(rep['filings'][0]['superseded_by_accessions'], ['0000320193-25-000020'])

        # Missing filing in metadata -> incomplete
        meta_missing = {
            'cik': '0000320193',
            'receipt_sha256': receipt_sha,
            'filings': [
                *meta_complete['filings'],
                {'accession': '0000320193-25-000030', 'form': '10-Q', 'filed': '2025-05-01'},
            ],
        }
        rep_m = evaluate_corpus_completeness(col, meta_missing, form_family='10-K_AND_10-Q')
        self.assertFalse(rep_m['corpus_complete_for_supplied_metadata'])
        self.assertEqual(rep_m['missing_accessions'], ['0000320193-25-000030'])

        # Form mismatch -> AMBIGUOUS_METADATA
        meta_bad = {
            'cik': '0000320193',
            'receipt_sha256': receipt_sha,
            'filings': [
                {'accession': '0000320193-25-000010', 'form': '10-Q', 'filed': '2025-02-01'},
            ],
        }
        rep_b = evaluate_corpus_completeness(col, meta_bad, form_family='10-K_AND_10-Q')
        self.assertFalse(rep_b['corpus_complete_for_supplied_metadata'])
        self.assertEqual(rep_b['ambiguous_accessions'], ['0000320193-25-000010'])

    def test_product_layer_corpus_completeness_and_analyze_dispatch(self):
        from .service import StockWorkspace
        from .financial_intelligence_product import company_corpus_completeness, admitted_filing_analysis
        raw = (
            f'<xbrli:xbrl xmlns:xbrli="{X}" xmlns:link="{L}" xmlns:xlink="{XL}" '
            f'xmlns:xsi="{I}" xmlns:iso4217="http://www.xbrl.org/2003/iso4217" xmlns:g="{NS}">'
            f'<link:schemaRef xlink:type="simple" xlink:href="{SCHEMA_URI}"/>'
            f'<xbrli:context id="D24"><xbrli:entity><xbrli:identifier scheme="http://www.sec.gov/CIK">0000320193</xbrli:identifier></xbrli:entity>'
            f'<xbrli:period><xbrli:startDate>2024-01-01</xbrli:startDate><xbrli:endDate>2024-12-31</xbrli:endDate></xbrli:period></xbrli:context>'
            f'<xbrli:unit id="USD"><xbrli:measure>iso4217:USD</xbrli:measure></xbrli:unit>'
            f'<g:Revenues contextRef="D24" unitRef="USD" decimals="0">1000</g:Revenues>'
            f'</xbrli:xbrl>'
        ).encode('utf-8')
        ws = StockWorkspace()
        col = FilingCollection('0000320193')
        col.ingest_batch([{'raw': raw, 'manifest': manifest(raw, accession='0000320193-25-000010', form='10-K', filed='2025-02-01', accepted_at='2025-02-01T16:30:00Z'), 'concepts': selected_concepts(NS)}])
        ws.xbrl_collections['AAPL'] = col
        col_sha = col.page()['collection_sha256']
        meta = {
            'cik': '0000320193',
            'receipt_sha256': 'b' * 64,
            'filings': [{'accession': '0000320193-25-000010', 'form': '10-K', 'filed': '2025-02-01', 'accepted_at': '2025-02-01T16:30:00Z'}],
        }
        rep = company_corpus_completeness(ws, 'AAPL', meta, form_family='10-K', expected_collection_sha256=col_sha)
        self.assertTrue(rep['corpus_complete_for_supplied_metadata'])
        via_analyze = admitted_filing_analysis(
            ws, 'AAPL', None, '10-K', 'corpus',
            expected_collection_sha256=col_sha, submissions_metadata=meta, form_family='10-K',
        )
        self.assertEqual(via_analyze['sha256'], rep['sha256'])


if __name__ == '__main__':
    unittest.main()
