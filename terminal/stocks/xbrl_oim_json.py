"""Bounded private XBRL-XML to xBRL-JSON conversion over original bytes.

XBRL-XML §§2–3 and xBRL-JSON §§4–5, 2021 recommendations corrected 2023-04-19.
Original XML and Inline support bounded numeric, standard string-family, Boolean,
QName, SQName, anyURI, binary and temporal facts, including named simpleContent
restrictions and OIM-supported DTR item types. Original XML and Inline also admit
standard plain-text footnotes and same-target explanatory fact links.
"""
from datetime import date, timedelta
from decimal import Decimal
from html import escape
import re

from .xbrl_binding import bind_declarations
from .xbrl_dimensions import EFFECTIVE_DOMAIN_PROFILE, corroborate
from .xbrl_dts import discover, discover_inline_set
from .xbrl_instance import I, ISO, L, X, XL, XBRLError, _interpret_instance, canonical, digest, parse_xml, tag, validate_manifest
from .xbrl_typed_dimensions import (
    ANY_URI_TYPE, BINARY_TYPES, DATE_UNION_TYPE, TEMPORAL_TYPES, _any_uri_value,
    _binary_value, _date_union, _qname_value, _source_type_facets, _string_value, _temporal, _xsd_pattern,
)
from .xbrl_types import BOUNDS_PROFILE, FRACTION_TYPE, INTEGER_BOUNDS, LENGTH_FACETS, XS, _numeric_unit_check, _resolve, _value_check, fraction_type_path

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
DTR_NAMESPACE = re.compile(r'https?://www\.xbrl\.org/dtr/type/.+\Z')
DTR_NO_LANG_ITEMS = {'domainItemType': 'string', 'noLangStringItemType': 'string', 'noLangTokenItemType': 'token'}
DTR_SQNAME_ITEMS = {'SQNameItemType': False, 'SQNamesItemType': True}
BOOLEAN_ITEM = tag(X, 'booleanItemType')
QNAME_ITEM = tag(X, 'QNameItemType')
ANY_URI_ITEM = tag(X, 'anyURIItemType')
DATETIME_UNION_ITEM = tag(X, 'dateTimeItemType')
BINARY_ITEMS = {tag(X, kind + 'ItemType'): kind for kind in BINARY_TYPES.values()}
TEMPORAL_ITEMS = {tag(X, kind + 'ItemType'): kind for kind in TEMPORAL_TYPES.values() if kind != 'dateTime'}
SCALAR_ITEMS = {BOOLEAN_ITEM, QNAME_ITEM, ANY_URI_ITEM, DATETIME_UNION_ITEM} | BINARY_ITEMS.keys() | TEMPORAL_ITEMS.keys()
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
    ANY_URI_TYPE, DATE_UNION_TYPE,
    *(tag(XS, name) for name in INTEGER_BOUNDS.keys() | {'decimal', 'string', 'boolean', 'QName'}),
}


def _dtr_local(type_name):
    if type(type_name) is not str or not type_name.startswith('{'):
        return None
    namespace, local = type_name[1:].split('}', 1)
    return local if DTR_NAMESPACE.fullmatch(namespace) else None


def _sqname_token(token, namespaces, aliases):
    # OIM Common §3.1: prefix:localname separated at first colon; prefix is NCName
    # bound in in-scope namespaces, localname is any non-whitespace string (may be empty).
    if not token or ':' not in token or any(ch in ' \t\r\n' for ch in token):
        raise XBRLError('oimce:invalidSQName')
    prefix, local = token.split(':', 1)
    if not NCNAME.fullmatch(prefix):
        raise XBRLError('oimce:invalidSQName')
    namespace = XML if prefix == 'xml' else namespaces.get(prefix)
    if not namespace or prefix == 'xmlns':
        raise XBRLError('oimce:unboundPrefix')
    if not NAMESPACE_URI.fullmatch(namespace):
        raise XBRLError('oim_qname_outside_profile')
    alias = aliases.setdefault(namespace, RESERVED.get(namespace, f'ns{len(aliases) + 1}'))
    return alias + ':' + local


def _sqname_value(lexical, namespaces, aliases, *, multi):
    collapsed = re.sub(r'[ \t\r\n]+', ' ', lexical).strip(' ')
    if multi:
        if not collapsed:
            return ''
        return ' '.join(_sqname_token(part, namespaces, aliases) for part in collapsed.split(' '))
    if ' ' in collapsed:
        raise XBRLError('oimce:invalidSQName')
    return _sqname_token(collapsed, namespaces, aliases)


def _resolve_nonnumeric_type(declared_type, source_facets):
    """Resolve standard, DTR or simpleContent-restricted non-numeric item types."""
    current = declared_type
    chain = []
    seen = set()
    exclude_language = False
    while True:
        if type(current) is not str or current in seen or len(chain) >= 8:
            return None
        seen.add(current)
        dtr = _dtr_local(current)
        if dtr in DTR_NO_LANG_ITEMS:
            exclude_language = True
            entry = source_facets.get(current)
            if entry is None:
                return {'family': 'string', 'kind': DTR_NO_LANG_ITEMS[dtr], 'text': False, 'chain': chain}
            if entry['kind'] != 'simpleContent':
                return None
            chain.append(entry)
            current = entry['base']
            continue
        if dtr in DTR_SQNAME_ITEMS:
            return {'family': 'sqname', 'multi': DTR_SQNAME_ITEMS[dtr], 'text': False, 'chain': chain}
        if dtr == 'dateTimeItemType':
            return {'family': 'temporal', 'kind': 'dateTime', 'text': False, 'chain': chain}
        if dtr in ('prefixedContentItemType', 'PrefixedContentItemType'):
            raise XBRLError('oime:unsupportedConceptDataType')
        if current in STRING_ITEMS:
            kind = STRING_ITEMS[current]
            return {'family': 'string', 'kind': kind,
                    'text': kind in LANGUAGE_BEARING_ITEMS and not exclude_language, 'chain': chain}
        if current == BOOLEAN_ITEM:
            return {'family': 'boolean', 'text': False, 'chain': chain}
        if current == QNAME_ITEM:
            return {'family': 'qname', 'text': False, 'chain': chain}
        if current == ANY_URI_ITEM:
            return {'family': 'anyURI', 'text': False, 'chain': chain}
        if current == DATETIME_UNION_ITEM:
            return {'family': 'dateUnion', 'text': False, 'chain': chain}
        if current in BINARY_ITEMS:
            return {'family': 'binary', 'kind': BINARY_ITEMS[current], 'text': False, 'chain': chain}
        if current in TEMPORAL_ITEMS:
            return {'family': 'temporal', 'kind': TEMPORAL_ITEMS[current], 'text': False, 'chain': chain}
        entry = source_facets.get(current)
        if entry is None or entry['kind'] != 'simpleContent':
            return None
        chain.append(entry)
        current = entry['base']


def _apply_nonnumeric_facets(lexical, resolved, namespaces):
    """Apply inherited XSD whiteSpace, length, pattern and enumeration facets (base-to-derived)."""
    family = resolved['family']
    chain = resolved['chain']
    ranks = {'preserve': 0, 'replace': 1, 'collapse': 2}
    if family == 'string':
        kind = resolved['kind']
        whitespace = {'string': 'preserve', 'normalizedString': 'replace'}.get(kind, 'collapse')
        fixed_ws = kind not in ('string', 'normalizedString')
    else:
        whitespace = 'collapse'
        fixed_ws = True
    lengths = {}
    fixed_lengths = {}
    minimum, highest = 0, None
    patterns = []
    enum_sets = []
    for step in reversed(chain):
        facets = step['facets']
        kinds = {f['kind'] for f in facets}
        if 'length' in kinds and kinds & {'minLength', 'maxLength'}:
            raise XBRLError('oim_derived_length_facet_combination')
        step_patterns = []
        step_enums = []
        for facet in facets:
            fkind = facet['kind']
            fval = facet['value']
            if fkind == 'whiteSpace':
                if fval not in ranks or ranks[fval] < ranks[whitespace] or fixed_ws and fval != whitespace:
                    raise XBRLError('oim_derived_whitespace_inheritance')
                whitespace = fval
                fixed_ws = fixed_ws or facet.get('fixed', False)
            elif fkind in LENGTH_FACETS:
                if family == 'qname':
                    raise XBRLError('oim_qname_length_facet_outside_profile')
                token = fval.strip(' \t\r\n')
                if not re.fullmatch(r'\+?[0-9]{1,7}', token):
                    raise XBRLError('oim_derived_length_facet')
                bound = int(token)
                if ((fkind in fixed_lengths and fixed_lengths[fkind] != bound) or
                        (fkind == 'length' and fkind in lengths and lengths[fkind] != bound) or
                        (fkind == 'minLength' and bound < lengths.get(fkind, 0)) or
                        (fkind == 'maxLength' and bound > lengths.get(fkind, bound))):
                    raise XBRLError('oim_derived_length_inheritance')
                lengths[fkind] = bound
                if facet.get('fixed'):
                    fixed_lengths[fkind] = bound
            elif fkind == 'pattern':
                step_patterns.append(_xsd_pattern(fval))
            elif fkind == 'enumeration':
                step_enums.append((fval, facet['namespaces']))
        minimum = max(0, lengths.get('minLength', 0), lengths.get('length', 0))
        ceilings = [lengths[k] for k in ('maxLength', 'length') if k in lengths]
        highest = min(ceilings) if ceilings else None
        if highest is not None and minimum > highest:
            raise XBRLError('oim_derived_length_inheritance')
        if step_patterns:
            patterns.append(step_patterns)
        if step_enums:
            enum_sets.append(step_enums)

    if whitespace == 'collapse':
        normalized = re.sub(r'[ \t\r\n]+', ' ', lexical).strip(' ')
    elif whitespace == 'replace':
        normalized = re.sub(r'[\t\r\n]', ' ', lexical)
    else:
        normalized = lexical

    for branch_group in patterns:
        if not any(regex.fullmatch(normalized) for regex in branch_group):
            raise XBRLError('oim_derived_pattern_violation')

    if family == 'string':
        value = _string_value(lexical, resolved['kind'], whitespace)
        measured = len(value)
    elif family == 'boolean':
        if normalized not in ('true', 'false', '1', '0'):
            raise XBRLError('oim_boolean_lexical')
        value = normalized
        measured = len(value)
    elif family == 'anyURI':
        value = _any_uri_value(lexical)
        measured = len(value)
    elif family == 'dateUnion':
        _date_union(normalized)
        value = normalized
        measured = len(value)
    elif family == 'temporal':
        _temporal(normalized, resolved['kind'])
        value = normalized
        measured = len(value)
    elif family == 'binary':
        info = _binary_value(lexical, resolved['kind'])
        value = re.sub(r'[ \t\r\n]+', '', lexical) if resolved['kind'] == 'base64Binary' else normalized
        measured = info['decoded_bytes']
    elif family == 'qname':
        value = _qname_value(normalized, namespaces)
        measured = None
    else:
        value = normalized
        measured = len(value)

    if measured is not None and (measured < minimum or highest is not None and measured > highest):
        raise XBRLError('oim_derived_length_violation')

    for enum_group in enum_sets:
        if family == 'boolean':
            canonical_bool = value in ('true', '1')
            allowed = set()
            for raw_enum, _ in enum_group:
                tok = raw_enum.strip(' \t\r\n')
                if tok not in ('true', 'false', '1', '0'):
                    raise XBRLError('oim_derived_enumeration_lexical')
                allowed.add(tok in ('true', '1'))
            if canonical_bool not in allowed:
                raise XBRLError('oim_derived_enumeration_violation')
        elif family == 'qname':
            allowed = set()
            for raw_enum, enum_ns in enum_group:
                exp = _qname_value(raw_enum.strip(' \t\r\n'), enum_ns)
                if exp['namespace'] is None:
                    raise XBRLError('oim_fact_qname_namespace_required')
                allowed.add((exp['namespace'], exp['local_name']))
            if (value['namespace'], value['local_name']) not in allowed:
                raise XBRLError('oim_derived_enumeration_violation')
        elif family == 'binary':
            actual_bytes = bytes.fromhex(value) if resolved['kind'] == 'hexBinary' else __import__('base64').b64decode(value)
            allowed = set()
            for raw_enum, _ in enum_group:
                _binary_value(raw_enum, resolved['kind'])
                cleaned = re.sub(r'[ \t\r\n]+', '', raw_enum) if resolved['kind'] == 'base64Binary' else raw_enum.strip(' \t\r\n')
                allowed.add(bytes.fromhex(cleaned) if resolved['kind'] == 'hexBinary' else __import__('base64').b64decode(cleaned))
            if actual_bytes not in allowed:
                raise XBRLError('oim_derived_enumeration_violation')
        else:
            allowed = set()
            for raw_enum, _ in enum_group:
                if whitespace == 'collapse':
                    allowed.add(re.sub(r'[ \t\r\n]+', ' ', raw_enum).strip(' '))
                elif whitespace == 'replace':
                    allowed.add(re.sub(r'[\t\r\n]', ' ', raw_enum))
                else:
                    allowed.add(raw_enum)
            if value not in allowed:
                raise XBRLError('oim_derived_enumeration_violation')
    return value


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
    if validation == 'ANY_URI_LEXICAL_VALIDATED':
        return scalar['normalized_value']
    if validation == 'XML_WHITESPACE_NORMALIZED' and scalar['resolved_type'] in OIM_STRING_TYPES:
        return scalar['normalized_value']
    if validation == 'BINARY_LEXICAL_VALIDATED' and scalar['resolved_type'] in OIM_BINARY_TYPES:
        return re.sub(r'[ \t\r\n]+', '', member['text']) if scalar['resolved_type'] == tag(XS, 'base64Binary') else member['text'].strip(' \t\r\n')
    if validation in ('TEMPORAL_LEXICAL_VALIDATED', 'DURATION_LEXICAL_VALIDATED'):
        return member['text'].strip(' \t\r\n')
    if validation == 'DECLARED_NIL_TYPED_SCALAR' and scalar['resolved_type'] in OIM_NIL_TYPES:
        return None
    raise XBRLError('oim_typed_dimension_type_outside_profile')


def _check_fraction_concept(declared_type, dts, entry):
    if declared_type == FRACTION_TYPE:
        raise XBRLError('xbrlxe:unsupportedFraction')
    type_decls = dts.get('type_declarations', {})
    if declared_type in type_decls and type_decls[declared_type]['declaration'].get('derivation') == 'FRACTION_COMPLEX_CONTENT_RESTRICTION':
        fraction_type_path(declared_type, type_decls, dts.get('namespace_import_locations', {}),
                           entry['declaration']['concept'], entry['source_documents'])
        raise XBRLError('xbrlxe:unsupportedFraction')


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
    for child in root.children:
        if (child.name not in (tag(X, 'context'), tag(X, 'unit'), tag(L, 'schemaRef'), tag(L, 'linkbaseRef'),
                               FOOTNOTE_LINK, ARCROLE_REF)
                and 'contextRef' in child.attrs and child.children):
            # xBRL-XML §2.1.5: fraction concepts fail with xbrlxe:unsupportedFraction before generic child checks.
            if {c.name for c in child.children} <= {tag(X, 'numerator'), tag(X, 'denominator')}:
                raise XBRLError('xbrlxe:unsupportedFraction')
    parsed = _interpret_instance(root, source, concepts)
    if parsed.get('linkbase_references'):
        raise XBRLError('xbrlxe:unsupportedLinkbaseReference')
    if any(node['name'] not in (FOOTNOTE_LINK, ARCROLE_REF) for node in parsed['unsupported_nodes']):
        raise XBRLError('oim_instance_nodes_outside_profile')
    ids = _xml_ids(root, dimensional_conversion=dimensional_conversion)
    dts = discover(raw, instance_uri, source['source_sha256'], documents,
                   origin=source['origin'], permission_reference=manifest['permission_reference'],
                   allow_observed=allow_observed)
    if not dts['structural_closure'] or not parsed['facts']:
        raise XBRLError('oim_taxonomy_or_fact_scope')
    source_facets = _source_type_facets(dts, documents)
    proof_hash, dimensional_records = (None, {})
    if dimensional_conversion:
        proof_hash, dimensional_records = _dimension_proof(parsed, dts, documents, instance_uri, allow_observed)
    footprint = _xml_footnotes(root, parsed['facts'], ids)
    fact_namespaces = {fact['source_fact_id']: {k or '': v for k, v in root.children[fact['ordinal']].ns}
                       for fact in parsed['facts']}
    report, receipt = _report(parsed, dts, ids, dimensional_profile, proof_hash, dimensional_records,
                              xml_language=root.attrs.get(XML_LANG, ''), fact_namespaces=fact_namespaces,
                              source_facets=source_facets)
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
    parsed, fact_namespaces = parse_document_set(
        documents, concepts, allow_observed=allow_observed,
        transformation_profile=transformation_profile, target_name=target_name,
        plain_footnotes=True, preserve_text_language=True,
        explanatory_facts=True, preserve_fact_namespaces=True,
    )
    document_set = parsed['document_set']
    if 'fraction_scope' in document_set:
        raise XBRLError('xbrlxe:unsupportedFraction')
    if 'linkbase_references' in document_set:
        raise XBRLError('xbrlxe:unsupportedLinkbaseReference')
    if parsed['unsupported_nodes'] or not parsed['facts']:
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
    source_facets = _source_type_facets(dts, taxonomy_documents)
    proof_hash, dimensional_records = (None, {})
    if dimensional_profile is not None:
        proof_hash, dimensional_records = _dimension_proof(parsed, dts, taxonomy_documents, None, allow_observed)
    else:
        bind_declarations(parsed, dts)
    report, receipt = _report(parsed, dts, ids, dimensional_profile, proof_hash, dimensional_records,
                              xml_language='', fact_namespaces=fact_namespaces, source_facets=source_facets)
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
            has_order = ordered_xml or (fact_targets is not None and row.get('order') is not None)
            order = Decimal(row['order'] if row.get('order') is not None else '1') if has_order else None
            target_groups.setdefault(row['source_fact_id'], []).append((order, target))
        for source_fact_id, targets in target_groups.items():
            if ordered_xml or (fact_targets is not None and any(order is not None for order, _ in targets)):
                # xBRL-XML §3.3 / Inline XBRL 1.1 §13.2 order effective targets by @order, then target ID.
                targets.sort(key=lambda pair: (Decimal('1') if pair[0] is None else pair[0], pair[1]))
            fact = facts[fact_ids[source_fact_id]]
            fact.setdefault('links', {})[alias] = {'_': [target for _, target in targets]}
    if len(canonical(report)) > MAX_OUTPUT:
        raise XBRLError('oim_output_budget')


def _report(parsed, dts, ids, dimensional_profile, proof_hash, dimensional_records, *,
            xml_language=None, fact_namespaces=None, source_facets=None):
    aliases = {CIK_SCHEME: 'cik', X: 'xbrli', ISO: 'iso4217'}
    facts = {}
    lineage = {}
    facets_by_type = source_facets or {}
    ns_by_fact = fact_namespaces or {}
    for fact in parsed['facts']:
        entry = dts['concepts'].get(fact['concept'])
        declared_type = entry['declaration']['type'] if entry is not None else None
        if entry is not None and declared_type is not None:
            _check_fraction_concept(declared_type, dts, entry)
        nonnumeric = _resolve_nonnumeric_type(declared_type, facets_by_type) if entry is not None else None
        text = bool(nonnumeric and nonnumeric['text'])
        if nonnumeric is not None:
            if set(fact['attributes']) - TEXT_FACT_ATTRIBUTES:
                raise XBRLError('oim_text_fact_attributes_outside_profile' if text
                                else 'oim_scalar_fact_attributes_outside_profile')
        elif set(fact['attributes']) - FACT_ATTRIBUTES:
            raise XBRLError('oim_fact_attributes_outside_profile')
        context = parsed['contexts'][fact['context_ref']]
        if dimensional_profile is None and (context['dimensions'] or context['opaque_segment']):
            raise XBRLError('oim_dimension_outside_profile')
        unit = parsed['units'].get(fact['unit_ref'])
        if entry is None or nonnumeric is None and unit is None:
            raise XBRLError('oim_numeric_declaration_required')
        declaration = entry['declaration']
        kind = context['period']['kind']
        period_type = 'duration' if kind == 'forever' else kind
        if (declaration['abstract'] or declaration['substitution_group'] != tag(X, 'item')
                or declaration['period_type'] != period_type or fact['nil'] and not declaration['nillable']):
            kind_label = 'text' if text else 'scalar' if nonnumeric is not None else 'numeric'
            raise XBRLError(f'oim_{kind_label}_declaration_mismatch')
        dims = {'concept': _label(fact['concept'], aliases),
                'entity': 'cik:' + context['identifier_lexical']}
        period = _period(context['period'])
        if period is not None:
            dims['period'] = period
        if nonnumeric is not None:
            lexical = fact['lexical_value']
            family = nonnumeric['family']
            if fact['nil']:
                if lexical:
                    raise XBRLError('oim_nil_text_fact_content' if family == 'string' and not nonnumeric['chain'] and text
                                    else 'oim_nil_scalar_fact_content')
                value = None
            else:
                namespaces = ns_by_fact.get(fact['source_fact_id'], {})
                checked = _apply_nonnumeric_facets(lexical, nonnumeric, namespaces)
                if family == 'qname':
                    value = _serialize_qname(checked, aliases, 'oim_fact_qname_namespace_required')
                elif family == 'sqname':
                    value = _sqname_value(checked, namespaces, aliases, multi=nonnumeric['multi'])
                else:
                    value = checked
            # xBRL-XML §3.2 uses the in-scope XML declaration. Supported
            # plain instance facts are direct children of the root, and Inline
            # virtual facts retain their original in-scope language.
            language = fact['attributes'].get(XML_LANG, xml_language)
            if text and language:
                if not LANGUAGE.fullmatch(language):
                    raise XBRLError('oim_text_language_outside_profile')
                dims['language'] = language.lower()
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

