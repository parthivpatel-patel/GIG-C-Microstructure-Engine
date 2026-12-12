"""Tests for local-only .env / .env.local loading and secret safety."""
from pathlib import Path
import tempfile
import unittest

from terminal.server.env_loader import load_local_env, parse_dotenv_line


class LocalEnvLoaderTests(unittest.TestCase):
    def test_parses_quotes_exports_comments_and_crlf(self):
        self.assertEqual(parse_dotenv_line('APCA_API_KEY_ID="PKTEST123456"'), ('APCA_API_KEY_ID', 'PKTEST123456'))
        self.assertEqual(parse_dotenv_line("export GIG_SEC_USER_AGENT='Alice alice@example.com'\r"), ('GIG_SEC_USER_AGENT', 'Alice alice@example.com'))
        self.assertEqual(parse_dotenv_line('GIG_ALPACA_ENABLED=1 # enable local alpaca'), ('GIG_ALPACA_ENABLED', '1'))
        self.assertIsNone(parse_dotenv_line('# full line comment'))
        self.assertIsNone(parse_dotenv_line('   '))

    def test_loads_dotenv_and_respects_existing_shell_env(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / '.env').write_text(
                'APCA_API_KEY_ID=FROM_DOTENV_KEY\n'
                'APCA_API_SECRET_KEY=FROM_DOTENV_SECRET\n'
                'GIG_ALPACA_ENABLED=1\n',
                encoding='utf-8',
            )
            env = {'GIG_ALPACA_ENABLED': '0'}
            summary = load_local_env(root=root, environ=env)
            self.assertTrue(summary['loaded'])
            self.assertEqual(summary['files'], ['.env'])
            self.assertEqual(env['APCA_API_KEY_ID'], 'FROM_DOTENV_KEY')
            self.assertEqual(env['APCA_API_SECRET_KEY'], 'FROM_DOTENV_SECRET')
            # Existing shell variable must win over .env
            self.assertEqual(env['GIG_ALPACA_ENABLED'], '0')
            # Summary must never expose secret values
            self.assertNotIn('FROM_DOTENV_SECRET', repr(summary))

    def test_maps_alpaca_short_aliases_when_canonical_absent(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / '.env').write_text(
                'ALPACA_API_KEY=ALIAS_KEY_123456\n'
                'ALPACA_SECRET_KEY=ALIAS_SECRET_123456\n',
                encoding='utf-8',
            )
            env: dict[str, str] = {}
            load_local_env(root=root, environ=env)
            self.assertEqual(env['APCA_API_KEY_ID'], 'ALIAS_KEY_123456')
            self.assertEqual(env['APCA_API_SECRET_KEY'], 'ALIAS_SECRET_123456')

    def test_refuses_to_load_in_cloud_or_codespaces_environment(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / '.env').write_text('APCA_API_KEY_ID=SHOULD_NOT_LOAD\n', encoding='utf-8')
            env = {'CODESPACES': 'true'}
            summary = load_local_env(root=root, environ=env)
            self.assertFalse(summary['loaded'])
            self.assertEqual(summary['reason'], 'non_local_environment')
            self.assertNotIn('APCA_API_KEY_ID', env)


if __name__ == '__main__':
    unittest.main()
