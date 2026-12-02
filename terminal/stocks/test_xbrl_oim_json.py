"""Offline checks for bounded original-source xBRL-JSON conversion."""
from contextlib import redirect_stdout
from io import StringIO
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from scripts.inspect_xbrl_instances import main
from .test_xbrl_binding import BASE, declaration, entry
from .test_xbrl_cross_role import fixture as cross_role_fixture
from .test_xbrl_effective_domain import overlapping_domains
from .test_xbrl_instance import NS, manifest, xml
from .xbrl_dimensions import EFFECTIVE_DOMAIN_PROFILE
from .xbrl_instance import XBRLError
from .xbrl_oim_json import convert, convert_inline

CUTOFF = '2024-02-02T00:00:00Z'


def string_filing():
    raw = xml(
        '<g:Assets contextRef="I" unitRef="USD" decimals="0">1000</g:Assets>'
        '<g:Commentary id="retained" contextRef="I">  A &lt; B &amp; C  </g:Commentary>'
        '<g:Commentary id="override" contextRef="I" xml:lang="FR-Ca">Rapport</g:Commentary>'
        '<g:Commentary id="cleared" contextRef="I" xml:lang="">No in-scope language</g:Commentary>'
        '<g:Commentary id="empty" contextRef="I"></g:Commentary>'
        '<g:Commentary id="textnil" contextRef="I" xsi:nil="true"/>'
    ).replace(b'<x:xbrl ', b'<x:xbrl xml:lang="EN-us" ', 1)
    document = declaration().replace(
        b'</s:schema>',
        b'<s:element id="commentary" name="Commentary" type="x:stringItemType" substitutionGroup="x:item" '
        b'x:periodType="instant" nillable="true"/></s:schema>')
    return entry(raw, document)



def xml_footnote_filing():
    return entry(xml('<g:Assets id="e.1.6.2" contextRef="I" unitRef="USD" decimals="0">42</g:Assets>'
                  '<l:footnoteLink xl:type="extended" xml:lang="EN-gb">'
                  '<l:loc xl:type="locator" xl:label="fact" xl:href="#e.1.6.2"/>'
                  '<l:footnote xl:type="resource" xl:label="note">A &lt; B &amp; C&#13;</l:footnote>'
                  '<l:footnote xl:type="resource" xl:label="note" id="plain" xml:lang="fr">Blank scope</l:footnote>'
                  '<l:footnoteArc xl:type="arc" xl:arcrole="http://www.xbrl.org/2003/arcrole/fact-footnote"'
                  ' xl:from="fact" xl:to="note" use="optional" priority="+0"/></l:footnoteLink>'))


class OimJson(unittest.TestCase):
    def test_simple_typed_scalars_preserve_exact_xml_lexical_values(self):
        from .test_xbrl_typed_hypercubes import fixture
        from .test_xbrl_cross_role import edited
        cases = (('+0007', 's:integer', '+0007'),
                 ('  -0.0100  ', 's:decimal', '-0.0100'),
                 ('  Research Desk  ', 's:string', '  Research Desk  '),
                 (' 1 ', 's:boolean', '1'),
                 ('  Research   Desk  ', 's:token', 'Research Desk'),
                 (' 0aFF ', 's:hexBinary', '0aFF'),
                 (' Z g == ', 's:base64Binary', 'Zg=='),
                 (' 2024-02-29-04:00 ', 's:date', '2024-02-29-04:00'),
                 ('2024-02-29T14:15:00.110Z', 's:dateTime', '2024-02-29T14:15:00.110Z'),
                 (' -P2DT4.125S ', 's:duration', '-P2DT4.125S'))
        def typed_entry(text, kind, **kwargs):
            item = fixture(text, kind, **kwargs)
            relationships = item['documents'][1]['raw'].replace(
                b'urn:authored:closed', b'http://www.xbrl.org/2003/role/link')
            edited(item, 1, relationships)
            item['raw'] = item['raw'].replace(b'<g:Assets ', b'<g:Assets decimals="INF" ')
            item['manifest']['source_sha256'] = hashlib.sha256(item['raw']).hexdigest()
            return item

        for raw, kind, expected in cases:
            with self.subTest(kind=kind):
                report, receipt = convert(**typed_entry(raw, kind), dimensional_profile=EFFECTIVE_DOMAIN_PROFILE)
                fact, = report['facts'].values()
                values = [value for key, value in fact['dimensions'].items() if key.endswith(':DeskAxis')]
                self.assertEqual(values, [expected])
                self.assertEqual(len(receipt['dimensional_proof_sha256']), 64)

        for lexical, attributes in (('desk:North', 'xmlns:desk="urn:authored:desk"'),
                                    ('North', 'xmlns="urn:authored:desk"')):
            with self.subTest(lexical=lexical):
                report, _ = convert(**typed_entry(lexical, 's:QName', member_attrs=attributes),
                                    dimensional_profile=EFFECTIVE_DOMAIN_PROFILE)
                fact, = report['facts'].values()
                value, = (v for k, v in fact['dimensions'].items() if k.endswith(':DeskAxis'))
                prefix, local = value.split(':')
                self.assertEqual(local, 'North')
                self.assertEqual(report['documentInfo']['namespaces'][prefix], 'urn:authored:desk')
                self.assertNotEqual(prefix, 'desk')

        with self.assertRaisesRegex(XBRLError, 'typed_qname_unbound_prefix'):
            convert(**typed_entry('missing:North', 's:QName'), dimensional_profile=EFFECTIVE_DOMAIN_PROFILE)
        with self.assertRaisesRegex(XBRLError, 'oim_typed_qname_namespace_required'):
            convert(**typed_entry('North', 's:QName'), dimensional_profile=EFFECTIVE_DOMAIN_PROFILE)

        with self.assertRaisesRegex(XBRLError, 'oim_typed_dimension_type_outside_profile'):
            convert(**typed_entry('North', 's:NMTOKEN'), dimensional_profile=EFFECTIVE_DOMAIN_PROFILE)
        with self.assertRaisesRegex(XBRLError, 'typed_base64_binary_padding'):
            convert(**typed_entry('Zh==', 's:base64Binary'), dimensional_profile=EFFECTIVE_DOMAIN_PROFILE)

        broken = typed_entry('<g:Nested>7</g:Nested>', 's:integer')
        with self.assertRaisesRegex(XBRLError, 'xbrlxe:unsupportedComplexTypedDimension'):
            convert(**broken, dimensional_profile=EFFECTIVE_DOMAIN_PROFILE)
        with self.assertRaisesRegex(XBRLError, 'typed_temporal_calendar'):
            convert(**typed_entry('2023-02-29', 's:date'), dimensional_profile=EFFECTIVE_DOMAIN_PROFILE)
        with self.assertRaisesRegex(XBRLError, 'typed_temporal_timezone'):
            convert(**typed_entry('2024-02-29+14:01', 's:date'), dimensional_profile=EFFECTIVE_DOMAIN_PROFILE)
        malformed = typed_entry('abc', 's:decimal')
        with self.assertRaisesRegex(XBRLError, 'dts_type_decimal_lexical'):
            convert(**malformed, dimensional_profile=EFFECTIVE_DOMAIN_PROFILE)

        nil = typed_entry('', 's:string', member_attrs=(
            'xmlns:i="http://www.w3.org/2001/XMLSchema-instance" i:nil="true"'))
        with self.assertRaisesRegex(XBRLError, 'typed_domain_nil_not_allowed'):
            convert(**nil, dimensional_profile=EFFECTIVE_DOMAIN_PROFILE)
        edited(nil, 0, nil['documents'][0]['raw'].replace(
            b'name="Code" type=', b'name="Code" nillable="true" type='))
        report, _ = convert(**nil, dimensional_profile=EFFECTIVE_DOMAIN_PROFILE)
        fact, = report['facts'].values()
        self.assertEqual([v for k, v in fact['dimensions'].items() if k.endswith(':DeskAxis')], [None])

    def test_private_named_inline_target_uses_transformed_numeric_value(self):
        from .test_inline_set import batch, doc, html, numeric

        markup = html(numeric('17', attrs=' id="base"') +
                      numeric('1,000.50', attrs=' target="Supplement" id="detail" scale="-1"'),
                      resources=True)
        markup = markup.replace(b'</ix:references>',
            b'</ix:references><ix:references target="Supplement"><l:schemaRef xl:type="simple" '
            b'xl:href="supplement.xsd"/></ix:references>')
        item = batch([doc('mixed.xhtml', markup)])
        item['taxonomy_documents'][0]['uri'] = BASE + 'supplement.xsd'
        report, receipt = convert_inline(**item, target_name='Supplement')
        self.assertEqual(list(report['facts']), ['detail'])
        self.assertEqual(report['facts']['detail']['value'], '100.050')
        self.assertEqual(receipt['inline_target'], 'Supplement')
        self.assertEqual(len(receipt['fact_source_ids']['detail']), 64)
        missing_id = batch([doc('mixed.xhtml', markup.replace(b' id="detail"', b''))])
        missing_id['taxonomy_documents'][0]['uri'] = BASE + 'supplement.xsd'
        with self.assertRaisesRegex(XBRLError, 'oim_inline_explicit_fact_ids_required'):
            convert_inline(**missing_id, target_name='Supplement')
        fraction = html('<ix:fraction name="g:Fraction" contextRef="D" unitRef="USD" id="ratio">'
                        '<ix:numerator>1</ix:numerator><ix:denominator>3</ix:denominator>'
                        '</ix:fraction>', resources=True)
        with self.assertRaisesRegex(XBRLError, 'xbrlxe:unsupportedFraction'):
            convert_inline(**batch([doc('fraction.xhtml', fraction)]))


        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = item['documents'][0]
            taxonomy = item['taxonomy_documents'][0]
            (root / 'input.xhtml').write_bytes(source['raw'])
            (root / 'schema.xsd').write_bytes(taxonomy['raw'])
            (root / 'batch.json').write_text(json.dumps({
                'schema': 'gig.sec.xbrl.input_inline_set_batch.v1',
                'issuer_cik': source['manifest']['issuer_cik'],
                'origin': source['manifest']['origin'], 'numeric_profile': None,
                'entries': [{'documents': [{'path': 'input.xhtml', 'uri': source['uri'],
                             'manifest': source['manifest']}], 'gaap_namespace': NS,
                             'taxonomy_documents': [{'path': 'schema.xsd', 'uri': taxonomy['uri'],
                                                     'sha256': taxonomy['sha256']}]}],
            }))
            target = root / 'report.json'
            with redirect_stdout(StringIO()) as stdout:
                self.assertEqual(main(['--batch', str(root / 'batch.json'), '--as-of', CUTOFF, '--xbrl-json',
                                      '--inline-target', 'Supplement', '--output', str(target)]), 0,
                                 stdout.getvalue())
            self.assertEqual(json.loads(target.read_text()), report)

    def test_named_inline_target_exports_only_its_linked_plain_notes(self):
        from .test_inline_set import batch, doc, html, numeric

        facts = numeric('17', attrs=' id="main"') + numeric('29', attrs=' id="supplement" target="Supplement"')
        notes = ('<ix:footnote id="shared" xml:lang="en" continuedAt="end">&lt;note&gt; &amp;&#13; </ix:footnote>'
                 '<ix:footnote id="other" xml:lang="fr">Autre note</ix:footnote>')
        raw = html(facts + notes, resources=True).replace(b'</ix:references>',
            b'</ix:references><ix:references target="Supplement"><l:schemaRef xl:type="simple" '
            b'xl:href="authored.xsd"/></ix:references>')
        raw = raw.replace(b'</ix:resources>',
            b'<ix:relationship fromRefs="main supplement" toRefs="shared"/>'
            b'<ix:relationship fromRefs="supplement" toRefs="other"/></ix:resources>')
        tail = doc('z.xhtml', html('<ix:continuation id="end">text</ix:continuation>'))
        item = batch([tail, doc('a.xhtml', raw)])
        first, proof = convert_inline(**item, target_name='')
        self.assertEqual(set(first['facts']), {'main', 'shared'})
        self.assertEqual(first['facts']['main']['links'], {'footnote': {'_': ['shared']}})
        self.assertEqual(first['facts']['shared'], {
            'value': '&lt;note&gt; &amp;&#13; text',
            'dimensions': {'concept': 'xbrl:note', 'language': 'en', 'noteId': 'shared'},
        })
        self.assertEqual(set(proof['fact_source_ids']), {'main'})
        self.assertEqual(len(proof['inline_footnote_scope_sha256']), 64)
        second, _ = convert_inline(**item, target_name='Supplement')
        self.assertEqual(second['facts']['supplement']['links'], {'footnote': {'_': ['shared', 'other']}})
        self.assertEqual(second['facts']['other']['dimensions']['language'], 'fr')
        self.assertEqual(second['documentInfo']['linkTypes']['footnote'],
                         'http://www.xbrl.org/2003/arcrole/fact-footnote')
        self.assertEqual(second['documentInfo']['linkGroups']['_'],
                         'http://www.xbrl.org/2003/role/link')
        marked = doc('z.xhtml', html('<ix:continuation id="end"><b>text</b></ix:continuation>'))
        with self.assertRaisesRegex(XBRLError, 'oim_inline_footnote_markup_outside_profile'):
            convert_inline(**batch([marked, doc('a.xhtml', raw)]), target_name='')

    def test_inline_dimensions_require_original_effective_proof(self):
        from .test_inline_set import doc, html

        entry = overlapping_domains()
        source = entry['raw'].decode()
        resources = source[source.index('<x:context'):source.index('<g:Assets')]
        page = html('', resources=True).decode()
        page = page[:page.index('<x:context')] + resources + page[page.index('</ix:resources>'):]
        page = page.replace('<html ', '<html xmlns:d="http://xbrl.org/2006/xbrldi" ', 1)
        facts = html('<ix:nonFraction name="g:Assets" id="asset" contextRef="I" '
                     'unitRef="USD" decimals="0">1000</ix:nonFraction>')
        inputs = dict(documents=[doc('resources.xhtml', page.encode()), doc('facts.xhtml', facts)],
                      concepts=entry['concepts'], taxonomy_documents=entry['documents'])
        with self.assertRaisesRegex(XBRLError, 'oim_dimension_outside_profile'):
            convert_inline(**inputs)
        report, proof = convert_inline(**inputs, dimensional_profile=EFFECTIVE_DOMAIN_PROFILE)
        self.assertEqual(report['facts']['asset']['value'], '1000')
        self.assertEqual(report['facts']['asset']['dimensions']['ns4:RegionAxis'], 'ns4:Leaf')
        self.assertEqual(len(proof['dimensional_proof_sha256']), 64)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            payload = {
                'schema': 'gig.sec.xbrl.input_inline_set_batch.v1',
                'issuer_cik': '0000320193', 'origin': 'HISTORICAL_SYNTHETIC', 'numeric_profile': None,
                'entries': [{'gaap_namespace': NS}],
            }
            for field in ('documents', 'taxonomy_documents'):
                records = []
                for index, original in enumerate(inputs[field]):
                    name = f'{field}-{index}'
                    (root / name).write_bytes(original['raw'])
                    records.append(dict(path=name, **{k: v for k, v in original.items() if k != 'raw'}))
                payload['entries'][0][field] = records
            (root / 'batch.json').write_text(json.dumps(payload))
            with redirect_stdout(StringIO()) as stdout:
                status = main(['--batch', str(root / 'batch.json'), '--as-of', CUTOFF, '--xbrl-json',
                               '--dimensional-profile', EFFECTIVE_DOMAIN_PROFILE,
                               '--output', str(root / 'result.json')])
            self.assertEqual(status, 0, stdout.getvalue())
            self.assertEqual(json.loads((root / 'result.json').read_text()), report)
            self.assertEqual(json.loads(stdout.getvalue())['dimensional_proof_sha256'],
                             proof['dimensional_proof_sha256'])
        changed = page.replace('g:Leaf', 'g:North').encode()
        inputs['documents'][0] = doc('resources.xhtml', changed)
        with self.assertRaisesRegex(XBRLError, 'member_without_supplied_domain'):
            convert_inline(**inputs, dimensional_profile=EFFECTIVE_DOMAIN_PROFILE)

    def test_inline_source_gate_preserves_ordered_permission_receipts(self):
        from .test_inline_set import batch, html, numeric
        from .test_sec_filing_ingest import PREFIX

        resources = html('', resources=True)
        numeric_page = html(numeric('42', attrs=' id="fact"'))
        docs = []
        for name, raw, reference in (('z.xhtml', numeric_page, 'authored-private-z'),
                                     ('a.xhtml', resources, 'authored-private-a')):
            uri = PREFIX + name
            docs.append({'uri': uri, 'raw': raw, 'manifest': manifest(
                raw, origin='OBSERVED_OFFICIAL_RESPONSE', source_url=uri, permission_reference=reference)})
        inputs = batch(docs)
        inputs['taxonomy_documents'][0]['uri'] = PREFIX + 'authored.xsd'
        with self.assertRaisesRegex(XBRLError, 'not_approved'):
            convert_inline(**inputs)
        report, proof = convert_inline(**inputs, allow_observed=True)
        self.assertEqual(report['facts']['fact']['value'], '42')
        self.assertNotIn('authored-private-', str(proof))
        docs.reverse()
        self.assertEqual(convert_inline(**inputs, allow_observed=True), (report, proof))

    def test_instant_precision_and_id_collision(self):
        raw = xml('<g:Assets contextRef="I" unitRef="USD" precision="3">1234</g:Assets>')
        # The fact is the fifth root child in this source. Reserve its positional ID.
        raw = raw.replace(b' id="I"', b' id="e.1.5"').replace(b'contextRef="I"', b'contextRef="e.1.5"')
        report, lineage = convert(**entry(raw))
        self.assertEqual(report['documentInfo']['taxonomy'], [BASE + 'authored.xsd'])
        self.assertEqual(report['documentInfo']['documentType'], 'https://xbrl.org/2021/xbrl-json')
        self.assertEqual(report['facts'], {'e.1.5_1': {
            'value': '1234', 'decimals': -1,
            'dimensions': {'concept': 'ns4:Assets', 'entity': 'cik:0000320193',
                           'period': '2024-01-01T00:00:00', 'unit': 'iso4217:USD'},
        }})
        self.assertEqual(len(lineage['fact_source_ids']['e.1.5_1']), 64)

    def test_pure_unit_and_forever_absent_with_exact_value(self):
        raw = xml('<g:Assets id="explicitId" contextRef="I" unitRef="USD" precision="INF">0.000</g:Assets>')
        raw = raw.replace(b'<x:instant>2023-12-31</x:instant>', b'<x:forever/>').replace(b'>iso:USD<', b'>x:pure<')
        doc = declaration(period='duration').replace(b'x:monetaryItemType', b'x:pureItemType')
        report, _ = convert(**entry(raw, doc))
        self.assertEqual(report['facts']['explicitId'], {
            'value': '0.000', 'dimensions': {'concept': 'ns4:Assets', 'entity': 'cik:0000320193'},
        })

    def test_duration_divided_products_and_duplicate_presence(self):
        raw = xml('<g:Assets id="amount" contextRef="I" unitRef="USD" precision="2">0.0043</g:Assets>'
                  '<g:Assets id="alsoAmount" contextRef="I" unitRef="USD" decimals="4">0.0044</g:Assets>')
        raw = raw.replace(b'<x:instant>2023-12-31</x:instant>',
                          b'<x:startDate>2023-01-01</x:startDate><x:endDate>2024-01-01T00:00:00</x:endDate>')
        raw = raw.replace(b'<x:measure>iso:USD</x:measure>',
                          b'<x:divide><x:unitNumerator><x:measure>iso:USD</x:measure>'
                          b'<x:measure>iso:USD</x:measure></x:unitNumerator><x:unitDenominator>'
                          b'<x:measure>x:shares</x:measure></x:unitDenominator></x:divide>')
        doc = declaration(period='duration').replace(b'x:monetaryItemType', b'x:decimalItemType')
        report, lineage = convert(**entry(raw, doc))
        for name, amount in (('amount', '0.0043'), ('alsoAmount', '0.0044')):
            fact = report['facts'][name]
            self.assertEqual(fact['value'], amount)
            self.assertEqual(fact['decimals'], 4)
            self.assertEqual(fact['dimensions']['unit'], '(iso4217:USD*iso4217:USD)/xbrli:shares')
            self.assertEqual(fact['dimensions']['period'], '2023-01-01T00:00:00/2024-01-01T00:00:00')
        self.assertEqual(len(set(lineage['fact_source_ids'].values())), 2)

    def test_original_xml_preserves_numeric_nil_and_source_string_facts(self):
        raw = xml('<g:Assets id="nil" contextRef="I" unitRef="USD" xsi:nil="true"/>')
        doc = declaration(nillable='true')
        report, _ = convert(**entry(raw, doc))
        self.assertIsNone(report['facts']['nil']['value'])
        self.assertNotIn('decimals', report['facts']['nil'])
        self.assertEqual(report['facts']['nil']['dimensions']['unit'], 'iso4217:USD')
        with self.assertRaisesRegex(XBRLError, 'monetary_unit'):
            convert(**entry(raw.replace(b'>iso:USD<', b'>x:pure<'), doc))

        source = string_filing()
        report, lineage = convert(**source)
        facts = report['facts']
        numeric = next(fact for fact in facts.values() if fact['dimensions']['concept'].endswith(':Assets'))
        self.assertEqual(numeric['dimensions']['unit'], 'iso4217:USD')
        self.assertNotIn('language', numeric['dimensions'])
        expected = {
            'retained': ('  A < B & C  ', 'en-us'),
            'override': ('Rapport', 'fr-ca'),
            'cleared': ('No in-scope language', None),
            'empty': ('', 'en-us'),
            'textnil': (None, 'en-us'),
        }
        for fact_id, (value, language) in expected.items():
            with self.subTest(fact_id=fact_id):
                fact = facts[fact_id]
                self.assertEqual(fact['value'], value)
                self.assertEqual(fact['dimensions'].get('language'), language)
                self.assertNotIn('unit', fact['dimensions'])
                self.assertNotIn('decimals', fact)
                self.assertEqual(len(lineage['fact_source_ids'][fact_id]), 64)
        raw, document = source['raw'], source['documents'][0]['raw']
        no_lang = raw.replace(b' xml:lang="EN-us"', b'')
        self.assertNotIn('language', convert(**entry(no_lang, document))[0]['facts']['retained']['dimensions'])
        for specimen, taxonomy, failure in (
            (raw.replace(b'FR-Ca', b'fr_CA'), document, 'text_language'),
            (raw.replace(b'xml:lang="FR-Ca"', b'unitRef="USD"'), document, 'text_fact_attributes'),
            (raw.replace(b'xml:lang="FR-Ca"', b'decimals="0"'), document, 'text_fact_attributes'),
            (raw.replace(b'xsi:nil="true"/>', b'xsi:nil="true"> </g:Commentary>'), document, 'nil_text_fact_content'),
            (raw, document.replace(b'x:stringItemType', b's:string'), 'numeric_declaration'),
            (raw, document.replace(b'nillable="true"', b'nillable="false"'), 'text_declaration_mismatch'),
        ):
            with self.subTest(failure=failure), self.assertRaisesRegex(XBRLError, failure):
                convert(**entry(specimen, taxonomy))

    def test_inline_standard_strings_retain_the_fact_language_and_continuations(self):
        from .test_inline_set import batch, doc, html, numeric, parse

        first = html(numeric('17', attrs=' id="numeric"') +
                     '<div xml:lang="EN-us"><ix:nonNumeric name="g:Commentary" contextRef="D" '
                     'id="plain" continuedAt="tail"> A <b>&lt; B</b></ix:nonNumeric>'
                     '<ix:nonNumeric name="g:Commentary" contextRef="D" '
                     'id="clear" xml:lang="">clear</ix:nonNumeric>'
                     '<ix:nonNumeric name="g:Commentary" contextRef="D" '
                     'xml:lang="FR-Ca" xsi:nil="true" id="empty"/></div>', resources=True)
        tail = html('<div xml:lang="de"><ix:continuation id="tail"> &amp; C </ix:continuation></div>')
        originals = [doc('a.xhtml', first), doc('b.xhtml', tail)]
        items = batch(originals)
        schema = items['taxonomy_documents'][0]
        schema['raw'] = schema['raw'].replace(b'</s:schema>',
            b'<s:element name="Commentary" id="comment" type="x:stringItemType" '
            b'x:periodType="duration" substitutionGroup="x:item" nillable="true"/></s:schema>')
        schema['sha256'] = hashlib.sha256(schema['raw']).hexdigest()
        report, proof = convert_inline(**items)
        self.assertEqual({key: row['value'] for key, row in report['facts'].items()},
                         {'numeric': '17', 'plain': ' A < B & C ', 'clear': 'clear', 'empty': None})
        self.assertEqual(report['facts']['plain']['dimensions']['language'], 'en-us')
        self.assertEqual(report['facts']['empty']['dimensions']['language'], 'fr-ca')
        self.assertNotIn('language', report['facts']['clear']['dimensions'])
        self.assertNotIn('language', report['facts']['numeric']['dimensions'])
        self.assertNotIn('unit', report['facts']['plain']['dimensions'])
        self.assertNotIn('decimals', report['facts']['plain'])
        self.assertEqual(len(proof['fact_source_ids']['plain']), 64)
        self.assertNotIn('{http://www.w3.org/XML/1998/namespace}lang',
                         parse(originals)['facts'][1]['attributes'])
        originals[0] = doc('a.xhtml', first.replace(b'EN-us', b'en_US'))
        with self.assertRaisesRegex(XBRLError, 'oim_text_language_outside_profile'):
            convert_inline(**items)

    def test_standard_string_derivations_control_whitespace_and_language(self):
        from .test_inline_set import batch, doc, html

        cases = (
            ('normalizedString', '  North&#x9;  America ', '  North   America ', 'en-us'),
            ('token', '  North&#x9;  America ', 'North America', 'en-us'),
            ('language', '  Fr-CA ', 'Fr-CA', None),
            ('Name', '  p:Region ', 'p:Region', None),
            ('NCName', '  Région ', 'Région', None),
        )
        for kind, lexical, expected, language in cases:
            with self.subTest(kind=kind):
                def with_declaration(schema, period):
                    return schema.replace(b'</s:schema>', (
                        f'<s:element name="Value" type="x:{kind}ItemType" x:periodType="{period}" '
                        'substitutionGroup="x:item"/></s:schema>').encode())

                raw = xml(f'<g:Value contextRef="I" id="value" xml:lang="EN-us">{lexical}</g:Value>')
                report, _ = convert(**entry(raw, with_declaration(declaration(), 'instant')))
                inline = html('<ix:nonNumeric name="g:Value" contextRef="D" id="value" '
                              f'xml:lang="EN-us">{lexical}</ix:nonNumeric>', resources=True)
                inputs = batch([doc('derived.xhtml', inline)])
                document = inputs['taxonomy_documents'][0]
                document['raw'] = with_declaration(document['raw'], 'duration')
                document['sha256'] = hashlib.sha256(document['raw']).hexdigest()
                inline_report, _ = convert_inline(**inputs)
                for result in (report, inline_report):
                    fact = result['facts']['value']
                    self.assertEqual(fact['value'], expected)
                    self.assertEqual(fact['dimensions'].get('language'), language)
                invalid = {'language': 'en_US', 'Name': '1bad', 'NCName': 'bad:name'}.get(kind)
                if invalid is not None:
                    with self.assertRaisesRegex(XBRLError, 'lexical'):
                        convert(**entry(raw.replace(lexical.encode(), invalid.encode()),
                                        with_declaration(declaration(), 'instant')))

    def test_standard_boolean_and_qname_items_preserve_value_space(self):
        raw = xml('<g:Flag contextRef="I" id="flag"> 1 </g:Flag>'
                  '<g:Code contextRef="I" id="code" xmlns:d="urn:authored:code">d:North</g:Code>'
                  '<g:Flag contextRef="I" id="nil" xsi:nil="true"/>')
        schema = declaration().replace(b'</s:schema>',
            b'<s:element name="Flag" type="x:booleanItemType" x:periodType="instant" '
            b'substitutionGroup="x:item" nillable="true"/>'
            b'<s:element name="Code" type="x:QNameItemType" x:periodType="instant" '
            b'substitutionGroup="x:item"/></s:schema>')
        report, receipt = convert(**entry(raw, schema))
        self.assertEqual(report['facts']['flag']['value'], '1')
        self.assertIsNone(report['facts']['nil']['value'])
        prefix, local = report['facts']['code']['value'].split(':')
        self.assertEqual(local, 'North')
        self.assertEqual(report['documentInfo']['namespaces'][prefix], 'urn:authored:code')
        for fact in report['facts'].values():
            self.assertNotIn('unit', fact['dimensions'])
            self.assertNotIn('language', fact['dimensions'])
            self.assertNotIn('decimals', fact)
        self.assertEqual(set(receipt['fact_source_ids']), {'flag', 'code', 'nil'})
        for text, replacement, error in (
                (b' 1 </g:Flag>', b' yes </g:Flag>', 'oim_boolean_lexical'),
                (b'd:North', b'other:North', 'typed_qname_unbound_prefix'),
                (b'd:North', b'North', 'oim_fact_qname_namespace_required'),
                (b'id="flag"', b'id="flag" unitRef="USD"', 'scalar_fact_attributes')):
            with self.subTest(error=error), self.assertRaisesRegex(XBRLError, error):
                convert(**entry(raw.replace(text, replacement), schema))

    def test_standard_binary_and_temporal_facts_validate_source_lexical_values(self):
        cases = (
            ('base64Binary', ' Y W E= ', 'YWE=', 'YWG=', 'typed_base64_binary_padding'),
            ('hexBinary', ' aF00 ', 'aF00', 'aF0', 'typed_hex_binary_lexical'),
            ('dateTime', ' 2024-02-29T24:00:00+14:00 ', '2024-02-29T24:00:00+14:00',
             '2023-02-29T00:00:00', 'typed_temporal_calendar'),
            ('duration', ' -P2Y5M3DT7.5S ', '-P2Y5M3DT7.5S', 'P2YT', 'typed_duration_lexical_subset'),
        )
        for kind, lexical, expected, invalid, diagnostic in cases:
            with self.subTest(kind=kind):
                schema = declaration().replace(b'</s:schema>', (
                    f'<s:element name="Value" type="x:{kind}ItemType" x:periodType="instant" '
                    'substitutionGroup="x:item" nillable="true"/></s:schema>').encode())
                raw = xml(f'<g:Value contextRef="I" id="value">{lexical}</g:Value>'
                          '<g:Value contextRef="I" id="nil" xsi:nil="true"/>')
                report, receipt = convert(**entry(raw, schema))
                row = report['facts']['value']
                self.assertEqual(row['value'], expected)
                self.assertIsNone(report['facts']['nil']['value'])
                self.assertNotIn('unit', row['dimensions'])
                self.assertNotIn('decimals', row)
                self.assertEqual(set(receipt['fact_source_ids']), {'value', 'nil'})
                with self.assertRaisesRegex(XBRLError, diagnostic):
                    convert(**entry(raw.replace(lexical.encode(), invalid.encode()), schema))

    def test_xml_explanatory_links_bind_local_fact_ids_and_sort_exact_orders(self):
        arcrole = 'http://www.xbrl.org/2009/arcrole/fact-explanatoryFact'
        href = 'http://www.xbrl.org/lrr/arcrole/factExplanatory-2009-12-16.xsd#fact-explanatoryFact'
        reference = f'<l:arcroleRef xl:type="simple" xl:href="{href}" arcroleURI="{arcrole}"/>'
        declarations = string_filing()['documents'][0]['raw']
        facts = (
            '<g:Commentary id="source" contextRef="I">Claim</g:Commentary>'
            '<g:Commentary id="second" contextRef="I">Supporting fact</g:Commentary>'
            '<g:Commentary id="first" contextRef="I">Another supporting fact</g:Commentary>'
            '<g:Commentary id="early" contextRef="I">Primary supporting fact</g:Commentary>'
        )
        locators = ''.join(f'<l:loc xl:type="locator" xl:label="{key}" xl:href="#{key}"/>'
                           for key in ('source', 'second', 'first', 'early'))

        def arc(source, target, order='1'):
            return (f'<l:footnoteArc xl:type="arc" xl:arcrole="{arcrole}" '
                    f'xl:from="{source}" xl:to="{target}" order="{order}"/>')

        arcs = arc('source', 'second', '3.01') + arc('source', 'first', '3.010') + arc('source', 'early', '-.5')
        annotations = (
            '<l:footnote id="noteA" xl:type="resource" xl:label="A" xml:lang="en">A</l:footnote>'
            '<l:footnote id="noteB" xl:type="resource" xl:label="B" xml:lang="en">B</l:footnote>'
            '<l:footnoteArc xl:type="arc" xl:arcrole="http://www.xbrl.org/2003/arcrole/fact-footnote" '
            'xl:from="source" xl:to="A" order="2"/>'
            '<l:footnoteArc xl:type="arc" xl:arcrole="http://www.xbrl.org/2003/arcrole/fact-footnote" '
            'xl:from="source" xl:to="B" order="1"/>'
        )

        def make(edges, reference_xml=reference, locator_xml=locators, notes=annotations):
            return entry(xml(reference_xml + facts + '<l:footnoteLink xl:type="extended">' +
                             locator_xml + notes + edges + '</l:footnoteLink>'), declarations)

        report, receipt = convert(**make(arcs))
        self.assertEqual(report['facts']['source']['links'], {
            'footnote': {'_': ['noteB', 'noteA']},
            'explanatoryFact': {'_': ['early', 'first', 'second']},
        })
        self.assertEqual(report['documentInfo']['linkTypes']['explanatoryFact'], arcrole)
        self.assertEqual(set(receipt['fact_source_ids']), {'source', 'first', 'second', 'early'})
        self.assertNotEqual(receipt['xml_footnote_scope_sha256'],
                            convert(**make(arcs.replace('3.01', '2.01', 1)))[1]['xml_footnote_scope_sha256'])
        for candidate, diagnostic in (
            (make(arcs, ''), 'footnote_arc'),
            (make(arcs, reference.replace('www.xbrl.org', 'invalid.example', 1)), 'unsupportedExternalRoleRef'),
            (make(arcs, locator_xml=locators.replace('#early', 'elsewhere.xml#early')), 'footnote_locator'),
            (make(arcs + arc('first', 'second')), 'explanatory_fact_cycle'),
            (make(arcs + arc('source', 'A')), 'footnote_relationship'),
            (make(arcs + arc('source', 'source')), 'explanatory_fact_cycle'),
        ):
            with self.subTest(diagnostic=diagnostic), self.assertRaisesRegex(XBRLError, diagnostic):
                convert(**candidate)
        just_facts, _ = convert(**make(arcs, notes=''))
        self.assertEqual(just_facts['documentInfo']['linkTypes'], {'explanatoryFact': arcrole})

    def test_original_xml_footnotes_keep_position_identity_language_and_links(self):
        candidate = xml_footnote_filing()
        report, receipt = convert(**candidate)
        self.assertEqual(set(report['facts']), {'e.1.6.2', 'e.1.6.2_1', 'plain'})
        self.assertEqual(report['facts']['e.1.6.2']['links'], {'footnote': {'_': ['e.1.6.2_1', 'plain']}})
        self.assertEqual(report['facts']['e.1.6.2_1'], {
            'value': 'A &lt; B &amp; C&#13;',
            'dimensions': {'concept': 'xbrl:note', 'noteId': 'e.1.6.2_1', 'language': 'en-gb'},
        })
        self.assertEqual(report['facts']['plain']['dimensions']['language'], 'fr')
        self.assertEqual(report['documentInfo']['linkGroups'], {'_': 'http://www.xbrl.org/2003/role/link'})
        self.assertEqual(set(receipt['fact_source_ids']), {'e.1.6.2'})
        self.assertEqual(len(receipt['xml_footnote_scope_sha256']), 64)
        self.assertEqual((report, receipt), convert(**candidate))

    def test_original_xml_footnotes_reject_unsupported_content_and_relationships(self):
        raw = xml('<g:Assets id="asset" contextRef="I" unitRef="USD" decimals="0">42</g:Assets>'
                  '<l:footnoteLink xl:type="extended" xml:lang="en">'
                  '<l:loc xl:type="locator" xl:label="fact" xl:href="#asset"/>'
                  '<l:footnote xl:type="resource" xl:label="note" id="detail">Plain note</l:footnote>'
                  '<l:footnoteArc xl:type="arc" xl:arcrole="http://www.xbrl.org/2003/arcrole/fact-footnote"'
                  ' xl:from="fact" xl:to="note"/></l:footnoteLink>')
        for old, new, diagnostic in (
            (b'id="detail"', b'id="detail" xml:lang=""', 'missingLanguageForNoteFact'),
            (b'#asset', b'#I', 'footnote_locator_outside_profile'),
            (b'#asset', b'remote.xml#asset', 'footnote_locator_outside_profile'),
            (b'xl:to="note"', b'xl:to="unknown"', 'footnote_relationship_outside_profile'),
            (b'Plain note', b'<b>Plain note</b>', 'footnote_markup_outside_profile'),
            (b'id="detail"', b'id="detail" xl:role="urn:authored:custom"', 'footnote_resource_outside_profile'),
            (b'</l:footnoteLink>', b'<l:footnote xl:type="resource" xl:label="orphan"/>'
             b'</l:footnoteLink>', 'unlinkedFootnoteResource'),
            (b'xl:to="note"', b'xl:to="note" use="prohibited"', 'footnote_arc_outside_profile'),
        ):
            with self.subTest(diagnostic=diagnostic), self.assertRaisesRegex(XBRLError, diagnostic):
                convert(**entry(raw.replace(old, new)))

    def test_no_silent_omission_missing_precision_or_incompatible_reference(self):
        for raw, error in (
                (xml('<ext:OpaqueMetric contextRef="I">text</ext:OpaqueMetric>'), 'numeric_declaration'),
                (xml('<g:Assets contextRef="I" unitRef="USD">1234</g:Assets>'), 'accuracy_outside_profile'),
                (xml('<g:Assets contextRef="I" unitRef="USD" precision="0">1234</g:Assets>'), 'accuracy_outside_profile')):
            with self.subTest(error=error), self.assertRaisesRegex(XBRLError, error):
                convert(**entry(raw))
        candidate = entry(xml('<g:Assets contextRef="I" unitRef="USD" decimals="0">1234</g:Assets>'))
        candidate['documents'][0]['raw'] += b' '
        with self.assertRaisesRegex(XBRLError, 'document_digest'):
            convert(**candidate)

    def dimensional_source(self, candidate):
        raw = candidate['raw'].replace(b'<g:Assets ', b'<g:Assets decimals="0" ')
        candidate['raw'] = raw
        candidate['manifest'] = manifest(raw)
        return candidate

    def test_explicit_member_uses_qname_and_v23_exclusions(self):
        candidate = self.dimensional_source(overlapping_domains())
        with self.assertRaisesRegex(XBRLError, 'oim_dimension_outside_profile'):
            convert(**candidate)
        report, lineage = convert(**candidate, dimensional_profile=EFFECTIVE_DOMAIN_PROFILE)
        fact = next(iter(report['facts'].values()))
        self.assertEqual(fact['dimensions']['ns4:RegionAxis'], 'ns4:Leaf')
        self.assertEqual(report['documentInfo']['namespaces']['ns4'], NS)
        self.assertEqual(lineage['dimensional_profile'], EFFECTIVE_DOMAIN_PROFILE)
        self.assertEqual(len(lineage['dimensional_proof_sha256']), 64)
        excluded = self.dimensional_source(overlapping_domains('North'))
        with self.assertRaisesRegex(XBRLError, 'member_without_supplied_domain'):
            convert(**excluded, dimensional_profile=EFFECTIVE_DOMAIN_PROFILE)

    def test_implicit_default_is_never_serialized(self):
        candidate = self.dimensional_source(cross_role_fixture(None, default=True))
        report, lineage = convert(**candidate, dimensional_profile=EFFECTIVE_DOMAIN_PROFILE)
        self.assertNotIn('ns4:RegionAxis', next(iter(report['facts'].values()))['dimensions'])
        self.assertIn('dimensional_proof_sha256', lineage)

    def test_rejects_mixed_context_placement_and_opaque_context(self):
        candidate = self.dimensional_source(overlapping_domains())
        raw = candidate['raw']
        scenario = (b'<x:context id="I2"><x:entity><x:identifier scheme="http://www.sec.gov/CIK">'
                    b'0000320193</x:identifier></x:entity><x:period><x:instant>2023-12-31</x:instant>'
                    b'</x:period><x:scenario><d:explicitMember dimension="g:RegionAxis">g:Leaf'
                    b'</d:explicitMember></x:scenario></x:context>')
        mixed = raw.replace(b'<g:Assets ', scenario + b'<g:Assets ', 1)
        opaque = raw.replace(b'</x:segment>', b'<g:Other/> </x:segment>')
        for mutated, error in ((mixed, 'oim_inconsistent_dimensions_container'),
                               (opaque, 'oim_dimension_outside_profile')):
            with self.subTest(error=error), self.assertRaisesRegex(XBRLError, error):
                convert(**{**candidate, 'raw': mutated, 'manifest': manifest(mutated)},
                        dimensional_profile=EFFECTIVE_DOMAIN_PROFILE)

    def test_private_cli_emits_standard_document_and_refuses_future_cutoff(self):
        fixtures = (
            (entry(xml('<g:Assets contextRef="I" unitRef="USD" decimals="0">1000</g:Assets>')), None),
            (self.dimensional_source(overlapping_domains()), EFFECTIVE_DOMAIN_PROFILE),
            (string_filing(), None),
            (xml_footnote_filing(), None),
        )
        for candidate, profile in fixtures:
            with self.subTest(profile=profile), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                (root / 'instance.xml').write_bytes(candidate['raw'])
                docs = []
                for i, document in enumerate(candidate['documents']):
                    filename = f'taxonomy{i}.xml'
                    (root / filename).write_bytes(document['raw'])
                    docs.append({'path': filename, 'uri': document['uri'], 'sha256': document['sha256']})
                batch = {'schema': 'gig.sec.xbrl.input_dts_batch.v1', 'issuer_cik': '0000320193',
                         'origin': 'HISTORICAL_SYNTHETIC', 'numeric_profile': None, 'entries': [{
                             'path': 'instance.xml', 'manifest': candidate['manifest'], 'gaap_namespace': NS,
                             'instance_uri': candidate['instance_uri'], 'documents': docs,
                         }]}
                (root / 'batch.json').write_text(json.dumps(batch))
                output = root / 'report.json'
                args = ['--batch', str(root / 'batch.json'), '--xbrl-json', '--output', str(output)]
                if profile is not None:
                    args.extend(('--dimensional-profile', profile))
                with redirect_stdout(StringIO()):
                    self.assertEqual(main([*args, '--as-of', '2023-12-31T00:00:00Z']), 2)
                self.assertFalse(output.exists())
                with redirect_stdout(StringIO()) as stdout:
                    self.assertEqual(main([*args, '--as-of', CUTOFF]), 0)
                self.assertEqual(json.loads(output.read_text())['facts'],
                                 convert(**candidate, dimensional_profile=profile)[0]['facts'])
                self.assertEqual(output.stat().st_mode & 0o777, 0o600)
                self.assertEqual(json.loads(stdout.getvalue()).get('dimensional_profile'), profile)

    def test_any_uri_date_union_and_typed_dimension_scalars(self):
        from .test_xbrl_typed_hypercubes import fixture
        from .test_xbrl_cross_role import edited
        from .inline_set import SCALAR_TRANSFORMATION_PROFILE
        from .test_inline_set import batch, doc, html

        schema = declaration().replace(
            b'</s:schema>',
            b'<s:element name="Homepage" type="x:anyURIItemType" x:periodType="instant" '
            b'substitutionGroup="x:item" nillable="true"/>'
            b'<s:element name="EventTime" type="x:dateTimeItemType" x:periodType="instant" '
            b'substitutionGroup="x:item"/></s:schema>')
        raw = xml(
            '<g:Homepage id="uri" contextRef="I" xml:lang="en">  https://example.com/ir?a=1&amp;b=%2F#top  </g:Homepage>'
            '<g:Homepage id="urinil" contextRef="I" xsi:nil="true"/>'
            '<g:EventTime id="dateOnly" contextRef="I"> 2024-02-29 </g:EventTime>'
            '<g:EventTime id="dateTime" contextRef="I">2024-02-29T12:30:00Z</g:EventTime>'
        )
        report, _ = convert(**entry(raw, schema))
        self.assertEqual(report['facts']['uri']['value'], 'https://example.com/ir?a=1&b=%2F#top')
        self.assertNotIn('language', report['facts']['uri']['dimensions'])
        self.assertIsNone(report['facts']['urinil']['value'])
        self.assertEqual(report['facts']['dateOnly']['value'], '2024-02-29')
        self.assertEqual(report['facts']['dateTime']['value'], '2024-02-29T12:30:00Z')
        for bad_uri in ('https://example.com/%2G', 'https://example.com/a#b#c', 'https://[bad]/path'):
            with self.subTest(bad_uri=bad_uri), self.assertRaisesRegex(XBRLError, 'typed_any_uri_lexical'):
                convert(**entry(xml(f'<g:Homepage id="u" contextRef="I">{bad_uri}</g:Homepage>'), schema))

        inline = html(
            '<ix:nonNumeric name="g:Homepage" id="uri" contextRef="D"> https://example.com/report </ix:nonNumeric>'
            '<ix:nonNumeric name="g:EventTime" id="dt" contextRef="D" '
            'xmlns:ixt4="http://www.xbrl.org/inlineXBRL/transformation/2020-02-12" '
            'format="ixt4:date-monthname-day-year-en">February 29, 2024</ix:nonNumeric>',
            resources=True,
        )
        inline_batch = batch([doc('uri.xhtml', inline)])
        tax = inline_batch['taxonomy_documents'][0]
        tax['raw'] = tax['raw'].replace(
            b'</s:schema>',
            b'<s:element name="Homepage" type="x:anyURIItemType" x:periodType="duration" substitutionGroup="x:item"/>'
            b'<s:element name="EventTime" type="x:dateTimeItemType" x:periodType="duration" substitutionGroup="x:item"/>'
            b'</s:schema>')
        tax['sha256'] = hashlib.sha256(tax['raw']).hexdigest()
        inline_report, _ = convert_inline(**inline_batch, transformation_profile=SCALAR_TRANSFORMATION_PROFILE)
        self.assertEqual(inline_report['facts']['uri']['value'], 'https://example.com/report')
        self.assertEqual(inline_report['facts']['dt']['value'], '2024-02-29')

        for kind, raw_member, expected in (
            ('s:anyURI', ' https://example.com/segment#a ', 'https://example.com/segment#a'),
            ('x:dateUnion', ' 2024-02-29 ', '2024-02-29'),
            ('x:dateUnion', '2024-02-29T08:00:00Z', '2024-02-29T08:00:00Z'),
        ):
            with self.subTest(typed_kind=kind):
                item = fixture(raw_member, kind)
                edited(item, 1, item['documents'][1]['raw'].replace(
                    b'urn:authored:closed', b'http://www.xbrl.org/2003/role/link'))
                item['raw'] = item['raw'].replace(b'<g:Assets ', b'<g:Assets decimals="INF" ')
                item['manifest']['source_sha256'] = hashlib.sha256(item['raw']).hexdigest()
                typed_report, _ = convert(**item, dimensional_profile=EFFECTIVE_DOMAIN_PROFILE)
                fact, = typed_report['facts'].values()
                self.assertEqual([v for k, v in fact['dimensions'].items() if k.endswith(':DeskAxis')], [expected])

    def test_derived_nonnumeric_restrictions_and_dtr_types_in_xml_and_inline(self):
        from .inline_set import SCALAR_TRANSFORMATION_PROFILE
        from .test_inline_set import batch, doc, html

        dtr = 'http://www.xbrl.org/dtr/type/2022-03-31'
        dtr_xsd = (
            f'<s:schema xmlns:s="http://www.w3.org/2001/XMLSchema" xmlns:x="http://www.xbrl.org/2003/instance" '
            f'xmlns:dtr="{dtr}" targetNamespace="{dtr}" elementFormDefault="qualified">'
            '<s:complexType name="domainItemType"><s:simpleContent><s:restriction base="x:stringItemType"/>'
            '</s:simpleContent></s:complexType>'
            '<s:complexType name="noLangTokenItemType"><s:simpleContent><s:restriction base="x:tokenItemType"/>'
            '</s:simpleContent></s:complexType>'
            '<s:complexType name="SQNameItemType"><s:simpleContent><s:restriction base="x:tokenItemType"/>'
            '</s:simpleContent></s:complexType>'
            '<s:complexType name="SQNamesItemType"><s:simpleContent><s:restriction base="x:tokenItemType"/>'
            '</s:simpleContent></s:complexType>'
            '<s:complexType name="prefixedContentItemType"><s:simpleContent><s:restriction base="x:tokenItemType"/>'
            '</s:simpleContent></s:complexType></s:schema>'
        ).encode()

        ext_types = (
            f'<s:import namespace="{dtr}" schemaLocation="dtr.xsd"/>'
            '<s:complexType name="fiscalPeriodItemType"><s:simpleContent><s:restriction base="x:tokenItemType">'
            '<s:enumeration value="FY"/><s:enumeration value="Q1"/><s:enumeration value="Q2"/>'
            '</s:restriction></s:simpleContent></s:complexType>'
            '<s:complexType name="cikItemType"><s:simpleContent><s:restriction base="dtr:noLangTokenItemType">'
            '<s:pattern value="[0-9]{10}"/><s:length value="10"/>'
            '</s:restriction></s:simpleContent></s:complexType>'
            '<s:complexType name="textBlockItemType"><s:simpleContent><s:restriction base="x:stringItemType">'
            '<s:minLength value="2"/>'
            '</s:restriction></s:simpleContent></s:complexType>'
            '<s:complexType name="codeRestrictionItemType"><s:simpleContent>'
            '<s:restriction base="x:QNameItemType" xmlns:k="urn:authored:code">'
            '<s:enumeration value="k:North"/><s:enumeration value="k:South"/>'
            '</s:restriction></s:simpleContent></s:complexType>'
        ).encode()

        def build_schema(period):
            base_schema = declaration(period=period).replace(
                b'<s:schema ', f'<s:schema xmlns:g="{NS}" xmlns:dtr="{dtr}" '.encode(), 1)
            elements = (
                f'<s:element name="FiscalPeriod" type="g:fiscalPeriodItemType" x:periodType="{period}" substitutionGroup="x:item"/>'
                f'<s:element name="EntityCIK" type="g:cikItemType" x:periodType="{period}" substitutionGroup="x:item"/>'
                f'<s:element name="PolicyBlock" type="g:textBlockItemType" x:periodType="{period}" substitutionGroup="x:item"/>'
                f'<s:element name="DomainLabel" type="dtr:domainItemType" x:periodType="{period}" substitutionGroup="x:item"/>'
                f'<s:element name="DeskCode" type="g:codeRestrictionItemType" x:periodType="{period}" substitutionGroup="x:item"/>'
                f'<s:element name="SchemeRef" type="dtr:SQNameItemType" x:periodType="{period}" substitutionGroup="x:item"/>'
                f'<s:element name="SchemeRefs" type="dtr:SQNamesItemType" x:periodType="{period}" substitutionGroup="x:item"/>'
                f'<s:element name="UnsupportedPrefixed" type="dtr:prefixedContentItemType" x:periodType="{period}" substitutionGroup="x:item"/>'
            ).encode()
            return base_schema.replace(b'</s:schema>', ext_types + elements + b'</s:schema>')

        raw = xml(
            '<g:FiscalPeriod id="fp" contextRef="I">  Q1  </g:FiscalPeriod>'
            '<g:EntityCIK id="cik" contextRef="I"> 0000320193 </g:EntityCIK>'
            '<g:PolicyBlock id="block" contextRef="I">   Revenue\tPolicy </g:PolicyBlock>'
            '<g:DomainLabel id="dom" contextRef="I">  Member  </g:DomainLabel>'
            '<g:DeskCode id="qcode" contextRef="I" xmlns:p="urn:authored:code"> p:North </g:DeskCode>'
            '<g:SchemeRef id="sq" contextRef="I" xmlns:lei="http://standards.iso.org/iso/17442"> lei:549300:ABC </g:SchemeRef>'
            '<g:SchemeRefs id="sqs" contextRef="I" xmlns:lei="http://standards.iso.org/iso/17442" '
            'xmlns:p="urn:authored:code">  lei:A:1   p:North </g:SchemeRefs>'
        ).replace(b'<x:xbrl ', b'<x:xbrl xml:lang="EN-us" ', 1)
        candidate = entry(raw, build_schema('instant'))
        candidate['documents'].append({'uri': BASE + 'dtr.xsd', 'raw': dtr_xsd,
                                       'sha256': hashlib.sha256(dtr_xsd).hexdigest()})
        report, _ = convert(**candidate)
        self.assertEqual(report['facts']['fp']['value'], 'Q1')
        self.assertEqual(report['facts']['fp']['dimensions'].get('language'), 'en-us')
        self.assertEqual(report['facts']['cik']['value'], '0000320193')
        self.assertNotIn('language', report['facts']['cik']['dimensions'])
        self.assertEqual(report['facts']['block']['value'], '   Revenue\tPolicy ')
        self.assertEqual(report['facts']['block']['dimensions'].get('language'), 'en-us')
        self.assertEqual(report['facts']['dom']['value'], '  Member  ')
        self.assertNotIn('language', report['facts']['dom']['dimensions'])
        qprefix, qlocal = report['facts']['qcode']['value'].split(':')
        self.assertEqual((qlocal, report['documentInfo']['namespaces'][qprefix]), ('North', 'urn:authored:code'))
        sq_prefix, sq_local = report['facts']['sq']['value'].split(':', 1)
        self.assertEqual((sq_local, report['documentInfo']['namespaces'][sq_prefix]),
                         ('549300:ABC', 'http://standards.iso.org/iso/17442'))
        self.assertEqual(report['facts']['sqs']['value'], f'{sq_prefix}:A:1 {qprefix}:North')

        for old, new, error in (
            (b'Q1', b'Q3', 'oim_derived_enumeration_violation'),
            (b'0000320193 </g:EntityCIK>', b'000032019A </g:EntityCIK>', 'oim_derived_pattern_violation'),
            (b'   Revenue\tPolicy ', b'X', 'oim_derived_length_violation'),
            (b'p:North </g:DeskCode>', b'p:West </g:DeskCode>', 'oim_derived_enumeration_violation'),
            (b'lei:549300:ABC', b'unbound:549300', 'oimce:unboundPrefix'),
        ):
            with self.subTest(error=error), self.assertRaisesRegex(XBRLError, error):
                mutated = raw.replace(old, new, 1)
                convert(**{**candidate, 'raw': mutated, 'manifest': manifest(mutated)})

        prefixed_raw = xml('<g:UnsupportedPrefixed id="up" contextRef="I">x:y</g:UnsupportedPrefixed>')
        with self.assertRaisesRegex(XBRLError, 'oime:unsupportedConceptDataType'):
            convert(**{**candidate, 'raw': prefixed_raw, 'manifest': manifest(prefixed_raw)})

        inline_markup = html(
            '<div xml:lang="EN-us" xmlns:p="urn:authored:code" xmlns:ixt4="http://www.xbrl.org/inlineXBRL/transformation/2020-02-12">'
            '<ix:nonNumeric name="g:FiscalPeriod" id="fp" contextRef="D"> Q2 </ix:nonNumeric>'
            '<ix:nonNumeric name="g:EntityCIK" id="cik" contextRef="D">0000320193</ix:nonNumeric>'
            '<ix:nonNumeric name="g:DeskCode" id="qcode" contextRef="D">p:South</ix:nonNumeric>'
            '<ix:nonNumeric name="g:Flag" id="flag" contextRef="D" format="ixt4:fixed-true">Yes</ix:nonNumeric>'
            '</div>',
            resources=True,
        )
        inline_inputs = batch([doc('derived-inline.xhtml', inline_markup)])
        inline_schema = build_schema('duration').replace(
            b'</s:schema>',
            b'<s:element name="Flag" type="x:booleanItemType" x:periodType="duration" substitutionGroup="x:item"/></s:schema>')
        inline_inputs['taxonomy_documents'] = [
            {'uri': BASE + 'authored.xsd', 'raw': inline_schema, 'sha256': hashlib.sha256(inline_schema).hexdigest()},
            {'uri': BASE + 'dtr.xsd', 'raw': dtr_xsd, 'sha256': hashlib.sha256(dtr_xsd).hexdigest()},
        ]
        inline_report, _ = convert_inline(**inline_inputs, transformation_profile=SCALAR_TRANSFORMATION_PROFILE)
        self.assertEqual(inline_report['facts']['fp']['value'], 'Q2')
        self.assertEqual(inline_report['facts']['fp']['dimensions'].get('language'), 'en-us')
        self.assertNotIn('language', inline_report['facts']['cik']['dimensions'])
        self.assertEqual(inline_report['facts']['flag']['value'], 'true')
        iq_prefix, iq_local = inline_report['facts']['qcode']['value'].split(':')
        self.assertEqual((iq_local, inline_report['documentInfo']['namespaces'][iq_prefix]),
                         ('South', 'urn:authored:code'))

    def test_inline_explanatory_fact_relationships_sort_orders_and_reject_cycles_or_cross_target(self):
        from .test_inline_set import batch, doc, html, numeric

        arcrole = 'http://www.xbrl.org/2009/arcrole/fact-explanatoryFact'
        facts = (numeric('100', attrs=' id="claim"') +
                 numeric('40', attrs=' id="second"') +
                 numeric('60', attrs=' id="first"') +
                 numeric('10', attrs=' id="early"'))
        raw = html(facts, resources=True).replace(
            b'</ix:resources>',
            (f'<ix:relationship arcrole="{arcrole}" fromRefs="claim" toRefs="second first" order="2.5"/>'
             f'<ix:relationship arcrole="{arcrole}" fromRefs="claim" toRefs="early" order="0.5"/>'
             '</ix:resources>').encode())
        report, receipt = convert_inline(**batch([doc('exp.xhtml', raw)]))
        self.assertEqual(report['facts']['claim']['links'],
                         {'explanatoryFact': {'_': ['early', 'first', 'second']}})
        self.assertEqual(report['documentInfo']['linkTypes'], {'explanatoryFact': arcrole})
        self.assertEqual(report['documentInfo']['linkGroups'], {'_': 'http://www.xbrl.org/2003/role/link'})
        self.assertEqual(len(receipt['inline_footnote_scope_sha256']), 64)

        cyclic = raw.replace(b'</ix:resources>',
                             f'<ix:relationship arcrole="{arcrole}" fromRefs="first" toRefs="second"/></ix:resources>'.encode())
        with self.assertRaisesRegex(XBRLError, 'inline_set_explanatory_fact_cycle'):
            convert_inline(**batch([doc('exp.xhtml', cyclic)]))

        multi = html(numeric('100', attrs=' id="main"') +
                     numeric('50', attrs=' id="other" target="Supplement"'), resources=True)
        multi = multi.replace(
            b'</ix:references>',
            b'</ix:references><ix:references target="Supplement"><l:schemaRef xl:type="simple" xl:href="authored.xsd"/></ix:references>')
        multi = multi.replace(
            b'</ix:resources>',
            f'<ix:relationship arcrole="{arcrole}" fromRefs="main" toRefs="other"/></ix:resources>'.encode())
        with self.assertRaisesRegex(XBRLError, 'inline_set_explanatory_fact_cross_target'):
            convert_inline(**batch([doc('multi.xhtml', multi)]), target_name='')

