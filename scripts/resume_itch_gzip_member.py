#!/usr/bin/env python3
"""Continue a private active ITCH checkpoint with an independently pinned gzip member."""
import argparse
from dataclasses import asdict, fields
import hashlib
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from gig_microstructure.itch_recovery import ItchAdmission, ItchRecovery, ItchSourceAdmission, MAX_BYTES
from gig_microstructure.itch_capsule_store import ItchCapsulePersistenceError
from terminal.itch_product import read_private
from terminal.verification.artifacts import decode


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('checkpoint', 'member', 'admission', 'admission-sha256', 'output'):
        parser.add_argument('--' + name, required=True)
    args = parser.parse_args(argv)
    try:
        manifest_bytes = read_private(args.admission, limit=8192)
        if hashlib.sha256(manifest_bytes).hexdigest() != args.admission_sha256:
            raise ValueError('itch_member_admission_digest')
        manifest = decode(manifest_bytes, numeric_policy='exact-integer')
        if set(manifest) != {'checkpoint', 'member'}:
            raise ValueError('itch_member_admission_shape')

        def admission(key, kind):
            value = manifest[key]
            if type(value) is not dict or set(value) != {field.name for field in fields(kind)}:
                raise ValueError('itch_member_admission_shape')
            return kind(**value)

        checkpoint = read_private(args.checkpoint, limit=MAX_BYTES)
        member = read_private(args.member, limit=MAX_BYTES)
        input_admission = admission('checkpoint', ItchAdmission)
        member_admission = admission('member', ItchSourceAdmission)
        owner, boundary = ItchRecovery.resume_gzip_member(checkpoint, input_admission, member, member_admission)
        result = {'schema':'gig.itch.gzip_member_continuation.v1', 'checkpoint':asdict(owner.admission),
                  'parent_checkpoint_sha256':input_admission.artifact_sha256, 'member':asdict(member_admission),
                  'decoded':asdict(boundary)}
        try:
            file = ItchRecovery.persist_checkpoint_file(str(Path(args.output).absolute()), owner.checkpoint(), owner.admission)
        except ItchCapsulePersistenceError as error:
            if not error.published and not error.publication_unknown:
                raise
            result.update(status='PUBLICATION_REQUIRES_REOPEN', published=error.published,
                          publication_unknown=error.publication_unknown)
            print(json.dumps(result, sort_keys=True))
            return 1
        print(json.dumps({**result, 'status':'CHECKPOINT_PUBLISHED', 'file':asdict(file)}, sort_keys=True))
        return 0
    except (ValueError, OSError, RuntimeError):
        print(json.dumps({'schema':'gig.itch.gzip_member_continuation.v1', 'status':'REJECTED'}))
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
