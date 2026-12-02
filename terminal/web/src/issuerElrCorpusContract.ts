/**
 * Strict frontend admission contracts for:
 * - gig.sec.xbrl.issuer_elr_statements.v1
 * - gig.sec.xbrl.corpus_completeness.v1
 *
 * Fail closed on missing SHA-256 seals, inferred GAAP aliases, filled values,
 * or unverified external coverage claims.
 */

export interface IssuerElrHierarchyItem {
  concept: string;
  parent: string | null;
  depth: number;
  order: string | null;
  abstract: boolean;
  period_type: string | null;
  balance: string | null;
  preferred_label_role: string | null;
  is_period_start: boolean;
  is_period_end: boolean;
  is_total: boolean;
  is_negated_display: boolean;
  label: { text: string | null; role: string | null; status: string };
}

export interface IssuerElrView {
  role_uri: string;
  role_type: { role_uri: string; definition: string | null; used_on: string[] } | null;
  status: string;
  reason: string | null;
  hierarchy: IssuerElrHierarchyItem[];
  periods: Array<{ start: string | null; end: string; rows: Array<{ concept: string; depth: number; status: string; value: string | null }> }>;
}

export interface IssuerElrStatementsPacket {
  schema: 'gig.sec.xbrl.issuer_elr_statements.v1';
  issuer_cik: string;
  accession: string;
  original_parsed_sha256: string;
  dts_sha256: string;
  label_language: string;
  elr_count: number;
  elrs: IssuerElrView[];
  gaap_aliases_inferred: false;
  values_filled: false;
  policy: string;
  sha256: string;
}

export interface CorpusCompletenessPacket {
  schema: 'gig.sec.xbrl.corpus_completeness.v1';
  cik: string;
  form_family: string;
  metadata_receipt_sha256: string;
  collection_sha256: string;
  expected_count: number;
  present_count: number;
  missing_count: number;
  ambiguous_count: number;
  extra_unlisted_count: number;
  missing_accessions: string[];
  ambiguous_accessions: string[];
  extra_unlisted_accessions: string[];
  corpus_complete_for_supplied_metadata: boolean;
  status: string;
  provider_requested: false;
  sha256: string;
}

const SHA256_RE = /^[0-9a-f]{64}$/;
const CIK_RE = /^[0-9]{10}$/;

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

export function validateIssuerElrStatementsPacket(input: unknown): IssuerElrStatementsPacket {
  if (!isRecord(input)) throw new Error('issuer_elr_contract: not an object');
  if (input.schema !== 'gig.sec.xbrl.issuer_elr_statements.v1') {
    throw new Error('issuer_elr_contract: invalid schema');
  }
  if (typeof input.issuer_cik !== 'string' || !CIK_RE.test(input.issuer_cik)) {
    throw new Error('issuer_elr_contract: invalid issuer_cik');
  }
  if (typeof input.sha256 !== 'string' || !SHA256_RE.test(input.sha256)) {
    throw new Error('issuer_elr_contract: invalid sha256');
  }
  if (typeof input.dts_sha256 !== 'string' || !SHA256_RE.test(input.dts_sha256)) {
    throw new Error('issuer_elr_contract: invalid dts_sha256');
  }
  if (input.gaap_aliases_inferred !== false || input.values_filled !== false) {
    throw new Error('issuer_elr_contract: inferred aliases or filled values forbidden');
  }
  if (!Array.isArray(input.elrs) || input.elr_count !== input.elrs.length) {
    throw new Error('issuer_elr_contract: elr_count mismatch');
  }
  for (const elr of input.elrs) {
    if (!isRecord(elr) || typeof elr.role_uri !== 'string' || !Array.isArray(elr.hierarchy) || !Array.isArray(elr.periods)) {
      throw new Error('issuer_elr_contract: malformed ELR entry');
    }
  }
  return input as unknown as IssuerElrStatementsPacket;
}

export function validateCorpusCompletenessPacket(input: unknown): CorpusCompletenessPacket {
  if (!isRecord(input)) throw new Error('corpus_completeness_contract: not an object');
  if (input.schema !== 'gig.sec.xbrl.corpus_completeness.v1') {
    throw new Error('corpus_completeness_contract: invalid schema');
  }
  if (typeof input.cik !== 'string' || !CIK_RE.test(input.cik)) {
    throw new Error('corpus_completeness_contract: invalid cik');
  }
  if (typeof input.sha256 !== 'string' || !SHA256_RE.test(input.sha256)) {
    throw new Error('corpus_completeness_contract: invalid sha256');
  }
  if (typeof input.metadata_receipt_sha256 !== 'string' || !SHA256_RE.test(input.metadata_receipt_sha256)) {
    throw new Error('corpus_completeness_contract: invalid metadata_receipt_sha256');
  }
  if (input.provider_requested !== false) {
    throw new Error('corpus_completeness_contract: provider_requested must be false');
  }
  if (
    typeof input.expected_count !== 'number' ||
    typeof input.present_count !== 'number' ||
    typeof input.missing_count !== 'number' ||
    typeof input.ambiguous_count !== 'number' ||
    typeof input.extra_unlisted_count !== 'number'
  ) {
    throw new Error('corpus_completeness_contract: invalid counts');
  }
  const impliedComplete =
    input.expected_count > 0 &&
    input.missing_count === 0 &&
    input.ambiguous_count === 0 &&
    input.extra_unlisted_count === 0;
  if (input.corpus_complete_for_supplied_metadata !== impliedComplete) {
    throw new Error('corpus_completeness_contract: completeness boolean inconsistent with counts');
  }
  return input as unknown as CorpusCompletenessPacket;
}
