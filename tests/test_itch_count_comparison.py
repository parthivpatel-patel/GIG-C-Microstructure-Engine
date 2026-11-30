import json
import unittest

from scripts.compare_itch_frame_counts import compare

PIN = '0'*64
SCAN = json.dumps({'schema':'gig.itch.frame_scan.v1','decoded_sha256':PIN,
                   'record_count':3,'type_byte_counts':{'65':1,'83':2}}).encode()
COUNTS = b'type           count\nA 1\nS 2\n\nmessages   3\n'


class FrameCountComparison(unittest.TestCase):
    def test_exact_total_and_type_counts(self):
        result = compare(SCAN, COUNTS, PIN)
        self.assertEqual(result['status'], 'COUNTS_AGREE')
        self.assertFalse(result['exchange_certified'])
        self.assertFalse(result['l3_compared'])

    def test_wrong_pin_duplicates_and_reference_failures(self):
        with self.assertRaises(ValueError):
            compare(SCAN, COUNTS, '1'*64)
        with self.assertRaises(ValueError):
            compare(SCAN, COUNTS + b'A 1\n', PIN)
        for output in (COUNTS.replace(b'S 2', b'S 1'), COUNTS + b'malformed  1\n',
                       COUNTS + b'warning: 2 trailing bytes not consumed\n'):
            self.assertNotEqual(compare(SCAN, output, PIN)['status'], 'COUNTS_AGREE')
