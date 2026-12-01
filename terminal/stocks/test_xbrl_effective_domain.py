"""Authored coverage of Dimensions 1.0 §2.5.3.3 effective-domain exclusions."""
import unittest

from .service import StockWorkspace
from .test_xbrl_cross_role import ROLES, edited, fixture, inputs, proof, rehash
from .test_xbrl_dimensions import arc
from .test_xbrl_instance import NS
from .xbrl_collection import FilingCollection
from .xbrl_dimensions import EFFECTIVE_DOMAIN_PROFILE, EMPTY_CUBE_PROFILE, corroborate
from .xbrl_instance import XBRLError, selected_financials
from .xbrl_product import company_contract


def overlapping_domains(member='Leaf', *, root_first=False):
    entry = fixture(member)
    original_root = arc('dimension-domain', 'axis', 'domain', f'xd:targetRole="{ROLES[3]}"')
    second_root = arc('dimension-domain', 'axis', 'south', f'xd:targetRole="{ROLES[3]}"')
    original_south = arc('domain-member', 'domain', 'south')
    excluded_north = arc('domain-member', 'south', 'north',
                         f'xd:targetRole="{ROLES[4]}" xd:usable="false"')
    roots = second_root + original_root if root_first else original_root + second_root
    raw = entry['documents'][1]['raw'].replace(original_root.encode(), roots.encode())
    edited(entry, 1, raw.replace(original_south.encode(), excluded_north.encode()))
    return entry


def derive(entry, profile=EFFECTIVE_DOMAIN_PROFILE):
    parsed, dts = inputs(entry)
    return corroborate(parsed, dts, profile=profile, documents=entry['documents'],
                       instance_uri=entry['instance_uri'])


class EffectiveDomain(unittest.TestCase):
    def test_unusable_path_excludes_shared_member_without_pruning_descendants(self):
        for root_first in (False, True):
            with self.subTest(root_first=root_first):
                entry = overlapping_domains(root_first=root_first)
                result = derive(entry)
                self.assertEqual(result['schema'], 'gig.sec.xbrl.dimensional_instance.v23')
                self.assertEqual(proof(result)['profile'], EFFECTIVE_DOMAIN_PROFILE)
                assignment = proof(result)['facts'][0]['alternatives'][0]['assignments'][0]
                self.assertTrue(assignment['hypercube_valid'])
                self.assertEqual(result['facts'], inputs(entry)[0]['facts'])
                self.assertFalse(selected_financials(result)['history']['assets'])
                with self.assertRaisesRegex(XBRLError, 'usability_ambiguous'):
                    derive(entry, EMPTY_CUBE_PROFILE)
                with self.assertRaisesRegex(XBRLError, 'member_without_supplied_domain'):
                    derive(overlapping_domains('North', root_first=root_first))

    def test_shared_domain_suffix_cannot_hide_a_cross_role_directed_cycle(self):
        for cached_first in (False, True):
            with self.subTest(cached_first=cached_first):
                entry = fixture('South')
                if cached_first:
                    schema = entry['documents'][0]['raw'].replace(b'name="Domain"', b'name="ZDomain"')
                    edited(entry, 0, schema)
                root = arc('dimension-domain', 'axis', 'domain', f'xd:targetRole="{ROLES[3]}"')
                south_root = arc('dimension-domain', 'axis', 'south', f'xd:targetRole="{ROLES[3]}"')
                roots = south_root + root if cached_first else root + south_root
                north = arc('domain-member', 'domain', 'north', f'xd:targetRole="{ROLES[4]}"')
                south = arc('domain-member', 'domain', 'south')
                recurrence = arc('domain-member', 'south', 'domain', f'xd:targetRole="{ROLES[4]}"')
                raw = entry['documents'][1]['raw'].replace(root.encode(), roots.encode())
                edited(entry, 1, raw.replace((north + south).encode(), (south + recurrence).encode()))
                with self.assertRaisesRegex(XBRLError, 'domain_cycle'):
                    derive(entry)

    def test_shared_domain_suffix_counts_its_full_depth(self):
        for depth in (30, 31):
            for cached_first in (False, True):
                with self.subTest(depth=depth, cached_first=cached_first):
                    entry = fixture(f'Node{depth}')
                    nodes = range(1, depth + 1)
                    declarations = ''.join(
                        f'<s:element id="n{i}" name="Node{i}" substitutionGroup="x:item" x:periodType="duration"/>'
                        for i in nodes)
                    schema = entry['documents'][0]['raw']
                    if cached_first:
                        schema = schema.replace(b'name="Domain"', b'name="ZDomain"')
                    edited(entry, 0, schema.replace(b'</s:schema>', declarations.encode() + b'</s:schema>'))
                    locators = ''.join(f'<l:loc xl:type="locator" xl:label="n{i}" xl:href="authored.xsd#n{i}"/>'
                                       for i in nodes)
                    links = ''.join(arc('domain-member', 'north' if i == 1 else f'n{i - 1}', f'n{i}')
                                    for i in nodes)
                    root = arc('dimension-domain', 'axis', 'domain', f'xd:targetRole="{ROLES[3]}"')
                    north_root = arc('dimension-domain', 'axis', 'north', f'xd:targetRole="{ROLES[3]}"')
                    roots = north_root + root if cached_first else root + north_root
                    raw = entry['documents'][1]['raw'].replace(root.encode(), roots.encode())
                    north = arc('domain-member', 'domain', 'north', f'xd:targetRole="{ROLES[4]}"')
                    leaf = arc('domain-member', 'north', 'leaf')
                    raw = raw.replace(leaf.encode(), b'')
                    # Keep the shared suffix in the same role as both roots.
                    edited(entry, 1, raw.replace(north.encode(),
                                 (locators + arc('domain-member', 'domain', 'north') + leaf + links).encode()))
                    if depth == 30:
                        self.assertTrue(proof(derive(entry))['facts'][0]['alternatives'][0]['valid'])
                    else:
                        with self.assertRaisesRegex(XBRLError, 'domain_depth'):
                            derive(entry)

    def test_converging_inheritance_respects_consecutive_role_states(self):
        from .test_xbrl_inherited_cross_role import fixture as inherited_fixture
        entry = inherited_fixture(cubes=1, diamond=True)
        raw = entry['documents'][1]['raw']
        peer_to_assets = arc('domain-member', 'peer', 'assets').encode()
        to_parent = arc('domain-member', 'peer', 'parent0', f'xd:targetRole="{ROLES[5]}"').encode()
        to_assets = arc('domain-member', 'parent0', 'assets').encode()
        prefix = f'<l:definitionLink xl:type="extended" xl:role="{ROLES[5]}">'.encode()
        locators = b''.join(
            f'<l:loc xl:type="locator" xl:label="{name}" xl:href="authored.xsd#{name}"/>'.encode()
            for name in ('parent0', 'assets'))
        switched = raw.replace(peer_to_assets, to_parent).replace(to_assets, b'')
        edited(entry, 1, switched.replace(b'</l:linkbase>',
                                         prefix + locators + to_assets + b'</l:definitionLink></l:linkbase>'))
        result = derive(entry)
        alternative, = proof(result)['facts'][0]['alternatives']
        self.assertEqual(alternative['primary_ancestors'],
                         sorted('{' + NS + '}' + name for name in ('Assets', 'Parent0', 'Parent1', 'Peer')))
        assignment, = alternative['assignments']
        self.assertTrue(assignment['inherited'])
        with self.assertRaisesRegex(XBRLError, 'ambiguous_target_roles'):
            derive(entry, EMPTY_CUBE_PROFILE)

        disconnected = switched.replace(to_parent, b'')
        edited(entry, 1, disconnected.replace(b'</l:linkbase>',
                                             prefix + locators + to_assets + b'</l:definitionLink></l:linkbase>'))
        with self.assertRaisesRegex(XBRLError, 'no_applicable_base'):
            derive(entry)

        # Opposite concept edges occur on distinct paths, never consecutively.
        # The alternate Peer state must not borrow the assignment-role edge.
        opposite = arc('domain-member', 'parent0', 'peer', f'xd:targetRole="{ROLES[4]}"').encode()
        unrelated = switched.replace(to_parent, to_parent + opposite)
        full = unrelated.replace(b'</l:linkbase>',
                                 prefix + locators + to_assets + b'</l:definitionLink></l:linkbase>')
        edited(entry, 1, full)
        alternative, = proof(derive(entry))['facts'][0]['alternatives']
        self.assertEqual(alternative['primary_ancestors'],
                         sorted('{' + NS + '}' + name for name in ('Assets', 'Parent0', 'Parent1', 'Peer')))

        # A return to Peer is still invalid when the role really is consecutive.
        recurring = arc('domain-member', 'parent0', 'peer', f'xd:targetRole="{ROLES[4]}"').encode()
        peer_locator = b'<l:loc xl:type="locator" xl:label="peer" xl:href="authored.xsd#peer"/>'
        edited(entry, 1, full.replace(prefix + locators, prefix + locators + peer_locator + recurring))
        with self.assertRaisesRegex(XBRLError, 'primary_cycle'):
            derive(entry)

    def test_named_atomic_restrictions_are_replayed_from_original_schema(self):
        from .test_xbrl_typed_hypercubes import fixture as typed_fixture

        def original(base, lexical, attributes='', facet=''):
            declarations = (
                f'<s:simpleType name="CodeBase"><s:restriction base="s:{base}">'
                f'{facet}</s:restriction></s:simpleType>'
                '<s:simpleType name="CodeChild"><s:restriction base="g:CodeBase"/></s:simpleType>')
            entry = typed_fixture(lexical, 'g:CodeChild', member_attrs=attributes, extra_types=declarations)
            edited(entry, 0, entry['documents'][0]['raw'].replace(
                b'<s:schema ', f'<s:schema xmlns:g="{NS}" '.encode(), 1))
            edited(entry, 1, entry['documents'][1]['raw'].replace(
                b'urn:authored:closed', b'http://www.xbrl.org/2003/role/link'))
            return entry

        cases = (
            ('boolean', ' 1 ', '', 'BOOLEAN_LEXICAL_VALIDATED'),
            ('QName', 'p:North', 'xmlns:p="urn:desk"', 'QNAME_LEXICAL_VALIDATED'),
            ('hexBinary', '00ff', '', 'BINARY_LEXICAL_VALIDATED'),
            ('date', '2024-02-29Z', '', 'TEMPORAL_LEXICAL_VALIDATED'),
        )
        for base, lexical, attributes, expected in cases:
            with self.subTest(base=base):
                entry = original(base, lexical, attributes, '<s:whiteSpace value="collapse"/>')
                result = derive(entry)
                receipt = proof(result)['facts'][0]['typed_members'][0]
                validation = receipt['scalar_validation']
                self.assertEqual(validation['validation'], expected)
                self.assertTrue(validation['resolved_type'].endswith('}' + base))
                self.assertEqual([part['type'].split('}')[1] for part in validation['restrictions']],
                                 ['CodeChild', 'CodeBase'])
                self.assertFalse(selected_financials(result)['history']['assets'])
                validation['restrictions'].pop()
                rehash(result)
                with self.assertRaisesRegex(XBRLError, 'dimensional_result_contract'):
                    selected_financials(result)

        for base, lexical, facet, expected in (
            ('boolean', 'true', '<s:whiteSpace value="replace"/>', 'whitespace_inheritance'),
            ('boolean', 'TRUE', '', 'boolean_lexical'),
            ('QName', 'unbound:North', '', 'qname_unbound_prefix'),
            ('hexBinary', '0', '', 'hex_binary_lexical'),
            ('date', '2023-02-29', '', 'temporal'),
            ('boolean', 'false', '<s:pattern value="false"/>', 'scalar_semantics_unsupported'),
        ):
            with self.subTest(base=base, lexical=lexical, facet=facet), self.assertRaisesRegex(XBRLError, expected):
                derive(original(base, lexical, facet=facet))

    def test_collection_admission_and_retained_proof_validation(self):
        entry = overlapping_domains()
        collection = FilingCollection('0000320193')
        collection.ingest_dts_batch([entry], dimensional_profile=EFFECTIVE_DOMAIN_PROFILE)
        workspace = StockWorkspace(environment={})
        self.assertFalse(workspace.admit_xbrl_collection('AAPL', collection)['provider_requested'])
        company = company_contract(workspace, 'AAPL', '2024-02-02T00:00:00Z',
                                   profile='accuracy-extension-v2')
        self.assertEqual(company['dimensional_admission']['profile'], EFFECTIVE_DOMAIN_PROFILE)
        self.assertEqual(company['dimensional_admission']['valid_role_assignments'], 1)
        self.assertFalse(company['dimensional_admission']['dimensional_values_promoted'])
        retained = next(iter(collection._filings.values()))
        proof(retained)['facts'][0]['alternatives'][0]['assignments'][0]['hypercube_valid'] = False
        rehash(retained)
        with self.assertRaisesRegex(XBRLError, 'dimensional_result_contract'):
            workspace.admit_xbrl_collection('AAPL', collection)

    def test_inline_collection_retains_the_same_exclusion_rules(self):
        from .test_inline_set import doc, html

        entry = overlapping_domains()
        source = entry['raw'].decode()
        resources = source[source.index('<x:context'):source.index('<g:Assets')]
        page = html('', resources=True).decode()
        page = page[:page.index('<x:context')] + resources + page[page.index('</ix:resources>'):]
        page = page.replace('<html ', '<html xmlns:d="http://xbrl.org/2006/xbrldi" ', 1)
        facts = html('<ix:nonFraction name="g:Assets" contextRef="I" unitRef="USD">1000</ix:nonFraction>')
        collection = FilingCollection('0000320193')
        collection.ingest_inline_set_batch([{
            'documents': [doc('resources.xhtml', page.encode()), doc('facts.xhtml', facts)],
            'concepts': entry['concepts'],
            'taxonomy_documents': entry['documents'],
        }], dimensional_profile=EFFECTIVE_DOMAIN_PROFILE)
        retained = next(iter(collection._filings.values()))
        self.assertEqual(retained['schema'], 'gig.sec.xbrl.dimensional_inline_set.v23')
        self.assertFalse(selected_financials(retained)['history']['assets'])
