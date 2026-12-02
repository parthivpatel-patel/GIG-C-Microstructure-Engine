"""Tests for V5 complex typed-domain sequences, XDT 1.0 s-equal2, and V24 DRS."""
import copy
import unittest
from .xbrl_instance import X, L, XL, I, parse_instance, selected_concepts, XBRLError
from .xbrl_dts import discover
from .xbrl_binding import bind_declarations
from .xbrl_typed_complex import (
    COMPLEX_TYPED_PROFILE,
    check_typed_contexts_complex,
)
from .xbrl_mixed_cross_role import (
    COMPLEX_TYPED_CROSS_PLACEMENT_PROFILE,
    corroborate_mixed_cross_role,
    validate_mixed_cross_role_result,
)
import hashlib
from .test_xbrl_instance import manifest, NS
doc = lambda u, raw: {'uri': u, 'raw': raw, 'sha256': hashlib.sha256(raw).hexdigest()}

D = 'http://xbrl.org/2005/xbrldt'
DI = 'http://xbrl.org/2006/xbrldi'
XS = 'http://www.w3.org/2001/XMLSchema'
SCHEMA_URI = 'https://issuer.example/taxonomy/complex.xsd'
DEF_URI = 'https://issuer.example/taxonomy/complex_def.xml'
INSTANCE_URI = 'https://issuer.example/filing/complex.xml'
ROLE_A = 'https://issuer.example/role/baseA'
ROLE_B = 'https://issuer.example/role/baseB'
BASE_URI = 'https://issuer.example/filing/instance.xml'


def _build_schema(extra_types='', extra_elements='', linkbase_href=None, element_form='qualified'):
    appinfo = ''
    if linkbase_href:
        appinfo = (
            f'<xs:annotation><xs:appinfo>'
            f'<link:roleType roleURI="{ROLE_A}" id="roleA">'
            f'<link:definition>Base A</link:definition>'
            f'<link:usedOn>link:definitionLink</link:usedOn></link:roleType>'
            f'<link:roleType roleURI="{ROLE_B}" id="roleB">'
            f'<link:definition>Base B</link:definition>'
            f'<link:usedOn>link:definitionLink</link:usedOn></link:roleType>'
            f'<link:linkbaseRef xlink:type="simple" xlink:href="{linkbase_href}" '
            f'xlink:role="http://www.xbrl.org/2003/role/definitionLinkbaseRef" '
            f'xlink:arcrole="http://www.w3.org/1999/xlink/properties/linkbase"/>'
            f'</xs:appinfo></xs:annotation>'
        )
    return (
        f'<xs:schema xmlns:xs="{XS}" xmlns:xbrli="{X}" xmlns:xbrldt="{D}" '
        f'xmlns:link="{L}" xmlns:xlink="{XL}" xmlns:g="{NS}" '
        f'targetNamespace="{NS}" elementFormDefault="{element_form}">'
        f'{appinfo}'
        f'<xs:element name="Revenues" id="rev" type="xbrli:monetaryItemType" '
        f'substitutionGroup="xbrli:item" xbrli:periodType="duration" xbrli:balance="credit"/>'
        f'{extra_types}{extra_elements}</xs:schema>'
    ).encode('utf-8')


def _build_instance(contexts_xml, facts_xml, extra_ns=''):
    return (
        f'<xbrli:xbrl xmlns:xbrli="{X}" xmlns:link="{L}" xmlns:xlink="{XL}" '
        f'xmlns:xsi="{I}" xmlns:xbrldi="{DI}" xmlns:iso4217="http://www.xbrl.org/2003/iso4217" '
        f'xmlns:g="{NS}" {extra_ns}>'
        f'<link:schemaRef xlink:type="simple" xlink:href="{SCHEMA_URI}"/>'
        f'{contexts_xml}'
        f'<xbrli:unit id="USD"><xbrli:measure>iso4217:USD</xbrli:measure></xbrli:unit>'
        f'{facts_xml}</xbrli:xbrl>'
    ).encode('utf-8')


class ComplexTypedAndV24Tests(unittest.TestCase):
    def _bind(self, raw_instance, docs):
        parsed = parse_instance(raw_instance, manifest(raw_instance), selected_concepts(NS))
        dts = discover(raw_instance, INSTANCE_URI, parsed['source']['source_sha256'], docs)
        return bind_declarations(parsed, dts), dts

    def test_complex_sequence_named_and_anonymous_and_s_equal2(self):
        schema = _build_schema(
            extra_types=(
                '<xs:complexType name="LoanKeyType">'
                '<xs:sequence>'
                '<xs:element name="Code" type="xs:string"/>'
                '<xs:element name="Rate" type="xs:decimal"/>'
                '<xs:element name="Active" type="xs:boolean" minOccurs="0"/>'
                '<xs:element name="Stamp" type="xs:dateTime" minOccurs="0" nillable="true"/>'
                '</xs:sequence></xs:complexType>'
            ),
            extra_elements=(
                '<xs:element name="LoanKey" id="loan_key" type="g:LoanKeyType" nillable="true"/>'
                f'<xs:element name="LoanAxis" id="loan_axis" abstract="true" '
                f'substitutionGroup="xbrldt:dimensionItem" xbrli:periodType="duration" '
                f'xbrldt:typedDomainRef="#loan_key"/>'
                '<xs:element name="AnonKey" id="anon_key">'
                '<xs:complexType><xs:sequence>'
                '<xs:element name="Tag" type="xs:QName"/>'
                '</xs:sequence></xs:complexType></xs:element>'
                f'<xs:element name="AnonAxis" id="anon_axis" abstract="true" '
                f'substitutionGroup="xbrldt:dimensionItem" xbrli:periodType="duration" '
                f'xbrldt:typedDomainRef="#anon_key"/>'
            ),
        )
        ctx_xml = (
            '<xbrli:context id="C1"><xbrli:entity><xbrli:identifier scheme="http://www.sec.gov/CIK">0000320193</xbrli:identifier>'
            '<xbrli:segment><xbrldi:typedMember dimension="g:LoanAxis">'
            '<g:LoanKey><g:Code>L-1</g:Code><g:Rate>01.50</g:Rate><g:Active>true</g:Active>'
            '<g:Stamp>2024-01-01T12:00:00Z</g:Stamp></g:LoanKey>'
            '</xbrldi:typedMember>'
            '<xbrldi:typedMember dimension="g:AnonAxis">'
            '<g:AnonKey><g:Tag xmlns:p1="urn:ex:code">p1:Alpha</g:Tag></g:AnonKey>'
            '</xbrldi:typedMember></xbrli:segment></xbrli:entity>'
            '<xbrli:period><xbrli:startDate>2024-01-01</xbrli:startDate><xbrli:endDate>2024-12-31</xbrli:endDate></xbrli:period></xbrli:context>'
            '<xbrli:context id="C2"><xbrli:entity><xbrli:identifier scheme="http://www.sec.gov/CIK">0000320193</xbrli:identifier>'
            '<xbrli:segment><xbrldi:typedMember dimension="g:LoanAxis">'
            '<g:LoanKey><g:Code>L-1</g:Code><g:Rate>1.5</g:Rate><g:Active>1</g:Active>'
            '<g:Stamp>2024-01-01T07:00:00-05:00</g:Stamp></g:LoanKey>'
            '</xbrldi:typedMember>'
            '<xbrldi:typedMember dimension="g:AnonAxis">'
            '<g:AnonKey><g:Tag xmlns:p2="urn:ex:code">p2:Alpha</g:Tag></g:AnonKey>'
            '</xbrldi:typedMember></xbrli:segment></xbrli:entity>'
            '<xbrli:period><xbrli:startDate>2024-01-01</xbrli:startDate><xbrli:endDate>2024-12-31</xbrli:endDate></xbrli:period></xbrli:context>'
            '<xbrli:context id="C3"><xbrli:entity><xbrli:identifier scheme="http://www.sec.gov/CIK">0000320193</xbrli:identifier>'
            '<xbrli:segment><xbrldi:typedMember dimension="g:LoanAxis">'
            '<g:LoanKey xsi:nil="true"/>'
            '</xbrldi:typedMember></xbrli:segment></xbrli:entity>'
            '<xbrli:period><xbrli:startDate>2024-01-01</xbrli:startDate><xbrli:endDate>2024-12-31</xbrli:endDate></xbrli:period></xbrli:context>'
        )
        facts_xml = (
            '<g:Revenues contextRef="C1" unitRef="USD" decimals="0">100</g:Revenues>'
            '<g:Revenues contextRef="C2" unitRef="USD" decimals="0">100</g:Revenues>'
            '<g:Revenues contextRef="C3" unitRef="USD" decimals="0">50</g:Revenues>'
        )
        raw = _build_instance(ctx_xml, facts_xml)
        docs = [doc(SCHEMA_URI, schema)]
        bound, dts = self._bind(raw, docs)
        diag = check_typed_contexts_complex(bound, dts, docs)
        self.assertEqual(diag['profile'], COMPLEX_TYPED_PROFILE)
        self.assertEqual(diag['status'], 'VALIDATED_SUPPORTED_TYPED_MEMBERS')
        self.assertEqual(diag['unsupported_member_count'], 0)
        self.assertEqual(len(diag['typed_context_equivalences']), 1)
        self.assertEqual(diag['typed_context_equivalences'][0]['context_ids'], ['C1', 'C2'])

    def test_complex_sequence_violations_and_unsupported_xsd_fail_closed(self):
        schema = _build_schema(
            extra_types=(
                '<xs:complexType name="PairType">'
                '<xs:sequence>'
                '<xs:element name="A" type="xs:integer"/>'
                '<xs:element name="B" type="xs:string"/>'
                '</xs:sequence></xs:complexType>'
                '<xs:complexType name="ChoiceType">'
                '<xs:choice><xs:element name="X" type="xs:string"/></xs:choice></xs:complexType>'
            ),
            extra_elements=(
                '<xs:element name="Pair" id="pair" type="g:PairType"/>'
                '<xs:element name="PairAxis" id="pair_axis" abstract="true" '
                'substitutionGroup="xbrldt:dimensionItem" xbrli:periodType="duration" '
                'xbrldt:typedDomainRef="#pair"/>'
                '<xs:element name="ChoiceEl" id="choice_el" type="g:ChoiceType"/>'
                '<xs:element name="ChoiceAxis" id="choice_axis" abstract="true" '
                'substitutionGroup="xbrldt:dimensionItem" xbrli:periodType="duration" '
                'xbrldt:typedDomainRef="#choice_el"/>'
            ),
        )
        docs = [doc(SCHEMA_URI, schema)]
        # Missing required child B
        missing_b = _build_instance(
            '<xbrli:context id="C1"><xbrli:entity><xbrli:identifier scheme="http://www.sec.gov/CIK">0000320193</xbrli:identifier>'
            '<xbrli:segment><xbrldi:typedMember dimension="g:PairAxis"><g:Pair><g:A>1</g:A></g:Pair></xbrldi:typedMember></xbrli:segment></xbrli:entity>'
            '<xbrli:period><xbrli:startDate>2024-01-01</xbrli:startDate><xbrli:endDate>2024-12-31</xbrli:endDate></xbrli:period></xbrli:context>',
            '<g:Revenues contextRef="C1" unitRef="USD" decimals="0">10</g:Revenues>',
        )
        bound, dts = self._bind(missing_b, docs)
        with self.assertRaisesRegex(XBRLError, 'min_occurs'):
            check_typed_contexts_complex(bound, dts, docs)

        # Unsupported xs:choice reports UNSUPPORTED cleanly
        choice_inst = _build_instance(
            '<xbrli:context id="C1"><xbrli:entity><xbrli:identifier scheme="http://www.sec.gov/CIK">0000320193</xbrli:identifier>'
            '<xbrli:segment><xbrldi:typedMember dimension="g:ChoiceAxis"><g:ChoiceEl><g:X>hi</g:X></g:ChoiceEl></xbrldi:typedMember></xbrli:segment></xbrli:entity>'
            '<xbrli:period><xbrli:startDate>2024-01-01</xbrli:startDate><xbrli:endDate>2024-12-31</xbrli:endDate></xbrli:period></xbrli:context>',
            '<g:Revenues contextRef="C1" unitRef="USD" decimals="0">10</g:Revenues>',
        )
        bound_c, dts_c = self._bind(choice_inst, docs)
        diag_c = check_typed_contexts_complex(bound_c, dts_c, docs)
        self.assertEqual(diag_c['status'], 'UNSUPPORTED_TYPED_DOMAIN_SEMANTICS')
        self.assertEqual(diag_c['unsupported_member_count'], 1)

    def test_v24_complex_typed_drs_cross_placement_defaults_and_consumer_replay(self):
        schema = _build_schema(
            linkbase_href='complex_def.xml',
            extra_types=(
                '<xs:complexType name="TrancheType">'
                '<xs:sequence>'
                '<xs:element name="Series" type="xs:string"/>'
                '<xs:element name="Rank" type="xs:integer"/>'
                '</xs:sequence></xs:complexType>'
            ),
            extra_elements=(
                '<xs:element name="Tranche" id="tranche" type="g:TrancheType"/>'
                '<xs:element name="TrancheAxis" id="tranche_axis" abstract="true" '
                'substitutionGroup="xbrldt:dimensionItem" xbrli:periodType="duration" '
                'xbrldt:typedDomainRef="#tranche"/>'
                '<xs:element name="RegionAxis" id="region_axis" abstract="true" '
                'substitutionGroup="xbrldt:dimensionItem" xbrli:periodType="duration"/>'
                '<xs:element name="RegionDomain" id="region_dom" type="xbrli:stringItemType" '
                'substitutionGroup="xbrli:item" xbrli:periodType="duration"/>'
                '<xs:element name="US" id="region_us" type="xbrli:stringItemType" '
                'substitutionGroup="xbrli:item" xbrli:periodType="duration"/>'
                '<xs:element name="CubeA" id="cube_a" abstract="true" '
                'substitutionGroup="xbrldt:hypercubeItem" xbrli:periodType="duration"/>'
                '<xs:element name="CubeB" id="cube_b" abstract="true" '
                'substitutionGroup="xbrldt:hypercubeItem" xbrli:periodType="duration"/>'
            ),
        )
        def_lb = (
            f'<link:linkbase xmlns:link="{L}" xmlns:xlink="{XL}" xmlns:xbrldt="{D}">'
            f'<link:roleRef roleURI="{ROLE_A}" xlink:type="simple" xlink:href="complex.xsd#roleA"/>'
            f'<link:roleRef roleURI="{ROLE_B}" xlink:type="simple" xlink:href="complex.xsd#roleB"/>'
            # Role A: scenario hypercube requiring RegionAxis (fails when RegionAxis is reported in segment!)
            f'<link:definitionLink xlink:type="extended" xlink:role="{ROLE_A}">'
            f'<link:loc xlink:type="locator" xlink:href="complex.xsd#rev" xlink:label="rev"/>'
            f'<link:loc xlink:type="locator" xlink:href="complex.xsd#cube_a" xlink:label="ca"/>'
            f'<link:loc xlink:type="locator" xlink:href="complex.xsd#region_axis" xlink:label="ra"/>'
            f'<link:loc xlink:type="locator" xlink:href="complex.xsd#region_dom" xlink:label="rd"/>'
            f'<link:loc xlink:type="locator" xlink:href="complex.xsd#region_us" xlink:label="us"/>'
            f'<link:definitionArc xlink:type="arc" xlink:arcrole="http://xbrl.org/int/dim/arcrole/all" xlink:from="rev" xlink:to="ca" xbrldt:closed="true" xbrldt:contextElement="scenario"/>'
            f'<link:definitionArc xlink:type="arc" xlink:arcrole="http://xbrl.org/int/dim/arcrole/hypercube-dimension" xlink:from="ca" xlink:to="ra"/>'
            f'<link:definitionArc xlink:type="arc" xlink:arcrole="http://xbrl.org/int/dim/arcrole/dimension-domain" xlink:from="ra" xlink:to="rd"/>'
            f'<link:definitionArc xlink:type="arc" xlink:arcrole="http://xbrl.org/int/dim/arcrole/domain-member" xlink:from="rd" xlink:to="us"/>'
            f'<link:loc xlink:type="locator" xlink:href="complex.xsd#region_axis" xlink:label="ra_def"/>'
            f'<link:loc xlink:type="locator" xlink:href="complex.xsd#region_dom" xlink:label="rd_def"/>'
            f'<link:definitionArc xlink:type="arc" xlink:arcrole="http://xbrl.org/int/dim/arcrole/dimension-default" xlink:from="ra_def" xlink:to="rd_def"/>'
            f'</link:definitionLink>'
            # Role B: segment hypercube requiring RegionAxis + complex TrancheAxis (succeeds!)
            f'<link:definitionLink xlink:type="extended" xlink:role="{ROLE_B}">'
            f'<link:loc xlink:type="locator" xlink:href="complex.xsd#rev" xlink:label="rev"/>'
            f'<link:loc xlink:type="locator" xlink:href="complex.xsd#cube_b" xlink:label="cb"/>'
            f'<link:loc xlink:type="locator" xlink:href="complex.xsd#region_axis" xlink:label="ra"/>'
            f'<link:loc xlink:type="locator" xlink:href="complex.xsd#tranche_axis" xlink:label="ta"/>'
            f'<link:loc xlink:type="locator" xlink:href="complex.xsd#region_dom" xlink:label="rd"/>'
            f'<link:loc xlink:type="locator" xlink:href="complex.xsd#region_us" xlink:label="us"/>'
            f'<link:definitionArc xlink:type="arc" xlink:arcrole="http://xbrl.org/int/dim/arcrole/all" xlink:from="rev" xlink:to="cb" xbrldt:closed="true" xbrldt:contextElement="segment"/>'
            f'<link:definitionArc xlink:type="arc" xlink:arcrole="http://xbrl.org/int/dim/arcrole/hypercube-dimension" xlink:from="cb" xlink:to="ra"/>'
            f'<link:definitionArc xlink:type="arc" xlink:arcrole="http://xbrl.org/int/dim/arcrole/hypercube-dimension" xlink:from="cb" xlink:to="ta"/>'
            f'<link:definitionArc xlink:type="arc" xlink:arcrole="http://xbrl.org/int/dim/arcrole/dimension-domain" xlink:from="ra" xlink:to="rd"/>'
            f'<link:definitionArc xlink:type="arc" xlink:arcrole="http://xbrl.org/int/dim/arcrole/domain-member" xlink:from="rd" xlink:to="us"/>'
            f'</link:definitionLink>'
            f'</link:linkbase>'
        ).encode('utf-8')
        raw = _build_instance(
            '<xbrli:context id="C1"><xbrli:entity><xbrli:identifier scheme="http://www.sec.gov/CIK">0000320193</xbrli:identifier>'
            '<xbrli:segment>'
            '<xbrldi:explicitMember dimension="g:RegionAxis">g:US</xbrldi:explicitMember>'
            '<xbrldi:typedMember dimension="g:TrancheAxis"><g:Tranche><g:Series>A</g:Series><g:Rank>01</g:Rank></g:Tranche></xbrldi:typedMember>'
            '</xbrli:segment></xbrli:entity>'
            '<xbrli:period><xbrli:startDate>2024-01-01</xbrli:startDate><xbrli:endDate>2024-12-31</xbrli:endDate></xbrli:period></xbrli:context>'
            '<xbrli:context id="C2"><xbrli:entity><xbrli:identifier scheme="http://www.sec.gov/CIK">0000320193</xbrli:identifier>'
            '<xbrli:segment>'
            '<xbrldi:explicitMember dimension="g:RegionAxis">g:US</xbrldi:explicitMember>'
            '<xbrldi:typedMember dimension="g:TrancheAxis"><g:Tranche><g:Series>A</g:Series><g:Rank>1</g:Rank></g:Tranche></xbrldi:typedMember>'
            '</xbrli:segment></xbrli:entity>'
            '<xbrli:period><xbrli:startDate>2024-01-01</xbrli:startDate><xbrli:endDate>2024-12-31</xbrli:endDate></xbrli:period></xbrli:context>',
            '<g:Revenues contextRef="C1" unitRef="USD" decimals="0">200</g:Revenues>'
            '<g:Revenues contextRef="C2" unitRef="USD" decimals="0">200</g:Revenues>',
        )
        docs = [doc(SCHEMA_URI, schema), doc(DEF_URI, def_lb)]
        bound, dts = self._bind(raw, docs)
        result = corroborate_mixed_cross_role(
            bound, dts, docs, False, INSTANCE_URI,
            alternative=True, cross_primary=True, open_cubes=True,
            allow_unusable=True, allow_negative_only=True, complex_typed=True,
        )
        self.assertEqual(result['schema'], 'gig.sec.xbrl.dimensional_instance.v24')
        dv = result['dts_corroboration']['dimensional_validation']
        self.assertEqual(dv['profile'], COMPLEX_TYPED_CROSS_PLACEMENT_PROFILE)
        self.assertEqual(len(dv['typed_context_equivalences']), 1)
        self.assertEqual(dv['typed_context_equivalences'][0]['context_ids'], ['C1', 'C2'])
        # Role A failed due to cross-placement default non-application; Role B succeeded.
        alts = {a['role']: a for a in dv['facts'][0]['alternatives']}
        self.assertFalse(alts[ROLE_A]['valid'])
        self.assertIn('drs_mixed_cross_required_dimension_missing', alts[ROLE_A]['failure_reasons'])
        self.assertTrue(alts[ROLE_B]['valid'])
        # Consumer-only replay without raw schema bytes passes!
        validate_mixed_cross_role_result(
            result, alternative=True, cross_primary=True, open_cubes=True,
            allow_unusable=True, allow_negative_only=True, complex_typed=True,
        )
        # Tampering with complex_domain_sources fails closed!
        tampered = copy.deepcopy(result)
        tampered['dts_corroboration']['dimensional_validation']['complex_domain_sources'][0]['model']['children'][0]['min_occurs'] = 2
        with self.assertRaisesRegex(XBRLError, 'xbrl_dimensional_result_contract'):
            validate_mixed_cross_role_result(
                tampered, alternative=True, cross_primary=True, open_cubes=True,
                allow_unusable=True, allow_negative_only=True, complex_typed=True,
            )

    def test_v24_collection_ingestion_and_selected_financials_consumer_replay(self):
        from .xbrl_collection import FilingCollection
        from .xbrl_dimensions import COMPLEX_TYPED_CROSS_PLACEMENT_PROFILE as V24_PROFILE
        from .xbrl_instance import selected_financials
        schema = _build_schema(
            linkbase_href='complex_def.xml',
            extra_types=(
                '<xs:complexType name="TrancheType"><xs:sequence>'
                '<xs:element name="Series" type="xs:string"/>'
                '<xs:element name="Rank" type="xs:integer"/>'
                '</xs:sequence></xs:complexType>'
            ),
            extra_elements=(
                '<xs:element name="Tranche" id="tranche" type="g:TrancheType"/>'
                '<xs:element name="TrancheAxis" id="tranche_axis" abstract="true" '
                'substitutionGroup="xbrldt:dimensionItem" xbrli:periodType="duration" '
                'xbrldt:typedDomainRef="#tranche"/>'
                '<xs:element name="CubeB" id="cube_b" abstract="true" '
                'substitutionGroup="xbrldt:hypercubeItem" xbrli:periodType="duration"/>'
            ),
        )
        def_lb = (
            f'<link:linkbase xmlns:link="{L}" xmlns:xlink="{XL}" xmlns:xbrldt="{D}">'
            f'<link:roleRef roleURI="{ROLE_B}" xlink:type="simple" xlink:href="complex.xsd#roleB"/>'
            f'<link:definitionLink xlink:type="extended" xlink:role="{ROLE_B}">'
            f'<link:loc xlink:type="locator" xlink:href="complex.xsd#rev" xlink:label="rev"/>'
            f'<link:loc xlink:type="locator" xlink:href="complex.xsd#cube_b" xlink:label="cb"/>'
            f'<link:loc xlink:type="locator" xlink:href="complex.xsd#tranche_axis" xlink:label="ta"/>'
            f'<link:definitionArc xlink:type="arc" xlink:arcrole="http://xbrl.org/int/dim/arcrole/all" xlink:from="rev" xlink:to="cb" xbrldt:closed="true" xbrldt:contextElement="segment"/>'
            f'<link:definitionArc xlink:type="arc" xlink:arcrole="http://xbrl.org/int/dim/arcrole/hypercube-dimension" xlink:from="cb" xlink:to="ta"/>'
            f'</link:definitionLink></link:linkbase>'
        ).encode('utf-8')
        raw = _build_instance(
            '<xbrli:context id="C1"><xbrli:entity><xbrli:identifier scheme="http://www.sec.gov/CIK">0000320193</xbrli:identifier>'
            '<xbrli:segment><xbrldi:typedMember dimension="g:TrancheAxis"><g:Tranche><g:Series>A</g:Series><g:Rank>1</g:Rank></g:Tranche></xbrldi:typedMember></xbrli:segment></xbrli:entity>'
            '<xbrli:period><xbrli:startDate>2024-01-01</xbrli:startDate><xbrli:endDate>2024-12-31</xbrli:endDate></xbrli:period></xbrli:context>',
            '<g:Revenues contextRef="C1" unitRef="USD" decimals="0">200</g:Revenues>',
        )
        col = FilingCollection('0000320193')
        col.ingest_dts_batch(
            [{'raw': raw, 'manifest': manifest(raw), 'concepts': selected_concepts(NS),
              'instance_uri': INSTANCE_URI, 'documents': [doc(SCHEMA_URI, schema), doc(DEF_URI, def_lb)]}],
            dimensional_profile=V24_PROFILE,
        )
        stored = next(iter(col._filings.values()))
        self.assertEqual(stored['schema'], 'gig.sec.xbrl.dimensional_instance.v24')
        self.assertEqual(stored['dts_corroboration']['dimensional_validation']['profile'], V24_PROFILE)
        # Consumer-side selected_financials replays V24 validation without raw schema bytes!
        fin = selected_financials(stored)
        self.assertEqual(fin['xbrl_coverage']['dts_corroboration']['dimensional_validation']['profile'], V24_PROFILE)


if __name__ == '__main__':
    unittest.main()
