"""Issuer-corpus completeness report against supplied SEC submissions metadata receipts.

Evaluates whether a local `FilingCollection` contains every in-range filing
(base forms and amendments) listed in a caller-supplied SEC submissions metadata
receipt. Never invents missing filings, never requests external network data,
and explicitly scopes completeness to the supplied submissions metadata receipt.
"""
import re
from . import sec
from .xbrl_instance import canonical, digest, XBRLError
from .xbrl_statement_set import ACCESSION

SCHEMA = 'gig.sec.xbrl.corpus_completeness.v1'
MAX_METADATA_RECORDS = 4096
MAX_OUTPUT = 2 * 1024 * 1024
_CIK_RE = re.compile(r'[0-9]{10}')
_FORM_FAMILIES = {
    '10-K': frozenset(('10-K', '10-K/A')),
    '10-Q': frozenset(('10-Q', '10-Q/A')),
    '10-K_AND_10-Q': frozenset(('10-K', '10-K/A', '10-Q', '10-Q/A')),
}


def evaluate_corpus_completeness(
    collection,
    submissions_metadata,
    *,
    form_family='10-K_AND_10-Q',
    start_date=None,
    end_date=None,
):
    """Evaluate local FilingCollection completeness against a supplied submissions metadata receipt.

    `submissions_metadata` must be a dict with:
      - `cik`: 10-digit CIK string matching `collection.cik`
      - `receipt_sha256`: 64-char hex sha256 of the supplied metadata receipt
      - `filings`: list of dicts each with `accession`, `form`, `filed` (YYYY-MM-DD),
        and optional `accepted_at`, `report_date`, `amends_accession`, `is_inline_xbrl`.
    """
    if form_family not in _FORM_FAMILIES:
        raise XBRLError('corpus_completeness_form_family_unsupported')
    allowed_forms = _FORM_FAMILIES[form_family]
    if start_date is not None:
        sec.date(start_date)
    if end_date is not None:
        sec.date(end_date)
    if start_date is not None and end_date is not None and start_date > end_date:
        raise XBRLError('corpus_completeness_date_range_invalid')
    if not isinstance(submissions_metadata, dict):
        raise XBRLError('corpus_completeness_metadata_contract')
    cik = submissions_metadata.get('cik')
    receipt_sha = submissions_metadata.get('receipt_sha256')
    filings = submissions_metadata.get('filings')
    if (not isinstance(cik, str) or not _CIK_RE.fullmatch(cik) or cik != collection.cik
            or not isinstance(receipt_sha, str) or not re.fullmatch(r'[0-9a-f]{64}', receipt_sha)
            or not isinstance(filings, list) or len(filings) > MAX_METADATA_RECORDS):
        raise XBRLError('corpus_completeness_metadata_contract')

    ingested = collection._filings
    seen_accessions = set()
    rows = []
    present_accessions = []
    missing_accessions = []
    ambiguous_accessions = []
    amended_by = {}

    for raw in filings:
        if not isinstance(raw, dict):
            raise XBRLError('corpus_completeness_record_contract')
        acc = raw.get('accession')
        form = raw.get('form')
        filed = raw.get('filed')
        if (not isinstance(acc, str) or not ACCESSION.fullmatch(acc)
                or not isinstance(form, str) or not form
                or not isinstance(filed, str)):
            raise XBRLError('corpus_completeness_record_contract')
        try:
            sec.date(filed)
        except ValueError:
            raise XBRLError('corpus_completeness_record_contract') from None
        if form not in allowed_forms:
            continue
        if start_date is not None and filed < start_date:
            continue
        if end_date is not None and filed > end_date:
            continue
        if acc in seen_accessions:
            raise XBRLError('corpus_completeness_duplicate_metadata_accession')
        seen_accessions.add(acc)
        amends = raw.get('amends_accession')
        if amends is not None:
            if not isinstance(amends, str) or not ACCESSION.fullmatch(amends):
                raise XBRLError('corpus_completeness_record_contract')
            amended_by.setdefault(amends, []).append(acc)

        stored = ingested.get(acc)
        if stored is None:
            status = 'MISSING_FROM_COLLECTION'
            reason = 'NOT_INGESTED'
            missing_accessions.append(acc)
        else:
            src = stored['source']
            mismatches = []
            if src['form'] != form:
                mismatches.append('FORM_MISMATCH')
            if src['filed'] != filed:
                mismatches.append('FILED_DATE_MISMATCH')
            if amends is not None and src.get('amends_accession') != amends:
                mismatches.append('AMENDS_ACCESSION_MISMATCH')
            if raw.get('accepted_at') is not None and src.get('accepted_at') is not None:
                if sec.acceptance_ns(raw['accepted_at']) != sec.acceptance_ns(src['accepted_at']):
                    mismatches.append('ACCEPTED_AT_MISMATCH')
            if mismatches:
                status = 'AMBIGUOUS_METADATA'
                reason = ','.join(mismatches)
                ambiguous_accessions.append(acc)
            else:
                status = 'PRESENT_INGESTED'
                reason = None
                present_accessions.append(acc)

        rows.append({
            'accession': acc,
            'form': form,
            'filed': filed,
            'report_date': raw.get('report_date'),
            'accepted_at': raw.get('accepted_at'),
            'amends_accession': amends,
            'is_amendment': form.endswith('/A'),
            'status': status,
            'reason': reason,
            'ingested_parsed_sha256': None if stored is None else stored['canonical_sha256'],
        })

    # Annotate superseded base filings when an amendment is present in metadata.
    for row in rows:
        superseding = sorted(amended_by.get(row['accession'], ()))
        row['superseded_by_accessions'] = superseding
        row['has_amendment_in_metadata'] = bool(superseding)

    rows.sort(key=lambda r: (r['filed'], r['accession']))
    extra_in_collection = sorted(
        acc for acc, stored in ingested.items()
        if stored['source']['form'] in allowed_forms
        and (start_date is None or stored['source']['filed'] >= start_date)
        and (end_date is None or stored['source']['filed'] <= end_date)
        and acc not in seen_accessions
    )
    corpus_complete = (
        len(rows) > 0
        and len(missing_accessions) == 0
        and len(ambiguous_accessions) == 0
        and len(extra_in_collection) == 0
    )
    result = {
        'schema': SCHEMA,
        'cik': cik,
        'form_family': form_family,
        'start_date': start_date,
        'end_date': end_date,
        'metadata_receipt_sha256': receipt_sha,
        'collection_sha256': collection.page()['collection_sha256'],
        'expected_count': len(rows),
        'present_count': len(present_accessions),
        'missing_count': len(missing_accessions),
        'ambiguous_count': len(ambiguous_accessions),
        'extra_unlisted_count': len(extra_in_collection),
        'missing_accessions': sorted(missing_accessions),
        'ambiguous_accessions': sorted(ambiguous_accessions),
        'extra_unlisted_accessions': extra_in_collection,
        'corpus_complete_for_supplied_metadata': corpus_complete,
        'status': (
            'COMPLETE_FOR_SUPPLIED_METADATA' if corpus_complete
            else 'EMPTY_METADATA_RANGE' if not rows
            else 'INCOMPLETE_OR_AMBIGUOUS_CORPUS'
        ),
        'filings': rows,
        'provider_requested': False,
        'policy': (
            'Corpus completeness is evaluated strictly against the supplied SEC '
            'submissions metadata receipt; never claims unverified external coverage'
        ),
    }
    if len(canonical(result)) > MAX_OUTPUT:
        raise XBRLError('corpus_completeness_output_budget')
    result['sha256'] = digest(result)
    return result
