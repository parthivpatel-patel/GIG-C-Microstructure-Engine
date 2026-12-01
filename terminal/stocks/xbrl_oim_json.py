"""Bounded private XBRL-XML to xBRL-JSON conversion over original bytes.

XBRL-XML §§2–3 and xBRL-JSON §§4–5, 2021 recommendations corrected 2023-04-19.
Original XML and Inline support bounded numeric and standard string-family facts.
Original XML additionally supports standard Boolean, QName, binary and temporal items.
Original XML and Inline also admit standard plain-text footnotes.
Original XML admits same-document explanatory fact links.
"""
from datetime import date, timedelta
from decimal import Decimal
from html import escape
import re

from .xbrl_binding import bind_declarations
from .xbrl_dimensions import EFFECTIVE_DOMAIN_PROFILE, corroborate
from .xbrl_dts import discover, discover_inline_set
from .xbrl_instance import I, ISO, L, X, XL, XBRLError, _interpret_instance, canonical, digest, parse_xml, tag, validate_manifest
from .xbrl_typed_dimensions import BINARY_TYPES, TEMPORAL_TYPES, _binary_value, _qname_value, _string_value, _temporal
from .xbrl_types import BOUNDS_PROFILE, INTEGER_BOUNDS, XS, _numeric_unit_check, _resolve, _value_check

DOCUMENT_TYPE = 'https://xbrl.org/2021/xbrl-json'
CIK_SCHEME = 'http://www.sec.gov/CIK'
MAX_OUTPUT = 4 * 1024 * 1024
XML = 'http://www.w3.org/XML/1998/namespace'
XML_LANG = tag(XML, 'lang')
LANGUAGE = re.compile(r'[A-Za-z]{1,8}(?:-[A-Za-z0-9]{1,8}){0,15}\Z')
STRING_ITEMS = {tag(X, name + 'ItemType'): name for name in
                ('string', 'normalizedString', 'token', 'language', 'Name', 'NCName')}
# OIM 1.0 REC §3.3 excludes xs:language, xs:Name and their derived
# types from text facts. XSD 1.0 derives NCName by restriction of Name.
LANGUAGE_BEARING_ITEMS = {'string', 'normalizedString', 'token'}
BOOLEAN_ITEM = tag(X, 'booleanItemType')
QNAME_ITEM = tag(X, 'QNameItemType')
BINARY_ITEMS = {tag(X, kind + 'ItemType'): kind for kind in BINARY_TYPES.values()}
TEMPORAL_ITEMS = {tag(X, kind + 'ItemType'): kind for kind in TEMPORAL_TYPES.values()}
SCALAR_ITEMS = {BOOLEAN_ITEM, QNAME_ITEM} | BINARY_ITEMS.keys() | TEMPORAL_ITEMS.keys()
FOOTNOTE_LINK = tag(L, 'footnoteLink')
ARCROLE_REF = tag(L, 'arcroleRef')
FOOTNOTE_ROLE = 'http://www.xbrl.org/2003/role/footnote'
FOOTNOTE_GROUP = 'http://www.xbrl.org/2003/role/link'
FOOTNOTE_ARCROLE = 'http://www.xbrl.org/2003/arcrole/fact-footnote'
EXPLANATORY_ARCROLE = 'http://www.xbrl.org/2009/arcrole/fact-explanatoryFact'
EXPLANATORY_ARCROLE_HREF = (
    'http://www.xbrl.org/lrr/arcrole/factExplanatory-2009-12-16.xsd#fact-explanatoryFact'
)
RESERVED = {'http://www.xbrl.org/2009/utr': 'utr', 'https://xbrl.org/2021': 'xbrl',
            'http://www.w3.org/2001/XMLSchema': 'xs'}
NAMESPACE_URI = re.compile(r'[A-Za-z][A-Za-z0-9+.-]*:[!-~]+\Z')
NCNAME = re.compile(r'[A-Za-z_][A-Za-z0-9_.-]{0,127}\Z')
FACT_ATTRIBUTES = {'id', 'contextRef', 'unitRef', 'decimals', 'precision', tag(I, 'nil')}
TEXT_FACT_ATTRIBUTES = {'id', 'contextRef', XML_LANG, tag(I, 'nil')}
OIM_STRING_TYPES = {tag(XS, name) for name in ('normalizedString', 'token', 'language', 'Name', 'NCName')}
OIM_BINARY_TYPES = {tag(XS, name) for name in ('hexBinary', 'base64Binary')}
OIM_NIL_TYPES = OIM_STRING_TYPES | OIM_BINARY_TYPES | set(TEMPORAL_TYPES) | {
    tag(XS, name) for name in INTEGER_BOUNDS.keys() | {'decimal', 'string', 'boolean', 'QName'}
}


def _period(period):
    if period['kind'] == 'forever':
        return None
    try:
        end = (date.fromisoformat(period['end']) + timedelta(days=1)).isoformat() + 'T00:00:00'
    except OverflowError:
        raise XBRLError('oim_period_endpoint_outside_profile') from None
    if period['kind'] == 'instant':
        return end
    return period['start'] + 'T00:00:00/' + end


def _label(expanded_name, aliases):
    namespace, local = expanded_name[1:].split('}', 1)
    if not NCNAME.fullmatch(local) or not NAMESPACE_URI.fullmatch(namespace):
        raise XBRLError('oim_qname_outside_profile')
    return aliases.setdefault(namespace, RESERVED.get(namespace, f'ns{len(aliases) + 1}')) + ':' + local


def _unit(unit, aliases):
    numerator = unit['numerator']
    denominator = unit['denominator']
    if numerator == [tag(X, 'pure')] and not denominator:
        return None

    def product(measures, quotient):
        names = sorted(_label(v, aliases) for v in measures)
        joined = '*'.join(names)
        return '(' + joined + ')' if quotient and len(names) > 1 else joined

    result = product(numerator, bool(denominator))
    return result + '/' + product(denominator, True) if denominator else result


def _decimals(fact, value):
    if fact['nil'] or fact['decimals'] == 'INF' or fact['precision'] == 'INF':
        return None
    if fact['decimals'] is not None:
        return int(fact['decimals'])
    if fact['precision'] is None or fact['precision'] == '0':
        raise XBRLError('oim_numeric_accuracy_outside_profile')
    number = Decimal(value)
    # XBRL 2.1 §4.6.6 maps a nonzero precision for a zero value to infinity.
    return None if number.is_zero() else int(fact['precision']) - 1 - number.adjusted()


def _xml_ids(root, *, dimensional_conversion):
    ids = set()
    pending = [root]
    while pending:
        node = pending.pop()
        if not dimensional_conversion and node.name in (tag(X, 'segment'), tag(X, 'scenario')):
            raise XBRLError('oim_dimension_outside_profile')
        if tag(XML, 'base') in node.attrs:
            raise XBRLError('oim_xml_base_outside_profile')
        for attribute in ('id', tag(XML, 'id')):
            value = node.attrs.get(attribute)
            if value is None:
                continue
            if not NCNAME.fullmatch(value) or value in ids:
                raise XBRLError('oim_xml_id_outside_profile')
            ids.add(value)
        pending.extend(node.children)
    return ids


def _dimension_proof(parsed, dts, documents, instance_uri, allow_observed):
    placements = set()
    for context in parsed['contexts'].values():
        if context['opaque_segment']:
            raise XBRLError('oim_dimension_outside_profile')
        for dimension in context['dimensions']:
            if dimension['kind'] == 'typed' and dimension['member']['children']:
                raise XBRLError('xbrlxe:unsupportedComplexTypedDimension')
            placements.add(dimension['context_element'])
    if len(placements) > 1:
        raise XBRLError('oim_inconsistent_dimensions_container')

    derived = corroborate(bind_declarations(parsed, dts), dts, profile=EFFECTIVE_DOMAIN_PROFILE,
                          documents=documents, instance_uri=instance_uri, allow_observed=allow_observed)
    proof = derived['dts_corroboration']['dimensional_validation']
    eligible = {fact['source_fact_id'] for fact in parsed['facts']}
    records = {fact['source_fact_id']: fact for fact in proof['facts']}
    if set(records) != eligible or len(records) != len(proof['facts']):
        raise XBRLError('oim_dimensional_fact_proof_incomplete')
    return digest(proof), records


def _serialize_qname(expanded, aliases, diagnostic):
    if expanded['namespace'] is None:
        raise XBRLError(diagnostic)
    return _label(tag(expanded['namespace'], expanded['local_name']), aliases)


def _typed_value(dimension, proof, aliases):
    member = dimension['member']
    if proof is None or proof['member_tree_sha256'] != digest(member):
        raise XBRLError('oim_typed_dimension_proof_incomplete')
    scalar = proof['scalar_validation']
    validation = scalar['validation']
    if validation == 'STRING_LEXICAL_RETAINED':
        return member['text']
    if validation in ('NUMERIC_SCALAR_VALIDATED', 'BOOLEAN_LEXICAL_VALIDATED'):
        return member['text'].strip(' \t\r\n')
    if validation == 'QNAME_LEXICAL_VALIDATED':
        return _serialize_qname(scalar['expanded_value'], aliases, 'oim_typed_qname_namespace_required')
    if validation == 'XML_WHITESPACE_NORMALIZED' and scalar['resolved_type'] in OIM_STRING_TYPES:
        return scalar['normalized_value']
    if validation == 'BINARY_LEXICAL_VALIDATED' and scalar['resolved_type'] in OIM_BINARY_TYPES:
        return re.sub(r'[ \t\r\n]+', '', member['text'])
    if validation in ('TEMPORAL_LEXICAL_VALIDATED', 'DURATION_LEXICAL_VALIDATED'):
        return member['text'].strip(' \t\r\n')
    if validation == 'DECLARED_NIL_TYPED_SCALAR' and scalar['resolved_type'] in OIM_NIL_TYPES:
        return None
    raise XBRLError('oim_typed_dimension_type_outside_profile')


def convert(raw, manifest, concepts, *, instance_uri, documents, allow_observed=False,
            dimensional_profile=None):
    """Return the xBRL-JSON document and a private, deterministic lineage map."""
    if dimensional_profile not in (None, EFFECTIVE_DOMAIN_PROFILE):
        raise XBRLError('oim_dimensional_profile_outside_scope')
    dimensional_conversion = dimensional_profile is not None
    source = validate_manifest(raw, manifest, allow_observed)
    if source.get('source_url') not in (None, instance_uri):
        raise XBRLError('oim_instance_uri_mismatch')
    root = parse_xml(raw)
    parsed = _interpret_instance(root, source, concepts)
    if (any(node['name'] not in (FOOTNOTE_LINK, ARCROLE_REF) for node in parsed['unsupported_nodes'])
            or parsed.get('linkbase_references')):
        raise XBRLError('oim_instance_nodes_outside_profile')
    ids = _xml_ids(root, dimensional_conversion=dimensional_conversion)
    dts = discover(raw, instance_uri, source['source_sha256'], documents,
                   origin=source['origin'], permission_reference=manifest['permission_reference'],
                   allow_observed=allow_observed)
    if not dts['structural_closure'] or not parsed['facts']:
        raise XBRLError('oim_taxonomy_or_fact_scope')
    proof_hash, dimensional_records = (None, {})
    if dimensional_conversion:
        proof_hash, dimensional_records = _dimension_proof(parsed, dts, documents, instance_uri, allow_observed)
    footprint = _xml_footnotes(root, parsed['facts'], ids)
    report, receipt = _report(parsed, dts, ids, dimensional_profile, proof_hash, dimensional_records,
                              xml_language=root.attrs.get(XML_LANG, ''), source_nodes=root.children)
    if footprint is not None:
        _append_footnotes(report, receipt['fact_source_ids'], footprint)
        receipt['xml_footnote_scope_sha256'] = digest(footprint)
    return report, receipt


def convert_inline(documents, concepts, *, taxonomy_documents, allow_observed=False,
                   transformation_profile=None, target_name=None, dimensional_profile=None):
    """Convert one bounded Inline target using its original-source receipts."""
    from .inline_set import parse_document_set

    if dimensional_profile not in (None, EFFECTIVE_DOMAIN_PROFILE):
        raise XBRLError('oim_dimensional_profile_outside_scope')
    parsed = parse_document_set(documents, concepts, allow_observed=allow_observed,
                                transformation_profile=transformation_profile, target_name=target_name,
                                plain_footnotes=True, preserve_text_language=True)
    document_set = parsed['document_set']
    if 'fraction_scope' in document_set:
        raise XBRLError('xbrlxe:unsupportedFraction')
    if parsed['unsupported_nodes'] or not parsed['facts'] or 'linkbase_references' in document_set:
        raise XBRLError('oim_inline_nodes_outside_profile')
    ids = {fact['attributes'].get('id') for fact in parsed['facts']}
    if (len(ids) != len(parsed['facts']) or
            any(not isinstance(fact_id, str) or not NCNAME.fullmatch(fact_id) for fact_id in ids)):
        raise XBRLError('oim_inline_explicit_fact_ids_required')
    references = [entry['manifest']['permission_reference'] for entry in sorted(documents, key=lambda e: e['uri'])]
    dts = discover_inline_set(parsed, taxonomy_documents, allow_observed=allow_observed,
                              permission_references=references)
    if not dts['structural_closure']:
        raise XBRLError('oim_taxonomy_or_fact_scope')
    proof_hash, dimensional_records = (None, {})
    if dimensional_profile is not None:
        proof_hash, dimensional_records = _dimension_proof(parsed, dts, taxonomy_documents, None, allow_observed)
    else:
        bind_declarations(parsed, dts)
    report, receipt = _report(parsed, dts, ids, dimensional_profile, proof_hash, dimensional_records,
                              xml_language='')
    if 'footnotes' in document_set:
        footprint = document_set['footnotes']
        _append_footnotes(report, receipt['fact_source_ids'], footprint)
        receipt['inline_footnote_scope_sha256'] = footprint['sha256']
    receipt['inline_target'] = target_name
    receipt['inline_source_set_sha256'] = document_set['sha256']
    receipt['inline_source_report_sha256'] = parsed['canonical_sha256']
    return report, receipt


def _position_id(position, ids):
    base = 'e.' + '.'.join(map(str, position))
    candidate = base
    suffix = 1
    while candidate in ids:
        candidate = f'{base}_{suffix}'
        suffix += 1
    ids.add(candidate)
    return candidate


def _xml_footnotes(root, facts, ids):
    """Read the standard XLink base directly from an already pinned XML tree."""
    fact_ids = {fact['attributes']['id']: fact['source_fact_id'] for fact in facts if 'id' in fact['attributes']}
    notes, relationships, explanatory = [], [], []
    pairs, explanatory_pairs = set(), set()
    # XBRL Link Role Registry: explanatoryFact permits no undirected cycles.
    components = {}

    def component(fact):
        while fact in components:
            fact = components[fact]
        return fact

    references = [node for node in root.children if node.name == ARCROLE_REF]
    if references:
        expected = {tag(XL, 'type'): 'simple', tag(XL, 'href'): EXPLANATORY_ARCROLE_HREF,
                    'arcroleURI': EXPLANATORY_ARCROLE}
        if (len(references) != 1 or references[0].attrs != expected or references[0].children
                or references[0].text().strip()):
            raise XBRLError('xbrlxe:unsupportedExternalRoleRef')
    role = tag(XL, 'role')
    kind = tag(XL, 'type')
    label = tag(XL, 'label')
    for link_pos, link in enumerate(root.children, 1):
        if link.name != FOOTNOTE_LINK:
            continue
        if (link.attrs.get(kind) != 'extended' or link.attrs.get(role, FOOTNOTE_GROUP) != FOOTNOTE_GROUP
                or set(link.attrs) - {kind, role, XML_LANG} or link.text().strip() or not link.children
                or len(link.children) > 256):
            raise XBRLError('oim_xml_footnote_link_outside_profile')
        locators, resources, arcs = {}, {}, []
        for pos, node in enumerate(link.children, 1):
            attrs = node.attrs
            position = (1, link_pos, pos)
            if node.children:
                raise XBRLError('oim_xml_footnote_markup_outside_profile')
            if node.name == tag(L, 'loc'):
                href = attrs.get(tag(XL, 'href'), '')
                locator = attrs.get(label, '')
                if (set(attrs) != {kind, tag(XL, 'href'), label} or attrs[kind] != 'locator'
                        or not NCNAME.fullmatch(locator) or href[:1] != '#' or href[1:] not in fact_ids
                        or node.text().strip()):
                    raise XBRLError('oim_xml_footnote_locator_outside_profile')
                locators.setdefault(locator, []).append(fact_ids[href[1:]])
            elif node.name == tag(L, 'footnote'):
                resource = attrs.get(label, '')
                if (set(attrs) - {kind, role, label, 'id', XML_LANG} or attrs.get(kind) != 'resource'
                        or attrs.get(role, FOOTNOTE_ROLE) != FOOTNOTE_ROLE or not NCNAME.fullmatch(resource)
                        or len(notes) >= 64):
                    raise XBRLError('oim_xml_footnote_resource_outside_profile')
                language = attrs.get(XML_LANG, link.attrs.get(XML_LANG, root.attrs.get(XML_LANG, '')))
                if not language:
                    raise XBRLError('oime:missingLanguageForNoteFact')
                if not LANGUAGE.fullmatch(language):
                    raise XBRLError('oim_text_language_outside_profile')
                key = attrs.get('id')
                if key is None:
                    key = _position_id(position, ids)
                resources.setdefault(resource, []).append(key)
                notes.append({'id': key, 'language': language, 'text': node.text(), 'position': position})
            elif node.name == tag(L, 'footnoteArc'):
                source = attrs.get(tag(XL, 'from'), '')
                target = attrs.get(tag(XL, 'to'), '')
                arcrole = attrs.get(tag(XL, 'arcrole'))
                order = attrs.get('order', '1').strip(' \t\r\n')
                if (set(attrs) - {kind, tag(XL, 'arcrole'), tag(XL, 'from'), tag(XL, 'to'), 'order', 'use', 'priority'}
                        or attrs.get(kind) != 'arc' or arcrole not in (FOOTNOTE_ARCROLE, EXPLANATORY_ARCROLE)
                        or (arcrole == EXPLANATORY_ARCROLE and not references)
                        or attrs.get('use', 'optional') != 'optional'
                        or not re.fullmatch(r'[+-]?0{1,9}', attrs.get('priority', '0').strip(' \t\r\n'))
                        or not NCNAME.fullmatch(source) or not NCNAME.fullmatch(target)
                        or node.text().strip() or not re.fullmatch(
                            r'[+-]?(?:[0-9]{1,24}(?:\.[0-9]{0,12})?|\.[0-9]{1,12})',
                            order)):
                    raise XBRLError('oim_xml_footnote_arc_outside_profile')
                arcs.append((arcrole, source, target, position, order))
            else:
                raise XBRLError('oim_xml_footnote_node_outside_profile')
        if not arcs or locators.keys() & resources.keys():
            raise XBRLError('oim_xml_footnote_relationship_outside_profile')
        linked = set()
        for arcrole, source, target, position, order in arcs:
            is_note = arcrole == FOOTNOTE_ARCROLE
            targets = resources if is_note else locators
            if source not in locators or target not in targets:
                raise XBRLError('oim_xml_footnote_relationship_outside_profile')
            if is_note:
                linked.update(targets[target])
            for fact in locators[source]:
                for target_id in targets[target]:
                    key = (fact, target_id)
                    records, seen, field = ((relationships, pairs, 'footnote_id') if is_note
                                            else (explanatory, explanatory_pairs, 'target_fact_id'))
                    if key in seen or len(pairs) + len(explanatory_pairs) >= 256:
                        raise XBRLError('oim_xml_footnote_duplicate_or_relationship_budget')
                    if not is_note:
                        start, end = component(fact), component(target_id)
                        if start == end:
                            raise XBRLError('oim_xml_explanatory_fact_cycle')
                        components[start] = end
                    seen.add(key)
                    relationship = {'source_fact_id': fact, field: target_id, 'position': position}
                    if Decimal(order) != 1:
                        relationship['order'] = order
                    records.append(relationship)
        if any(key not in linked for group in resources.values() for key in group):
            raise XBRLError('xbrlxe:unlinkedFootnoteResource')
    if not notes and not explanatory:
        return None
    footprint = {'schema': 'gig.sec.xml_plain_footnotes.v1', 'notes': notes, 'relationships': relationships,
                 'arcrole': FOOTNOTE_ARCROLE, 'link_role': FOOTNOTE_GROUP}
    if explanatory:
        footprint['explanatory_relationships'] = explanatory
    return footprint


def _append_footnotes(report, lineage, footprint):
    # xBRL-JSON §5.3 maps standard footnotes to xbrl:note facts. Even
    # plain source text must be escaped because the note value is XHTML.
    info = report['documentInfo']
    info['linkTypes'] = {}
    if footprint['notes']:
        info['namespaces']['xbrl'] = 'https://xbrl.org/2021'
        info['linkTypes']['footnote'] = footprint['arcrole']
    if 'explanatory_relationships' in footprint:
        info['linkTypes']['explanatoryFact'] = EXPLANATORY_ARCROLE
    info['linkGroups'] = {'_': footprint['link_role']}
    facts = report['facts']
    fact_ids = {source: fact_id for fact_id, source in lineage.items()}
    for note in footprint['notes']:
        key = note['id']
        if key in facts:
            raise XBRLError('oim_inline_footnote_id_collision')
        dimensions = {'concept': 'xbrl:note', 'noteId': key, 'language': note['language'].lower()}
        facts[key] = {'value': escape(note['text'], quote=False).replace('\r', '&#13;'),
                      'dimensions': dimensions}
    link_types = (
        ('footnote', footprint['relationships'], 'footnote_id', None),
        ('explanatoryFact', footprint.get('explanatory_relationships', ()), 'target_fact_id', fact_ids),
    )
    ordered_xml = footprint['schema'] == 'gig.sec.xml_plain_footnotes.v1'
    for alias, relationships, field, fact_targets in link_types:
        target_groups = {}
        for row in relationships:
            target = row[field] if fact_targets is None else fact_targets[row[field]]
            order = Decimal(row.get('order', '1')) if ordered_xml else 1
            target_groups.setdefault(row['source_fact_id'], []).append((order, target))
        for source_fact_id, targets in target_groups.items():
            if ordered_xml:
                # xBRL-XML §3.3 orders effective targets by order, then target ID.
                targets.sort()
            fact = facts[fact_ids[source_fact_id]]
            fact.setdefault('links', {})[alias] = {'_': [target for _, target in targets]}
    if len(canonical(report)) > MAX_OUTPUT:
        raise XBRLError('oim_output_budget')


def _report(parsed, dts, ids, dimensional_profile, proof_hash, dimensional_records, *, xml_language=None, source_nodes=None):
    aliases = {CIK_SCHEME: 'cik', X: 'xbrli', ISO: 'iso4217'}
    facts = {}
    lineage = {}
    for fact in parsed['facts']:
        entry = dts['concepts'].get(fact['concept'])
        declared_type = entry['declaration']['type'] if entry is not None else None
        string_kind = STRING_ITEMS.get(declared_type)
        text = string_kind in LANGUAGE_BEARING_ITEMS
        scalar = source_nodes is not None and declared_type in SCALAR_ITEMS
        if string_kind is not None or scalar:
            if set(fact['attributes']) - TEXT_FACT_ATTRIBUTES:
                raise XBRLError('oim_text_fact_attributes_outside_profile' if text
                                else 'oim_scalar_fact_attributes_outside_profile')
        elif set(fact['attributes']) - FACT_ATTRIBUTES:
            raise XBRLError('oim_fact_attributes_outside_profile')
        context = parsed['contexts'][fact['context_ref']]
        if dimensional_profile is None and (context['dimensions'] or context['opaque_segment']):
            raise XBRLError('oim_dimension_outside_profile')
        unit = parsed['units'].get(fact['unit_ref'])
        if entry is None or string_kind is None and not scalar and unit is None:
            raise XBRLError('oim_numeric_declaration_required')
        declaration = entry['declaration']
        kind = context['period']['kind']
        period_type = 'duration' if kind == 'forever' else kind
        if (declaration['abstract'] or declaration['substitution_group'] != tag(X, 'item')
                or declaration['period_type'] != period_type or fact['nil'] and not declaration['nillable']):
            kind_label = 'text' if text else 'scalar' if scalar or string_kind is not None else 'numeric'
            raise XBRLError(f'oim_{kind_label}_declaration_mismatch')
        dims = {'concept': _label(fact['concept'], aliases),
                'entity': 'cik:' + context['identifier_lexical']}
        period = _period(context['period'])
        if period is not None:
            dims['period'] = period
        if string_kind is not None:
            lexical = fact['lexical_value']
            if fact['nil'] and lexical:
                raise XBRLError('oim_nil_text_fact_content')
            value = None if fact['nil'] else _string_value(lexical, string_kind)
            # xBRL-XML §3.2 uses the in-scope XML declaration. Supported
            # plain instance facts are direct children of the root, and Inline
            # virtual facts retain their original in-scope language.
            language = fact['attributes'].get(XML_LANG, xml_language)
            if text and language:
                if not LANGUAGE.fullmatch(language):
                    raise XBRLError('oim_text_language_outside_profile')
                dims['language'] = language.lower()
            accuracy = None
        elif scalar:
            lexical = fact['lexical_value']
            if fact['nil']:
                if lexical:
                    raise XBRLError('oim_nil_scalar_fact_content')
                value = None
            elif declared_type == BOOLEAN_ITEM:
                value = lexical.strip(' \t\r\n')
                if value not in ('true', 'false', '1', '0'):
                    raise XBRLError('oim_boolean_lexical')
            elif declared_type in BINARY_ITEMS:
                kind = BINARY_ITEMS[declared_type]
                _binary_value(lexical, kind)
                value = (re.sub(r'[ \t\r\n]+', '', lexical) if kind == 'base64Binary'
                         else lexical.strip(' \t\r\n'))
            elif declared_type in TEMPORAL_ITEMS:
                value = lexical.strip(' \t\r\n')
                _temporal(value, TEMPORAL_ITEMS[declared_type])
            else:
                node = source_nodes[fact['ordinal']]
                expanded = _qname_value(lexical.strip(' \t\r\n'), dict(node.ns))
                value = _serialize_qname(expanded, aliases, 'oim_fact_qname_namespace_required')
            accuracy = None
        else:
            base, path = _resolve(declaration['type'], dts.get('type_declarations', {}), BOUNDS_PROFILE)
            _value_check(fact, base, path, parsed['units'])
            if fact['nil']:
                _numeric_unit_check(base, unit)
            value = None if fact['nil'] else fact['lexical_value'].strip(' \t\r\n')
            accuracy = _decimals(fact, value)
            encoded_unit = _unit(unit, aliases)
            if encoded_unit is not None:
                dims['unit'] = encoded_unit
        # xBRL-JSON §5.2 requires reported QNames. Defaults are implicit in
        # the taxonomy, so only source dimensions enter the JSON dimensions.
        fact_proof = dimensional_records.get(fact['source_fact_id'], {})
        typed = {member['dimension']: member for member in fact_proof.get('typed_members', [])}
        for dimension in context['dimensions']:
            name = _label(dimension['dimension'], aliases)
            if name.startswith('xbrl:'):
                raise XBRLError('oim_reserved_dimension_namespace')
            if dimension['kind'] == 'explicit':
                dims[name] = _label(dimension['member'], aliases)
            else:
                dims[name] = _typed_value(dimension, typed.get(dimension['dimension']), aliases)
        record = {'value': value, 'dimensions': dims}
        if accuracy is not None:
            record['decimals'] = accuracy
        fact_id = fact['attributes'].get('id')
        if fact_id is None:
            fact_id = _position_id((1, fact['ordinal'] + 1), ids)
        facts[fact_id] = record
        lineage[fact_id] = fact['source_fact_id']
    report = {'documentInfo': {'documentType': DOCUMENT_TYPE, 'taxonomy': dts['schema_roots'],
                               'namespaces': {alias: namespace for namespace, alias in aliases.items()}},
              'facts': facts}
    if len(canonical(report)) > MAX_OUTPUT:
        raise XBRLError('oim_output_budget')
    receipt = {'source_sha256': parsed['source']['source_sha256'], 'dts_sha256': dts['canonical_sha256'],
               'fact_source_ids': lineage}
    if proof_hash is not None:
        receipt.update(dimensional_profile=dimensional_profile, dimensional_proof_sha256=proof_hash)
    return report, receipt
