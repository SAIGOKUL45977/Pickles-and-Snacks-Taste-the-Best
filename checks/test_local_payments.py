"""No actual key, network access or Windows credential is used."""
from contextlib import redirect_stdout
from io import StringIO
from unittest import TestCase
from unittest.mock import patch, Mock
from types import SimpleNamespace
import local_payments as launcher

KEY = 'rzp_test_localfixture'
SECRET = 'only-a-test-fixture'


class FakeError(Exception):
    def __init__(self, code):
        self.winerror = code


class LocalPayments(TestCase):
    def setUp(self):
        self.api = Mock(CRED_TYPE_GENERIC=1, CRED_PERSIST_LOCAL_MACHINE=2)
        self.api.CredRead.side_effect = FakeError(1168)
        self.modules = patch.dict('sys.modules', win32cred=self.api, pywintypes=SimpleNamespace(error=FakeError))
        self.modules.start()
        self.addCleanup(self.modules.stop)

    def start(self, *answers, secret=SECRET):
        out = StringIO()
        with patch.object(launcher, 'os', SimpleNamespace(name='nt')), redirect_stdout(out), \
             patch('builtins.input', side_effect=answers), patch.object(launcher.getpass,'getpass',return_value=secret):
            result = launcher.choose_gateway()
        self.output = out.getvalue()
        self.assertNotIn(secret, self.output)
        self.assertNotIn(KEY, out.getvalue())
        return result

    def test_cash_offline(self):
        self.assertIsNone(self.start('2'))
        self.assertEqual(self.api.mock_calls, [])

    def test_session_only(self):
        self.assertEqual(self.start('', KEY, '').key, KEY)
        self.api.CredWrite.assert_not_called()

    def emulate_write(self, record, flags):
        # pywin32 311 accepts str on write but returns bytes on read.
        blob = record["CredentialBlob"]
        if not isinstance(blob, str):
            raise TypeError("Objects of type 'bytes' can not be converted to Unicode.")
        self.api.CredRead.side_effect = None
        self.api.CredRead.return_value = dict(record, CredentialBlob=blob.encode("utf-16-le"))

    def test_remember_and_load(self):
        self.api.CredWrite.side_effect = self.emulate_write
        self.start('1', KEY, 'y')
        record, flags = self.api.CredWrite.call_args.args
        self.assertEqual((record['Type'], record['Persist'], flags), (1,2,0))
        self.assertEqual(record['TargetName'], launcher.TARGET)
        self.assertEqual(record['CredentialBlob'], SECRET)
        self.assertIn('Saved under Windows Credentials', self.output)
        self.assertEqual(self.start('1')._secret, SECRET)
        self.api.CredWrite.assert_called_once()

    def test_new_pair_does_not_overwrite_by_default(self):
        self.assertEqual(self.start('3', KEY, 'n').key, KEY)
        self.assertEqual(self.api.mock_calls, [])

    def test_live_and_empty_rejected(self):
        with self.assertRaises(SystemExit):
            self.start('1', 'rzp_live_fixture')
        with self.assertRaises(SystemExit):
            self.start('3', KEY, secret='')
        self.api.CredWrite.assert_not_called()

    def test_invalid_saved_key_cannot_start(self):
        self.api.CredRead.side_effect = None
        self.api.CredRead.return_value = dict(UserName='rzp_live_fixture',CredentialBlob=SECRET.encode('utf-16-le'))
        self.assertEqual(self.start('1', KEY).key, KEY)
        self.api.CredWrite.assert_not_called()

    def test_vault_unavailable(self):
        self.api.CredRead.side_effect = FakeError(5)
        self.assertEqual(self.start('1', KEY).key, KEY)
        self.api.CredWrite.assert_not_called()

    def test_save_error_uses_memory_only(self):
        self.api.CredWrite.side_effect = FakeError(5)
        self.assertEqual(self.start('1', KEY, 'yes').key, KEY)

    def test_conversion_error_keeps_checkout_available(self):
        self.api.CredWrite.side_effect = TypeError('conversion rejected')
        self.assertEqual(self.start('1', KEY, 'y').key, KEY)
        self.assertIn('session', self.output)
        self.assertNotIn('Saved under Windows Credentials', self.output)

    def test_readback_mismatch_is_not_reported_as_saved(self):
        self.api.CredRead.side_effect = None
        self.api.CredRead.return_value = dict(UserName=KEY, CredentialBlob='other-fixture'.encode('utf-16-le'))
        self.assertEqual(self.start('3', KEY, 'y')._secret, SECRET)
        self.assertNotIn('Saved under Windows Credentials', self.output)
        self.assertIn('session', self.output)

    def test_no_unmasked_fallback(self):
        with patch('builtins.input',return_value=KEY), patch.object(
                launcher.getpass,'getpass',side_effect=launcher.getpass.GetPassWarning):
            with self.assertRaises(SystemExit):
                launcher.prompt_keys()
