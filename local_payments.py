"""Interactive local launcher. No payment credentials in project files or CLI arguments."""
import getpass
import hashlib
import os
from pathlib import Path
import warnings

from razorpay_test import RazorpayTest

# Separate local copies can use different test accounts.
ROOT = Path(__file__).resolve().parent
TAG = hashlib.sha256(os.path.normcase(str(ROOT)).encode()).hexdigest()[:16]
TARGET = 'JaadiCrunch/RazorpayTest/' + TAG


class WindowsStore:
    def __init__(self):
        import pywintypes
        import win32cred
        self.api = win32cred
        self.error = pywintypes.error

    def load(self):
        try:
            record = self.api.CredRead(TARGET, self.api.CRED_TYPE_GENERIC, 0)
        except (TypeError, ValueError):
            raise OSError('Invalid credential response') from None
        except self.error as exc:
            if exc.winerror == 1168:  # ERROR_NOT_FOUND
                return None
            raise OSError('Credential read failed') from None
        try:
            return RazorpayTest(record['UserName'], record['CredentialBlob'].decode('utf-16-le'))
        except (ValueError, AttributeError, TypeError, KeyError):
            raise OSError('Invalid saved credential') from None

    def save(self, gateway):
        try:
            self.api.CredWrite({
                'Type': self.api.CRED_TYPE_GENERIC,
                'TargetName': TARGET,
                'Persist': self.api.CRED_PERSIST_LOCAL_MACHINE,
                'UserName': gateway.key,
                # pywin32 311 converts Python text to WCHARs on write.
                # CredRead returns the stored bytes, decoded in load().
                'CredentialBlob': gateway._secret,
            }, 0)
        except (self.error, TypeError, ValueError):
            raise OSError('Credential save failed') from None
        saved = self.load()
        if saved is None or saved.key != gateway.key or saved._secret != gateway._secret:
            raise OSError('Credential verification failed')


def prompt_keys():
    key = input('Razorpay TEST Key ID (rzp_test_...): ').strip()
    if not key.startswith('rzp_test_'):
        raise SystemExit('Only Razorpay Test Mode key IDs are allowed.')
    with warnings.catch_warnings():
        warnings.simplefilter('error', getpass.GetPassWarning)
        try:
            secret = getpass.getpass('Test Key Secret (hidden): ').strip()
        except getpass.GetPassWarning:
            raise SystemExit('Private input required. Run Start-Local.cmd directly.') from None
    try:
        return RazorpayTest(key, secret)
    except ValueError:
        raise SystemExit('Invalid test key format. No credentials saved.') from None


def choose_gateway(*, test_only=False):
    print('1  Cash on delivery + Razorpay Test Mode (use saved keys if available)')
    print('2  Cash on delivery only (no key access)')
    print('3  Enter another test key pair')
    choice = '1' if test_only else input('Choose 1, 2 or 3 [1]: ').strip() or '1'
    if choice == '2':
        return None
    if choice not in ('1', '3'):
        raise SystemExit('Invalid option. Restart and select 1, 2 or 3.')

    vault = None
    if os.name == 'nt':
        try:
            vault = WindowsStore()
            if choice == '1':
                saved = vault.load()
                if saved is not None:
                    print('Using saved test keys from Windows Credential Manager.')
                    return saved
        except (ImportError, OSError):
            vault = None
            print('Windows credential storage unavailable. Using session-only input.')
    gateway = prompt_keys()
    if vault is not None:
        print('Skip saving on a shared Windows account. Keep the original keys for pending payments.')
        if input('Save or replace the test keys for this folder in Windows Credential Manager? [y/N] ').strip().lower() in ('y', 'yes'):
            try:
                vault.save(gateway)
            except OSError:
                print('Could not verify the saved keys. Continuing with the entered test keys for this session.')
            else:
                print('Saved under Windows Credentials > Generic Credentials >', TARGET)
    return gateway
