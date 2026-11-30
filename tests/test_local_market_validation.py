import hashlib
import gzip
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'scripts/local_market_validation.py'


class LocalMarketValidation(unittest.TestCase):
    def test_nasdaq_hands_only_the_verified_decoded_bytes_to_the_scanner(self):
        from scripts import local_market_validation as local
        driver = os.environ.get('GIG_ITCH_TEST_DRIVER')
        if not driver:
            self.skipTest('native scanner required')
        raw = b'\0\x0cS' + b'\0'*10 + b'C'
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            archive = folder / local.NASDAQ
            archive.write_bytes(gzip.compress(raw))
            archive.chmod(0o600)
            sidecar = archive.with_name(archive.name+'.sha256')
            sidecar.write_text(f'{hashlib.sha256(archive.read_bytes()).hexdigest()}  {archive.name}\n')
            sidecar.chmod(0o600)
            args = SimpleNamespace(permission_reference='fixture', driver=Path(driver), reference=None,
                                   stock_locate=None, all_locates=False, frame_count=None, compare_orders=False)
            for correct in (True,False):
                output = folder / str(correct)
                output.mkdir()
                def fingerprint_stub(name,*argv):
                    self.assertEqual(name,'fingerprint_nasdaq_itch_sample.py')
                    Path(argv[-1]).write_text(json.dumps({'decoded_bytes':len(raw),
                        'decoded_sha256':hashlib.sha256(raw).hexdigest() if correct else '0'*64}))
                with patch.object(local,'script',side_effect=fingerprint_stub):
                    if correct:
                        local.nasdaq(args,folder,output)
                        self.assertEqual(json.loads((output/'gig-frames.json').read_text())['record_count'],1)
                    else:
                        with self.assertRaisesRegex(ValueError,'decoded byte identity'):
                            local.nasdaq(args,folder,output)
                        self.assertFalse((output/'gig-frames.json').exists())
    def test_requires_local_confirmation_before_opening_inputs(self):
        command = [sys.executable, str(SCRIPT), 'lobster', '--private-directory', '/missing',
                   '--result-directory', '/missing/result', '--permission-reference',
                   'fixture', '--driver', '/missing/driver']
        for arguments, options in [(command, {}), (command + ['--confirm-local-processing'],
                                                   {'CODESPACES': 'true'})]:
            ran = subprocess.run(arguments, env={**os.environ, **options},
                                 capture_output=True, timeout=10)
            self.assertEqual(ran.returncode, 2)
            self.assertIn(b'Approved local processing is required', ran.stderr)

    def test_lobster_archive_runs_native_analysis_and_refuses_repeat(self):
        driver = os.environ.get('GIG_LOBSTER_TEST_DRIVER')
        if not driver:
            self.skipTest('native validator required')
        sys.path.insert(0, str(ROOT / 'scripts'))
        from lobster_synthetic import rows,write
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            path = folder / 'LOBSTER_SampleFile_AAPL_2012-06-21_5.zip'
            _, messages, book = write(folder/'fixture', *rows())
            with zipfile.ZipFile(path,'w') as archive:
                archive.write(messages, 'AAPL_2012-06-21_1_2_message_5.csv')
                archive.write(book, 'AAPL_2012-06-21_1_2_orderbook_5.csv')
            path.chmod(0o600)
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            pin = path.with_name(path.name+'.sha256')
            pin.write_text(f'{digest}  {path.name}\n')
            pin.chmod(0o600)
            output = folder / 'result'
            command = [sys.executable, str(SCRIPT), 'lobster', '--private-directory', tmp,
                       '--result-directory', str(output), '--permission-reference', 'fixture',
                       '--driver', str(Path(driver).absolute()), '--confirm-local-processing']
            env = {k:v for k,v in os.environ.items()
                   if k not in ('CODESPACES','GITHUB_ACTIONS','GITPOD_WORKSPACE_ID')}
            ran = subprocess.run(command, env=env, capture_output=True, timeout=20)
            self.assertEqual(ran.returncode,0,ran.stderr)
            report = output / 'lobster-result.json'
            self.assertEqual(report.stat().st_mode & 0o777,0o600)
            value = json.loads(report.read_bytes())
            self.assertEqual(value['statistics']['depth_matches'],8)
            self.assertFalse(value['full_l3_complete'])
            self.assertEqual(subprocess.run(command, env=env, capture_output=True,timeout=20).returncode,1)
