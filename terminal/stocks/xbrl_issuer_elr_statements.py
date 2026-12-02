"""All-ELR issuer presentation statement reconstruction from DTS-bound originals.

Reconstructs every usable issuer presentation Extended Link Role (ELR) from
supplied DTS-bound schema roleTypes, effective presentation arcs, original
label linkbases, and reported source facts. Preserves exact parent-child tree
order, depth, and XBRL 2.1 / LRR `preferredLabel` semantics (periodStart,
periodEnd, total, negated display roles) without inferring GAAP mappings,
filling missing values, or promoting conflicting facts.
"""
import copy
from decimal import Decimal, InvalidOperation
from fractions import Fraction
import re
from .xbrl_instance import X, L, tag, parse_xml, canonical, digest, XBRLError
from .xbrl_dts import _supplied_documents
from .xbrl_labels import LANGUAGE, original_labels
from .xbrl_types import XS, BOUNDS_PROFILE, _resolve, _value_check

SCHEMA = 'gig.sec.xbrl.issuer_elr_statements.v1'
MAX_ELRS = 128
MAX_ROWS_PER_ELR = 512
MAX_PERIODS_PER_ELR = 16
MAX_OUTPUT = 4 * 1024 * 1024
MAX_MAGNITUDE = 10**30

STANDARD_LABEL_ROLE = 'http://www.xbrl.org/2003/role/label'
PERIOD_START_ROLES = frozenset((
    'http://www.xbrl.org/2003/role/periodStartLabel',
    'http://www.xbrl.org/2009/role/negatedPeriodStartLabel',
))
PERIOD_END_ROLES = frozenset((
    'http://www.xbrl.org/2003/role/periodEndLabel',
    'http://www.xbrl.org/2009/role/negatedPeriodEndLabel',
))
TOTAL_ROLES = frozenset((
    'http://www.xbrl.org/2003/role/totalLabel',
    'http://www.xbrl.org/2009/role/negatedTotalLabel',
))
NEGATED_ROLES = frozenset((
    'http://www.xbrl.org/2009/role/negatedLabel',
    'http://www.xbrl.org/2009/role/negatedTerseLabel',
    'http://www.xbrl.org/2009/role/negatedTotalLabel',
    'http://www.xbrl.org/2009/role/negatedPeriodStartLabel',
    'http://www.xbrl.org/2009/role/negatedPeriodEndLabel',
    'http://www.xbrl.org/2009/role/negatedNetLabel',
))


def extract_issuer_role_types(dts, documents):
    """Extract declared <link:roleType> metadata from DTS-bound schema bytes."""
    supplied = _supplied_documents(documents)
    loaded = {row['uri']: row for row in dts['documents']}
    if any(key not in loaded or doc['sha256'] != loaded[key]['sha256'] for key, doc in supplied.items()):
        raise XBRLError('elr_source_not_bound_to_dts')
    if any(row['kind'] == 'schema' and key not in supplied for key, row in loaded.items()):
        raise XBRLError('elr_original_schema_required')
    role_types = {}
    for key in sorted(supplied):
        if loaded[key]['kind'] != 'schema':
            continue
        root = parse_xml(supplied[key]['raw'])
        if root.name != tag(XS, 'schema'):
            continue
        for node in root.children:
            if node.name != tag(XS, 'annotation'):
                continue
            for app in node.children:
                if app.name != tag(XS, 'appinfo'):
                    continue
                for child in app.children:
                    if child.name != tag(L, 'roleType'):
                        continue
                    role_uri = child.attrs.get('roleURI')
                    if not isinstance(role_uri, str) or not role_uri:
                        continue
                    definition = None
                    used_on = []
                    for sub in child.children:
                        if sub.name == tag(L, 'definition'):
                            definition = sub.text().strip()
                        elif sub.name == tag(L, 'usedOn'):
                            text = sub.text().strip()
                            if text:
                                used_on.append(text)
                    role_types[role_uri] = {
                        'role_uri': role_uri,
                        'id': child.attrs.get('id'),
                        'definition': definition,
                        'used_on': sorted(set(used_on)),
                        'source_uri': key,
                        'source_sha256': supplied[key]['sha256'],
                    }
    return role_types


def _order_key(arc):
    raw = arc.get('order')
    if isinstance(raw, dict) and 'numerator' in raw and 'denominator' in raw:
        return Fraction(int(raw['numerator']), int(raw['denominator']))
    if isinstance(raw, (int, float, str)):
        try:
            return Fraction(str(raw))
        except (ValueError, ZeroDivisionError):
            pass
    return Fraction(1)


def _resolve_label(concept, preferred_role, language, label_index):
    if label_index is None:
        return {'text': None, 'role': preferred_role, 'status': 'LABEL_INDEX_NOT_AVAILABLE'}
    labels, unsupported = label_index
    role = preferred_role or STANDARD_LABEL_ROLE
    if concept in unsupported:
        return {'text': None, 'role': role, 'status': 'UNSUPPORTED_LABEL_RELATIONSHIP'}
    lang = language.lower()
    candidates = labels.get((concept, role, lang)) or labels.get((concept, STANDARD_LABEL_ROLE, lang)) or []
    if not candidates:
        return {'text': None, 'role': role, 'status': 'LABEL_NOT_REPORTED'}
    texts = sorted({c['text'] for c in candidates})
    if len(texts) > 1:
        return {'text': None, 'role': role, 'status': 'CONFLICTING_LABELS'}
    return {'text': texts[0], 'role': role, 'status': 'AVAILABLE'}


def _parse_numeric_value(fact, parsed, dts):
    decl = dts['concepts'].get(fact['concept'], {}).get('declaration')
    if decl is None:
        raise XBRLError('elr_missing_concept_declaration')
    ctx = parsed['contexts'][fact['context_ref']]
    if (decl['abstract'] or decl['substitution_group'] != tag(X, 'item')
            or decl['period_type'] != ctx['period']['kind']
            or ctx['dimensions'] or ctx['opaque_segment']
            or ctx['period']['end'] is None or fact['unit_ref'] is None):
        raise XBRLError('elr_fact_outside_scalar_scope')
    if fact['nil']:
        if not decl['nillable']:
            raise XBRLError('elr_nil_not_nillable')
        return None
    if decl['type'] is None:
        raise XBRLError('elr_missing_declared_type')
    base, path = _resolve(decl['type'], dts.get('type_declarations', {}), BOUNDS_PROFILE)
    lexical = fact['lexical_value'].strip(' \t\r\n')
    if len(lexical) > 64 or not re.fullmatch(r'[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)', lexical):
        raise XBRLError('elr_numeric_lexical')
    amount = Decimal(lexical)
    if amount.copy_abs() > MAX_MAGNITUDE:
        raise XBRLError('elr_numeric_budget')
    value = format(amount, 'f')
    _value_check({**fact, 'value': value}, base, path, parsed['units'])
    return value


def reconstruct_issuer_elr_statements(parsed, dts, documents, *, label_language='en-US'):
    """Reconstruct all usable issuer presentation ELRs with exact tree order and preferredLabel roles."""
    if not isinstance(label_language, str) or not LANGUAGE.fullmatch(label_language):
        raise XBRLError('elr_label_language_invalid')
    if parsed.get('dts_corroboration', {}).get('dts_sha256') != dts.get('canonical_sha256'):
        raise XBRLError('elr_dts_binding_required')
    role_types = extract_issuer_role_types(dts, documents)
    try:
        label_index = original_labels(dts, documents)
    except XBRLError:
        label_index = None
    issuer_cik = parsed['source']['issuer_cik']
    pres_networks = [
        n for n in dts.get('effective_relationships', {}).get('networks', [])
        if n.get('kind') == 'presentation'
    ]
    if len(pres_networks) > MAX_ELRS:
        raise XBRLError('elr_network_budget')
    elr_views = []
    for net in sorted(pres_networks, key=lambda n: n['role']):
        role_uri = net['role']
        rt = role_types.get(role_uri)
        if not net.get('usable'):
            elr_views.append({
                'role_uri': role_uri,
                'role_type': copy.deepcopy(rt),
                'status': 'UNAVAILABLE',
                'reason': 'PRESENTATION_NETWORK_UNSUPPORTED',
                'issues': copy.deepcopy(net.get('issues', [])),
                'hierarchy': [],
                'periods': [],
            })
            continue
        children_by_parent = {}
        concepts = set()
        for arc in net['arcs']:
            children_by_parent.setdefault(arc['from'], []).append(arc)
            concepts.update((arc['from'], arc['to']))
        for parent in children_by_parent:
            children_by_parent[parent].sort(key=lambda a: (_order_key(a), a['to']))
        # DFS preorder preserving exact presentation order, depth, and preferredLabel.
        hierarchy = []
        visited_edges = set()
        stack = [(root_c, None, 0, None, None) for root_c in reversed(net['roots'])]
        while stack:
            concept, parent, depth, order_val, pref_role = stack.pop()
            edge_key = (parent, concept, pref_role)
            if edge_key in visited_edges:
                continue
            visited_edges.add(edge_key)
            decl = dts['concepts'].get(concept, {}).get('declaration', {})
            label_info = _resolve_label(concept, pref_role, label_language, label_index)
            hierarchy.append({
                'concept': concept,
                'parent': parent,
                'depth': depth,
                'order': order_val,
                'abstract': bool(decl.get('abstract')),
                'period_type': decl.get('period_type'),
                'balance': decl.get('balance'),
                'preferred_label_role': pref_role,
                'is_period_start': pref_role in PERIOD_START_ROLES,
                'is_period_end': pref_role in PERIOD_END_ROLES,
                'is_total': pref_role in TOTAL_ROLES,
                'is_negated_display': pref_role in NEGATED_ROLES,
                'label': label_info,
            })
            if len(hierarchy) > MAX_ROWS_PER_ELR:
                raise XBRLError('elr_row_budget')
            for child_arc in reversed(children_by_parent.get(concept, [])):
                ord_str = str(_order_key(child_arc))
                stack.append((
                    child_arc['to'],
                    concept,
                    depth + 1,
                    ord_str,
                    child_arc.get('preferred_label'),
                ))
        # Group undimensioned entity facts by exact period.
        facts_by_period = {}
        for fact in parsed['facts']:
            if fact['concept'] not in concepts:
                continue
            ctx = parsed['contexts'][fact['context_ref']]
            if ctx['issuer_cik'] != issuer_cik or ctx['dimensions'] or ctx['opaque_segment']:
                continue
            end = ctx['period']['end']
            if end is None:
                continue
            pkey = (ctx['period']['start'], end)
            if pkey not in facts_by_period:
                if len(facts_by_period) >= MAX_PERIODS_PER_ELR:
                    raise XBRLError('elr_period_budget')
                facts_by_period[pkey] = {}
            facts_by_period[pkey].setdefault(fact['concept'], []).append(fact)
        periods_out = []
        for pkey in sorted(facts_by_period, key=lambda p: (p[1], p[0] or ''), reverse=True):
            pfacts = facts_by_period[pkey]
            rows = []
            for item in hierarchy:
                c = item['concept']
                if item['abstract']:
                    rows.append({'concept': c, 'depth': item['depth'], 'status': 'ABSTRACT_HEADER', 'value': None, 'unit': None})
                    continue
                flist = pfacts.get(c, [])
                if not flist:
                    rows.append({'concept': c, 'depth': item['depth'], 'status': 'MISSING', 'value': None, 'unit': None})
                    continue
                parsed_vals = []
                unsupported = False
                for f in flist:
                    try:
                        parsed_vals.append((_parse_numeric_value(f, parsed, dts), f))
                    except (XBRLError, ValueError, InvalidOperation):
                        unsupported = True
                nums = {Fraction(v) for v, _ in parsed_vals if v is not None}
                units = {f['unit_sha256'] for _, f in parsed_vals}
                has_nil = any(v is None for v, _ in parsed_vals)
                if unsupported:
                    rows.append({'concept': c, 'depth': item['depth'], 'status': 'UNSUPPORTED', 'value': None, 'unit': None})
                elif len(nums) > 1 or len(units) > 1 or (nums and has_nil):
                    rows.append({'concept': c, 'depth': item['depth'], 'status': 'CONFLICTING', 'value': None, 'unit': None})
                elif nums:
                    first_val, first_fact = next((v, f) for v, f in parsed_vals if v is not None)
                    rows.append({
                        'concept': c,
                        'depth': item['depth'],
                        'status': 'SUPPORTED',
                        'value': first_val,
                        'unit': copy.deepcopy(parsed['units'][first_fact['unit_ref']]),
                        'source_fact_ids': [f['source_fact_id'] for _, f in parsed_vals],
                        'is_negated_display': item['is_negated_display'],
                        'is_period_start': item['is_period_start'],
                        'is_period_end': item['is_period_end'],
                        'is_total': item['is_total'],
                    })
                else:
                    rows.append({'concept': c, 'depth': item['depth'], 'status': 'NIL_REPORTED', 'value': None, 'unit': None})
            periods_out.append({'start': pkey[0], 'end': pkey[1], 'rows': rows})
        elr_views.append({
            'role_uri': role_uri,
            'role_type': copy.deepcopy(rt),
            'status': 'AVAILABLE' if periods_out else 'NO_SOURCE_PERIODS',
            'reason': None if periods_out else 'NO_UNDIMENSIONED_FACTS_IN_ELR',
            'hierarchy': hierarchy,
            'periods': periods_out,
        })
    result = {
        'schema': SCHEMA,
        'issuer_cik': issuer_cik,
        'accession': parsed['source']['accession'],
        'original_parsed_sha256': parsed['canonical_sha256'],
        'dts_sha256': dts['canonical_sha256'],
        'label_language': label_language,
        'elr_count': len(elr_views),
        'elrs': elr_views,
        'gaap_aliases_inferred': False,
        'values_filled': False,
        'policy': (
            'All-ELR issuer presentation reconstruction from DTS-bound originals; '
            'exact roleType definitions, presentation order and preferredLabel semantics only'
        ),
    }
    if len(canonical(result)) > MAX_OUTPUT:
        raise XBRLError('elr_output_budget')
    result['sha256'] = digest(result)
    return result
