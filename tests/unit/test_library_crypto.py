import unittest

from data.library_crypto import (CryptoError, decrypt_bundle, encrypt_bundle,
                                 is_encrypted)
from data.library_transfer import build_bundle, parse_bundle


def _bundle():
    return build_bundle([{
        "id": "f1", "name": "A",
        "segments": [{"text": "X := C > 1", "target": "main"}],
        "params_text": "", "source": "hub",
        "created_at": "", "updated_at": "",
    }], [], app_version="test")


class TestLibraryCrypto(unittest.TestCase):
    def test_round_trip(self):
        plain = _bundle()
        encrypted = encrypt_bundle(plain, "correct horse")
        self.assertTrue(is_encrypted(encrypted))
        self.assertNotIn("X := C > 1", str(encrypted))
        self.assertEqual(decrypt_bundle(encrypted, "correct horse"), plain)
        self.assertTrue(parse_bundle(
            decrypt_bundle(encrypted, "correct horse")).section("functions").ok)

    def test_wrong_password_fails_generically(self):
        encrypted = encrypt_bundle(_bundle(), "correct horse")
        with self.assertRaises(CryptoError) as ctx:
            decrypt_bundle(encrypted, "wrong password")
        self.assertIn("密码错误或文件已被修改", str(ctx.exception))

    def test_tampered_ciphertext_fails(self):
        encrypted = encrypt_bundle(_bundle(), "correct horse")
        text = encrypted["ciphertext"]
        encrypted["ciphertext"] = ("A" if text[0] != "A" else "B") + text[1:]
        with self.assertRaises(CryptoError):
            decrypt_bundle(encrypted, "correct horse")

    def test_short_password_rejected(self):
        with self.assertRaises(CryptoError):
            encrypt_bundle(_bundle(), "short")

    def test_plain_bundle_not_reported_as_encrypted(self):
        self.assertFalse(is_encrypted(_bundle()))


if __name__ == "__main__":
    unittest.main()
