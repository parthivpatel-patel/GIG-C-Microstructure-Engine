import test from 'node:test';
import assert from 'node:assert/strict';
import {
  validateIssuerElrStatementsPacket,
  validateCorpusCompletenessPacket,
} from './issuerElrCorpusContract.ts';

const SHA = 'a'.repeat(64);

test('validateIssuerElrStatementsPacket admits valid packet and rejects inferred aliases or bad counts', () => {
  const valid = {
    schema: 'gig.sec.xbrl.issuer_elr_statements.v1',
    issuer_cik: '0000320193',
    accession: '0000320193-25-000010',
    original_parsed_sha256: SHA,
    dts_sha256: SHA,
    label_language: 'en-US',
    elr_count: 1,
    elrs: [
      {
        role_uri: 'https://issuer.example/role/Ops',
        role_type: { role_uri: 'https://issuer.example/role/Ops', definition: 'Ops', used_on: ['link:presentationLink'] },
        status: 'AVAILABLE',
        reason: null,
        hierarchy: [],
        periods: [],
      },
    ],
    gaap_aliases_inferred: false,
    values_filled: false,
    policy: 'exact',
    sha256: SHA,
  };
  const parsed = validateIssuerElrStatementsPacket(valid);
  assert.equal(parsed.elr_count, 1);
  assert.throws(() => validateIssuerElrStatementsPacket({ ...valid, gaap_aliases_inferred: true }), /inferred aliases/);
  assert.throws(() => validateIssuerElrStatementsPacket({ ...valid, elr_count: 2 }), /elr_count/);
});

test('validateCorpusCompletenessPacket enforces count-to-completeness consistency and rejects tampering', () => {
  const valid = {
    schema: 'gig.sec.xbrl.corpus_completeness.v1',
    cik: '0000320193',
    form_family: '10-K',
    metadata_receipt_sha256: SHA,
    collection_sha256: SHA,
    expected_count: 2,
    present_count: 2,
    missing_count: 0,
    ambiguous_count: 0,
    extra_unlisted_count: 0,
    missing_accessions: [],
    ambiguous_accessions: [],
    extra_unlisted_accessions: [],
    corpus_complete_for_supplied_metadata: true,
    status: 'COMPLETE_FOR_SUPPLIED_METADATA',
    provider_requested: false,
    sha256: SHA,
  };
  const parsed = validateCorpusCompletenessPacket(valid);
  assert.equal(parsed.corpus_complete_for_supplied_metadata, true);
  assert.throws(
    () => validateCorpusCompletenessPacket({ ...valid, missing_count: 1 }),
    /completeness boolean inconsistent/,
  );
  assert.throws(
    () => validateCorpusCompletenessPacket({ ...valid, provider_requested: true }),
    /provider_requested/,
  );
});
