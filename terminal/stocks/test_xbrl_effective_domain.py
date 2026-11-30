"""Authored coverage of Dimensions 1.0 §2.5.3.3 effective-domain exclusions."""
import unittest

from .service import StockWorkspace
from .test_xbrl_cross_role import ROLES, edited, fixture, inputs, proof, rehash
from .test_xbrl_dimensions import arc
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

    def test_converging_inheritance_respects_consecutive_role_states(self):
        from .test_xbrl_inherited_cross_role import fixture as inherited_fixture
        from .test_xbrl_instance import NS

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
