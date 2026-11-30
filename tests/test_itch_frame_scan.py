"""Offline checks for the pinned BinaryFILE structural scan."""
import hashlib
import json
import io
from pathlib import Path
import subprocess
import sys
import os
import tempfile
import unittest

DRIVER = None
OPEN = b'\0\x0cS' + b'\0' * 10 + b'O'
CLOSE = OPEN[:-1] + b'C'


class FrameScan(unittest.TestCase):
    def scan(self, raw, digest=None, *scope):
        if DRIVER is None:
            self.skipTest('native frame scan driver required')
        return subprocess.run((DRIVER, digest or hashlib.sha256(raw).hexdigest(), *scope),
                              input=raw, capture_output=True, timeout=10)

    def test_explicit_termination_and_final_event(self):
        for terminal in (b'', b'\0\0'):
            raw = OPEN + CLOSE + terminal
            result = self.scan(raw)
            self.assertEqual(result.returncode, 0, result.stderr)
            receipt = json.loads(result.stdout)
            self.assertEqual(receipt['decoded_bytes'], len(raw))
            self.assertEqual(receipt['record_count'], 2)
            self.assertEqual(receipt['type_byte_counts'], {'83': 2})
            self.assertEqual(receipt['retained_layout_unknown_count'], 0)
            self.assertEqual(receipt['retained_layout_length_mismatch_count'], 0)
            self.assertEqual(receipt['binaryfile_terminator'], bool(terminal))
            self.assertFalse(receipt['l3_reconstructed'])

    def test_no_receipt_on_truncation_trailing_or_wrong_identity(self):
        for raw in (OPEN, OPEN+CLOSE[:-1], OPEN+CLOSE+b'\0',
                    OPEN+CLOSE+OPEN, OPEN+CLOSE+b'\0\0x'):
            result = self.scan(raw)
            self.assertEqual(result.returncode, 1)
            self.assertEqual(result.stdout, b'')
        self.assertEqual(self.scan(OPEN+CLOSE, '0'*64).returncode, 1)

    def test_frame_split_at_io_block_boundary(self):
        payload = b'A' * 65535
        raw = OPEN + (b'\xff\xff' + payload) * 17 + CLOSE
        result = self.scan(raw)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)['type_byte_counts'], {'65': 17, '83': 2})
        self.assertEqual(json.loads(result.stdout)['retained_layout_length_mismatch_count'],17)

    def test_selected_book_order_identity_priority_and_prefix(self):
        sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
        from reference_itch_selected_book import replay
        def packet(kind, payload):
            wire=kind+b'\0\1'+b'\0'*8+payload
            return len(wire).to_bytes(2,'big')+wire
        def fields(*pairs):
            return b''.join(value.to_bytes(width,'big') for value,width in pairs)
        stock=b'TEST    '
        directory=packet(b'R',stock+b'QN'+fields((100,4))+b'NC  PNN1N'+b'\0'*4+b'N')
        def add(ref,side,quantity,price):
            return packet(b'A',fields((ref,8))+side+fields((quantity,4))+stock+fields((price,4)))
        add_bid=add(11,b'B',10,10000)
        add_second=add(12,b'B',20,10000)
        add_ask=add(30,b'S',9,10200)
        execution=packet(b'E',fields((11,8),(3,4),(1,8)))
        cancel=packet(b'X',fields((12,8),(4,4)))
        replace=packet(b'U',fields((11,8),(13,8),(5,4),(10000,4)))
        raw=OPEN+directory+add_bid+add_second+add_ask+execution+cancel+replace+CLOSE
        expected=b'12,B,10000,16,3\n13,B,10000,5,7\n30,S,10200,9,4\n'
        result=self.scan(raw,None,'1')
        self.assertEqual(result.returncode,0,result.stderr)
        receipt=json.loads(result.stdout)
        self.assertEqual(receipt['selected_book']['order_state_sha256'],hashlib.sha256(expected).hexdigest())
        self.assertEqual(receipt['selected_book']['mutations'],6)
        reference=replay(io.BytesIO(raw),hashlib.sha256(raw).hexdigest(),1)
        self.assertEqual(reference['order_state_sha256'],receipt['selected_book']['order_state_sha256'])
        prefix=self.scan(raw,None,'1','5')
        self.assertEqual(prefix.returncode,0,prefix.stderr)
        point=json.loads(prefix.stdout)
        self.assertEqual(point['selected_book_frame_count'],5)
        self.assertEqual(point['selected_book']['mutations'],3)
        reference_prefix=replay(io.BytesIO(raw),hashlib.sha256(raw).hexdigest(),1,5)
        self.assertEqual(reference_prefix['order_state_sha256'],point['selected_book']['order_state_sha256'])
        self.assertEqual(self.scan(raw,None,'1','10').returncode,1)
        for malformed in (OPEN+directory+execution+CLOSE,OPEN+directory+add_bid+add_bid+CLOSE,
                          OPEN+add_bid+CLOSE):
            self.assertEqual(self.scan(malformed,None,'1').stdout,b'')
        def second(frame):
            return frame[:4]+b'\2'+frame[5:]
        raw=OPEN+directory+second(directory.replace(b'TEST',b'TWO '))+add_bid+second(add_ask.replace(b'TEST',b'TWO '))+CLOSE
        receipt=json.loads(self.scan(raw,None,'--all-locates').stdout)['market_book']
        self.assertEqual(receipt['directory_count'],2)
        self.assertEqual(receipt['active_orders'],2)
        self.assertEqual(receipt['order_state_sha256'],hashlib.sha256(b'1,11,B,10000,10,3\n2,30,S,10200,9,4\n').hexdigest())
        for limit in (None, 4):
            args = ('--all-locates',) if limit is None else ('--all-locates', str(limit))
            native = json.loads(self.scan(raw, None, *args).stdout)
            reference = replay(io.BytesIO(raw), hashlib.sha256(raw).hexdigest(), 0, limit)
            self.assertEqual(native['market_book_frame_count'], reference['market_book_frame_count'])
            for field in ('directory_count', 'active_orders', 'mutations', 'order_state_sha256'):
                self.assertEqual(native['market_book'][field], reference[field])
        invalid = raw[:-len(CLOSE)] + second(execution) + CLOSE
        with self.assertRaisesRegex(ValueError, 'unknown live order'):
            replay(io.BytesIO(invalid), hashlib.sha256(invalid).hexdigest(), 0)
        self.assertEqual(self.scan(raw[:-len(CLOSE)]+second(execution)+CLOSE,None,'--all-locates').returncode,1)

    @unittest.skipUnless(os.name == 'posix', 'POSIX checkpoint publication required')
    def test_whole_market_checkpoint_resume_and_refusal(self):
        def frame(kind, locate, body):
            wire = kind + locate.to_bytes(2, 'big') + bytes(8) + body
            return len(wire).to_bytes(2, 'big') + wire

        stock = b'TEST    '
        directory = frame(b'R', 1, stock + b'QN' + (100).to_bytes(4, 'big') +
                          b'NC  PNN1N' + bytes(4) + b'N')
        order = (17).to_bytes(8, 'big')
        add = frame(b'A', 1, order + b'B' + (20).to_bytes(4, 'big') +
                    stock + (10000).to_bytes(4, 'big'))
        replace = frame(b'U', 1, order + (18).to_bytes(8, 'big') +
                        (15).to_bytes(4, 'big') + (10100).to_bytes(4, 'big'))
        other_directory = frame(b'R', 2, b'TWO     ' + directory[21:])
        other_add = frame(b'A', 2, (31).to_bytes(8, 'big') + b'S' + (9).to_bytes(4, 'big') +
                          b'TWO     ' + (10200).to_bytes(4, 'big'))
        raw = OPEN + directory + other_directory + add + other_add + replace + CLOSE + b'\0\0'
        direct = json.loads(self.scan(raw, None, '--all-locates').stdout)
        with tempfile.TemporaryDirectory() as folder:
            checkpoint = Path(folder) / 'market.state'
            save = ('--all-locates', '--save', str(checkpoint), '5')
            written = self.scan(raw, None, *save)
            self.assertEqual(written.returncode, 0, written.stderr)
            saved = json.loads(written.stdout)
            retained = checkpoint.read_bytes()
            self.assertEqual(checkpoint.stat().st_mode & 0o777, 0o600)
            self.assertEqual(saved['checkpoint_sha256'], hashlib.sha256(retained).hexdigest())
            self.assertEqual(self.scan(raw, None, *save).returncode, 1)
            self.assertEqual(checkpoint.read_bytes(), retained)
            resume = ('--all-locates', '--resume', str(checkpoint), saved['checkpoint_sha256'])
            resumed = self.scan(raw, None, *resume)
            self.assertEqual(resumed.returncode, 0, resumed.stderr)
            receipt = json.loads(resumed.stdout)
            self.assertEqual(receipt.pop('restored_frame_count'), 5)
            self.assertEqual(receipt, direct)
            self.assertEqual(self.scan(raw[:-2], None, *resume).stdout, b'')
            self.assertEqual(self.scan(raw[:-2], hashlib.sha256(raw).hexdigest(), *resume).stdout, b'')
            checkpoint.write_bytes(retained[:-1] + bytes([retained[-1] ^ 1]))
            self.assertEqual(self.scan(raw, None, *resume).stdout, b'')
            checkpoint.write_bytes(retained + b'\0')
            self.assertEqual(self.scan(raw, None, *resume).stdout, b'')
            checkpoint.write_bytes(retained[:-1])
            self.assertEqual(self.scan(raw, None, *resume).stdout, b'')
            checkpoint.unlink()
            self.assertEqual(self.scan(raw[:-2], hashlib.sha256(raw).hexdigest(), *save).stdout, b'')
            self.assertEqual(list(Path(folder).iterdir()), [])

            source_pin = hashlib.sha256(raw).hexdigest()
            prefix = OPEN + directory + other_directory + add + other_add
            save_prefix = ('--all-locates', '--save-prefix', str(checkpoint), '5')
            with subprocess.Popen((DRIVER, source_pin, *save_prefix), stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE) as interrupted:
                interrupted.stdin.write(OPEN)
                interrupted.stdin.flush()
                interrupted.kill()
                stdout, _ = interrupted.communicate(timeout=10)
            self.assertEqual(stdout, b'')
            self.assertFalse(checkpoint.exists())
            written = self.scan(prefix, source_pin, *save_prefix)
            self.assertEqual(written.returncode, 0, written.stderr)
            saved = json.loads(written.stdout)
            self.assertFalse(saved['whole_source_verified'])
            self.assertEqual(saved['prefix_sha256'], hashlib.sha256(prefix).hexdigest())
            resume = ('--all-locates', '--resume', str(checkpoint), saved['checkpoint_sha256'])
            resumed = self.scan(raw, source_pin, *resume)
            self.assertEqual(resumed.returncode, 0, resumed.stderr)
            receipt = json.loads(resumed.stdout)
            self.assertEqual(receipt.pop('restored_frame_count'), 5)
            self.assertEqual(receipt, direct)
            changed = bytearray(raw)
            changed[len(OPEN) + 12] ^= 1
            self.assertEqual(self.scan(changed, source_pin, *resume).stdout, b'')
            self.assertEqual(self.scan(prefix, source_pin, *resume).stdout, b'')
            target = checkpoint.with_name('moved.state')
            checkpoint.rename(target)
            checkpoint.symlink_to(target)
            self.assertEqual(self.scan(raw, source_pin, *resume).stdout, b'')
            checkpoint.unlink()
            os.mkfifo(checkpoint)
            self.assertEqual(self.scan(raw, source_pin, *resume).stdout, b'')
            checkpoint.unlink()
            # A structural frame crosses the scanner's 1 MiB read boundary.
            filler = (b'\xff\xff' + b'?' * 65535) * 17
            large_prefix = prefix + filler
            large_raw = large_prefix + replace + CLOSE
            large_pin = hashlib.sha256(large_raw).hexdigest()
            written = self.scan(large_prefix, large_pin, *save_prefix[:-1], '22')
            self.assertEqual(written.returncode, 0, written.stderr)
            saved = json.loads(written.stdout)
            self.assertEqual(saved['prefix_sha256'], hashlib.sha256(large_prefix).hexdigest())
            resumed = self.scan(large_raw, large_pin, *resume[:-1], saved['checkpoint_sha256'])
            self.assertEqual(resumed.returncode, 0, resumed.stderr)
            direct_large = self.scan(large_raw, large_pin, '--all-locates')
            self.assertEqual(direct_large.returncode, 0, direct_large.stderr)
            receipt = json.loads(resumed.stdout)
            self.assertEqual(receipt.pop('restored_frame_count'), 22)
            self.assertEqual(receipt, json.loads(direct_large.stdout))




if __name__ == '__main__':
    DRIVER = sys.argv.pop(1)
    unittest.main()
