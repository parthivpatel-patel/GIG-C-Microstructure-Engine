"""Complex typed-domain sequence validation and XDT 1.0 s-equal2 typed equality.

Opt-in profile `TYPED_DOMAIN_COMPLEX_V5` extends `TYPED_DOMAIN_SCALAR_V4` with:
- Bounded XML Schema `xs:complexType` / `xs:sequence` typed-domain members whose
  child elements use supported V4 scalar types (`minOccurs`, bounded `maxOccurs`,
  `nillable`, `elementFormDefault` qualified/unqualified).
- XBRL Dimensions 1.0 §2.2.2 `s-equal2` value-space canonical keys and pairwise
  context equivalence for both scalar and complex typed dimensions.

Unsupported XSD constructs (`xs:choice`, `xs:all`, `xs:any`, `xs:group`,
`xs:attribute`, `mixed="true"`, unbounded `maxOccurs`, nested complex children)
fail closed without rewriting original contexts or facts.
"""
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
import re
from urllib.parse import urljoin, urldefrag
from .xbrl_instance import X, I, tag, qname, parse_xml, canonical, digest, XBRLError, MAX_CONTEXTS, MAX_FACTS
from .xbrl_dts import _supplied_documents, uri
from .xbrl_types import XS, QN
from .xbrl_typed_dimensions import (
    D, TEMPORAL_PROFILE, MAX_RECORDS, MAX_OUTPUT, MAX_TEXT,
    TEMPORAL_TYPES, BINARY_TYPES, STRING_TYPES, ANY_URI_TYPE, DATE_UNION_TYPE,
    _identity, _sources, _domain, _scalar, _qname_value, _any_uri_value,
)

COMPLEX_TYPED_PROFILE = 'TYPED_DOMAIN_COMPLEX_V5'
MAX_SEQUENCE_CHILDREN = 16
MAX_OCCURS_BOUND = 16
_NONNEG_INT = re.compile(r'0|[1-9][0-9]{0,2}')


def _parse_occurs(value, default=1):
    if value is None:
        return default
    if not isinstance(value, str) or not _NONNEG_INT.fullmatch(value):
        return None
    n = int(value)
    return n if 0 <= n <= MAX_OCCURS_BOUND else None


def _extract_sequence_model(complex_node, target_namespace, element_form_default, schema_uri):
    """Extract a bounded xs:sequence of simple-typed local xs:element children."""
    if set(complex_node.attrs) - {'name', 'id', 'mixed'}:
        return None
    if complex_node.attrs.get('mixed', 'false') not in ('false', '0'):
        return None
    if complex_node.text().strip():
        return None
    body = [c for c in complex_node.children if c.name != tag(XS, 'annotation')]
    if len(body) != 1 or body[0].name != tag(XS, 'sequence'):
        return None
    seq = body[0]
    if set(seq.attrs) - {'id', 'minOccurs', 'maxOccurs'} or seq.text().strip():
        return None
    if seq.attrs.get('minOccurs', '1') != '1' or seq.attrs.get('maxOccurs', '1') != '1':
        return None
    children = []
    for child in seq.children:
        if child.name == tag(XS, 'annotation'):
            continue
        if child.name != tag(XS, 'element'):
            return None
        if set(child.attrs) - {'name', 'type', 'minOccurs', 'maxOccurs', 'nillable', 'form', 'id'}:
            return None
        if child.text().strip() or any(c.name != tag(XS, 'annotation') for c in child.children):
            return None
        local_name = child.attrs.get('name')
        type_attr = child.attrs.get('type')
        if not isinstance(local_name, str) or not local_name or not isinstance(type_attr, str):
            return None
        min_occ = _parse_occurs(child.attrs.get('minOccurs'), 1)
        max_occ = _parse_occurs(child.attrs.get('maxOccurs'), 1)
        if min_occ is None or max_occ is None or min_occ > max_occ:
            return None
        nillable = child.attrs.get('nillable', 'false')
        if nillable not in ('true', 'false', '1', '0'):
            return None
        form = child.attrs.get('form', element_form_default)
        if form not in ('qualified', 'unqualified'):
            return None
        expanded_name = tag(target_namespace, local_name) if form == 'qualified' else local_name
        children.append({
            'name': expanded_name,
            'type': qname(type_attr, child),
            'min_occurs': min_occ,
            'max_occurs': max_occ,
            'nillable': nillable in ('true', '1'),
        })
        if len(children) > MAX_SEQUENCE_CHILDREN:
            raise XBRLError('typed_complex_sequence_budget')
    if not children:
        return None
    return {'kind': 'sequence', 'schema_uri': schema_uri, 'children': children}


def extract_complex_domain_models(dts, documents):
    """Extract complex typed-domain sequence models from DTS-bound schema bytes.

    Returns (named_models, anonymous_models_by_ref) where:
    - named_models maps expanded complexType QName -> sequence model dict
    - anonymous_models_by_ref maps `schema_uri#id` -> (domain_dict, sequence_model)
    """
    supplied = _supplied_documents(documents)
    loaded = {row['uri']: row for row in dts['documents']}
    if any(key not in loaded or doc['sha256'] != loaded[key]['sha256'] for key, doc in supplied.items()):
        raise XBRLError('typed_source_not_bound_to_dts')
    if any(row['kind'] == 'schema' and key not in supplied for key, row in loaded.items()):
        raise XBRLError('typed_original_schema_required')
    named_models = {}
    anon_models = {}
    for key in sorted(supplied):
        if loaded[key]['kind'] != 'schema':
            continue
        root = parse_xml(supplied[key]['raw'])
        namespace = root.attrs.get('targetNamespace')
        if root.name != tag(XS, 'schema') or not isinstance(namespace, str):
            raise XBRLError('typed_schema_root')
        efd = root.attrs.get('elementFormDefault', 'unqualified')
        for node in root.children:
            if node.name == tag(XS, 'complexType') and isinstance(node.attrs.get('name'), str):
                expanded = tag(namespace, node.attrs['name'])
                model = _extract_sequence_model(node, namespace, efd, key)
                if model is not None:
                    named_models[expanded] = model
            elif node.name == tag(XS, 'element') and isinstance(node.attrs.get('id'), str) and 'type' not in node.attrs:
                if set(node.attrs) - {'id', 'name', 'abstract', 'nillable'}:
                    continue
                body = [c for c in node.children if c.name != tag(XS, 'annotation')]
                if len(body) == 1 and body[0].name == tag(XS, 'complexType') and 'name' not in body[0].attrs:
                    model = _extract_sequence_model(body[0], namespace, efd, key)
                    if model is not None:
                        concept = tag(namespace, node.attrs['name'])
                        ref = key + '#' + node.attrs['id']
                        domain = {
                            'concept': concept,
                            'type': None,
                            'schema_uri': key,
                            'schema_id': node.attrs['id'],
                            'typed_domain_ref': ref,
                        }
                        anon_models[ref] = (domain, model)
    return named_models, anon_models


def _normalize_datetime_s_equal2(lexical):
    """Normalize xs:dateTime for XSD 1.0 / XDT s-equal2 value equality."""
    m = re.fullmatch(
        r'([0-9]{4})-([0-9]{2})-([0-9]{2})T([0-9]{2}):([0-9]{2}):([0-9]{2})(?:\.([0-9]+))?(Z|[+-][0-9]{2}:[0-9]{2})?',
        lexical,
    )
    if not m:
        return {'tz': False, 'lexical': lexical}
    y, mo, d, h, mi, s = (int(m.group(i)) for i in range(1, 7))
    frac = (m.group(7) or '').rstrip('0')
    tz_str = m.group(8)
    extra_day = 0
    if h == 24:
        h = 0
        extra_day = 1
    dt = datetime(y, mo, d, h, mi, s) + timedelta(days=extra_day)
    if tz_str is None:
        return {'tz': False, 'iso': dt.isoformat() + ('.' + frac if frac else '')}
    if tz_str == 'Z':
        offset = timedelta(0)
    else:
        sign = 1 if tz_str[0] == '+' else -1
        offset = timedelta(hours=int(tz_str[1:3]), minutes=int(tz_str[4:6])) * sign
    utc = dt.replace(tzinfo=timezone(offset)).astimezone(timezone.utc)
    return {'tz': True, 'utc': utc.strftime('%Y-%m-%dT%H:%M:%S') + ('.' + frac if frac else '') + 'Z'}


def _normalize_decimal_s_equal2(lexical):
    try:
        val = Decimal(lexical)
    except InvalidOperation:
        return lexical
    if val == 0:
        return '0'
    normalized = format(val.normalize(), 'f')
    if '.' in normalized:
        normalized = normalized.rstrip('0').rstrip('.')
    return normalized


def _scalar_s_equal2_value(member, validation):
    """Compute canonical XDT 1.0 s-equal2 value-space representation for a validated scalar."""
    val_kind = validation.get('validation')
    resolved = validation.get('resolved_type')
    if val_kind == 'DECLARED_NIL_TYPED_SCALAR':
        return {'element': member['name'], 'nil': True}
    text = member['text']
    lexical = text.strip(' \t\r\n')
    if val_kind == 'BOOLEAN_LEXICAL_VALIDATED':
        value = 'true' if lexical in ('true', '1') else 'false'
    elif val_kind == 'NUMERIC_SCALAR_VALIDATED':
        if resolved in (tag(XS, 'float'), tag(XS, 'double')):
            if lexical in ('NaN', 'INF', '-INF'):
                value = lexical
            else:
                fval = float(lexical)
                value = '0.0' if fval == 0.0 else repr(fval)
        else:
            value = _normalize_decimal_s_equal2(lexical)
    elif val_kind == 'QNAME_LEXICAL_VALIDATED':
        value = validation['expanded_value']
    elif val_kind == 'BINARY_LEXICAL_VALIDATED':
        value = {'bytes': validation['decoded_bytes'], 'sha256': validation['decoded_sha256']}
    elif val_kind == 'ANY_URI_LEXICAL_VALIDATED':
        value = validation['normalized_value']
    elif val_kind == 'XML_WHITESPACE_NORMALIZED':
        value = validation['normalized_value']
    elif val_kind == 'STRING_LEXICAL_RETAINED':
        value = text
    elif val_kind == 'TEMPORAL_LEXICAL_VALIDATED':
        if resolved == tag(XS, 'dateTime') or (resolved == DATE_UNION_TYPE and 'T' in lexical):
            value = _normalize_datetime_s_equal2(lexical)
        else:
            value = lexical
    else:
        value = lexical
    return {'element': member['name'], 'nil': False, 'type': resolved, 'value': value}


def typed_member_s_equal2_key(member, validation):
    """Return canonical XDT 1.0 s-equal2 key for either a scalar or complex validated member."""
    if validation.get('validation') == 'DECLARED_NIL_TYPED_COMPLEX':
        return {'element': member['name'], 'nil': True}
    if validation.get('validation') == 'COMPLEX_SEQUENCE_VALIDATED':
        return {
            'element': member['name'],
            'nil': False,
            'children': [
                _scalar_s_equal2_value(child_node, child_val['scalar_validation'])
                for child_node, child_val in zip(member['children'], validation['children'])
            ],
        }
    return _scalar_s_equal2_value(member, validation)


def typed_members_s_equal2(key_a, key_b):
    """XDT 1.0 §2.2.2 s-equal2 predicate on canonical typed-member keys."""
    return canonical(key_a) == canonical(key_b)


def validate_complex_typed_member(member, domain, model, dts, types):
    """Validate a complex typed-domain member tree against a bounded xs:sequence model."""
    if (not isinstance(member, dict)
            or set(member) - {'name', 'attributes', 'namespaces', 'text', 'children', 'content_order'}
            or not {'name', 'attributes', 'namespaces', 'text', 'children'} <= set(member)):
        raise XBRLError('typed_member_tree_contract')
    if member['name'] != domain['concept']:
        raise XBRLError('typed_domain_element_mismatch')
    nil_attr = tag(I, 'nil')
    attrs = member['attributes']
    if attrs and set(attrs) != {nil_attr}:
        return 'TYPED_DOMAIN_ATTRIBUTES_OR_NIL_UNSUPPORTED', None
    nil_lex = attrs.get(nil_attr, 'false')
    if nil_lex not in ('true', 'false', '1', '0'):
        raise XBRLError('typed_domain_nil_lexical')
    if nil_lex in ('true', '1'):
        if member['text'] or member['children'] or dts['concepts'][domain['concept']]['declaration']['nillable'] is not True:
            raise XBRLError('typed_domain_nil_not_allowed')
        validation = {'validation': 'DECLARED_NIL_TYPED_COMPLEX', 'declared_type': domain['type']}
        validation['s_equal2_sha256'] = digest(typed_member_s_equal2_key(member, validation))
        return None, validation
    if member['text'].strip(' \t\r\n'):
        raise XBRLError('typed_complex_mixed_content')
    if not isinstance(member['children'], list) or len(member['children']) > MAX_SEQUENCE_CHILDREN * MAX_OCCURS_BOUND:
        raise XBRLError('typed_complex_child_budget')
    # Match children against xs:sequence particles in order.
    idx = 0
    children = member['children']
    validated_children = []
    for particle in model['children']:
        matched = 0
        while idx < len(children) and children[idx].get('name') == particle['name'] and matched < particle['max_occurs']:
            child_node = children[idx]
            child_domain = {
                'concept': particle['name'],
                'type': particle['type'],
                'schema_uri': model['schema_uri'],
                'schema_id': domain['schema_id'],
                'typed_domain_ref': domain['typed_domain_ref'],
            }
            # Temporarily provide particle nillable declaration for child scalar validation.
            child_dts = {
                'concepts': {
                    **dts['concepts'],
                    particle['name']: {'declaration': {'nillable': particle['nillable']}},
                },
                'type_declarations': dts.get('type_declarations', {}),
            }
            reason, scalar_val = _scalar(child_node, child_domain, child_dts, types, profile=TEMPORAL_PROFILE)
            if reason is not None:
                return f'TYPED_COMPLEX_CHILD_{reason}', None
            child_s_key = _scalar_s_equal2_value(child_node, scalar_val)
            validated_children.append({
                'name': particle['name'],
                'scalar_validation': scalar_val,
                's_equal2_sha256': digest(child_s_key),
            })
            idx += 1
            matched += 1
        if matched < particle['min_occurs']:
            raise XBRLError('typed_complex_sequence_min_occurs')
    if idx != len(children):
        raise XBRLError('typed_complex_sequence_unexpected_child')
    validation = {
        'validation': 'COMPLEX_SEQUENCE_VALIDATED',
        'declared_type': domain['type'],
        'children': validated_children,
    }
    validation['s_equal2_sha256'] = digest(typed_member_s_equal2_key(member, validation))
    return None, validation


def check_typed_contexts_complex(parsed, dts, documents, *, allow_observed=False):
    """Validate scalar (V4) and complex sequence (V5) typed members and compute s-equal2 equivalences."""
    if not _identity(parsed) or not _identity(dts):
        raise XBRLError('typed_input_identity')
    origin = parsed.get('origin')
    if (type(allow_observed) is not bool
            or origin not in ('HISTORICAL_SYNTHETIC', 'OBSERVED_OFFICIAL_RESPONSE')
            or dts.get('origin') != origin
            or type(parsed.get('source')) is not dict
            or parsed['source'].get('origin') != origin):
        raise XBRLError('typed_origin_scope')
    if origin == 'OBSERVED_OFFICIAL_RESPONSE' and not allow_observed:
        raise XBRLError('typed_observed_processing_not_approved')
    if parsed.get('dts_corroboration', {}).get('dts_sha256') != dts['canonical_sha256']:
        raise XBRLError('typed_dts_binding_required')
    if dts.get('structural_closure') is not True:
        raise XBRLError('typed_dts_closure_required')
    if parsed.get('schema') not in ('gig.sec.xbrl.instance.v1', 'gig.sec.xbrl.inline_set.v1'):
        raise XBRLError('typed_input_schema_unsupported')
    contexts = parsed.get('contexts')
    facts = parsed.get('facts')
    if type(contexts) is not dict or len(contexts) > MAX_CONTEXTS or type(facts) is not list or len(facts) > MAX_FACTS:
        raise XBRLError('typed_input_counts')
    elements, types, sources = _sources(dts, documents)
    named_models, anon_models = extract_complex_domain_models(dts, documents)
    schema_uris = {row['uri'] for row in sources}
    used = {key: [] for key in contexts}
    for fact in facts:
        if type(fact) is not dict or fact.get('context_ref') not in contexts or type(fact.get('source_fact_id')) is not str:
            raise XBRLError('typed_fact_context_binding')
        used[fact['context_ref']].append(fact['source_fact_id'])
    output = []
    count = unsupported = 0
    size = 0
    context_s_keys = {}
    for context_id, context in sorted(contexts.items()):
        if type(context) is not dict or type(context.get('dimensions')) is not list or len(context['dimensions']) > 32:
            raise XBRLError('typed_context_contract')
        semantic = {key: context[key] for key in ('issuer_cik', 'period', 'dimensions', 'opaque_segment')}
        if context.get('semantic_sha256') != digest(semantic):
            raise XBRLError('typed_context_identity')
        members = []
        dim_keys = []
        all_valid = True
        for dimension in context['dimensions']:
            if type(dimension) is not dict or type(dimension.get('dimension')) is not str:
                raise XBRLError('typed_dimension_contract')
            if dimension.get('kind') == 'explicit':
                dim_keys.append(('explicit', dimension['context_element'], dimension['dimension'], dimension['member']))
                continue
            if dimension.get('kind') != 'typed':
                continue
            count += 1
            if count > MAX_RECORDS:
                raise XBRLError('typed_record_budget')
            axis = dimension['dimension']
            domain, reason = _domain(axis, dts, elements, schema_uris)
            ref = dts['concepts'].get(axis, {}).get('declaration', {}).get('typed_domain_ref')
            record = {
                'dimension': axis,
                'context_element': dimension['context_element'],
                'member_tree_sha256': digest(dimension['member']),
            }
            validation = None
            complex_model = None
            if domain is None and reason == 'TYPED_DOMAIN_DECLARATION_STRUCTURE_UNSUPPORTED' and ref in anon_models:
                domain, complex_model = anon_models[ref]
                reason = None
            elif domain is not None and domain['type'] in named_models:
                complex_model = named_models[domain['type']]
            if domain is not None:
                record['domain'] = domain
                if complex_model is not None:
                    reason, validation = validate_complex_typed_member(
                        dimension['member'], domain, complex_model, dts, types
                    )
                    if reason is None:
                        record['complex_validation'] = validation
                        record['s_equal2_sha256'] = validation['s_equal2_sha256']
                        record['status'] = 'VALIDATED_SUPPORTED_TYPED_COMPLEX'
                        dim_keys.append(('typed', dimension['context_element'], axis, validation['s_equal2_sha256']))
                else:
                    reason, validation = _scalar(dimension['member'], domain, dts, types, profile=TEMPORAL_PROFILE)
                    if reason is None:
                        s_key = typed_member_s_equal2_key(dimension['member'], validation)
                        s_hash = digest(s_key)
                        record['scalar_validation'] = validation
                        record['s_equal2_sha256'] = s_hash
                        record['status'] = 'VALIDATED_SUPPORTED_TYPED_SCALAR'
                        dim_keys.append(('typed', dimension['context_element'], axis, s_hash))
            if reason is not None:
                record['status'] = 'UNSUPPORTED'
                record['reason'] = reason
                unsupported += 1
                all_valid = False
            members.append(record)
            size += len(canonical(record))
            if size > MAX_OUTPUT:
                raise XBRLError('typed_output_budget')
        if members:
            output.append({
                'context_id': context_id,
                'context_semantic_sha256': context['semantic_sha256'],
                'source_fact_ids': list(used[context_id]),
                'typed_members': members,
            })
            if all_valid:
                ctx_sig = digest({
                    'issuer_cik': context['issuer_cik'],
                    'period': context['period'],
                    'dimensions': sorted(dim_keys),
                })
                context_s_keys.setdefault(ctx_sig, []).append(context_id)
    equivalences = [
        {'s_equal2_context_sha256': sig, 'context_ids': cids}
        for sig, cids in sorted(context_s_keys.items())
        if len(cids) > 1
    ]
    result = {
        'schema': 'gig.sec.xbrl.typed_context_diagnostics.v5',
        'profile': COMPLEX_TYPED_PROFILE,
        'parsed_sha256': parsed['canonical_sha256'],
        'dts_sha256': dts['canonical_sha256'],
        'source_schemas': sources,
        'contexts': output,
        'typed_member_count': count,
        'unsupported_member_count': unsupported,
        'typed_context_equivalences': equivalences,
        'status': (
            'UNSUPPORTED_TYPED_DOMAIN_SEMANTICS' if unsupported
            else 'VALIDATED_SUPPORTED_TYPED_MEMBERS' if count
            else 'NO_TYPED_MEMBERS'
        ),
        'complete_drs_validation': False,
        'financial_admission_changed': False,
        'provider_requested': False,
        'scope': (
            'Supplied original schema scalar (V4) and bounded xs:sequence complex (V5) '
            'typed-domain validation with XDT 1.0 s-equal2 value equality; '
            'no context rewriting or financial promotion'
        ),
    }
    if len(canonical(result)) > MAX_OUTPUT:
        raise XBRLError('typed_output_budget')
    result['sha256'] = digest(result)
    return result
