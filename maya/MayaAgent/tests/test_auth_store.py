# -*- coding: utf-8 -*-
"""Unit tests for MayaAgent AI connection config and 4-digit PIN vault.

Author: Sona
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from MayaAgent.scripts import auth_store
from MayaAgent.scripts.auth_store import (
    AIConnectionConfig,
    ConfigValidationError,
    LEGACY_VAULT_VERSION,
    PROVIDER_PRESETS,
    PinError,
    PinVault,
    VAULT_VERSION,
    default_vault_path,
    validate_pin,
)


class AuthStoreTests(unittest.TestCase):
    """Verify PIN validation, encryption/decryption, and config validation."""

    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.vault_path = Path(self.temp.name) / "maya_agent_vault.json"
        self.vault = PinVault(self.vault_path)
        self._install_fake_macos_keychain()

    def _install_fake_macos_keychain(self) -> None:
        """Prevent tests from accessing the real macOS Keychain."""
        keychain: dict[str, bytes] = {}

        def fake_set(account: str, secret: bytes) -> None:
            keychain[account] = secret

        def fake_get(account: str) -> bytes:
            if account not in keychain:
                raise OSError("missing")
            return keychain[account]

        def fake_delete(account: str) -> None:
            keychain.pop(account, None)

        for attr_name, fake_fn in (
            ("_macos_keychain_set", fake_set),
            ("_macos_keychain_get", fake_get),
            ("_macos_keychain_delete", fake_delete),
        ):
            patcher = patch.object(auth_store, attr_name, side_effect=fake_fn)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_validate_pin_requires_four_ascii_digits(self) -> None:
        self.assertEqual(validate_pin("0429"), "0429")
        for bad in ("", "123", "12345", "abcd", "12a4", "１２３４"):
            with self.assertRaises(PinError):
                validate_pin(bad)

    def test_save_and_unlock_roundtrip_without_plaintext_secret_leak(self) -> None:
        secret = "sk-test-super-secret-value-999"
        config = AIConnectionConfig(
            provider_preset="openai",
            base_url="https://api.openai.com/v1",
            model="gpt-4o-mini",
            api_key=secret,
            allow_remote=True,
            allow_lan_http=False,
        )
        self.vault.save(config, "4821")
        self.assertTrue(self.vault.exists())

        raw_text = self.vault_path.read_text(encoding="utf-8")
        self.assertNotIn(secret, raw_text)
        self.assertNotIn("api.openai.com", raw_text.replace("api.openai.com", ""))
        summary = self.vault.summary()
        self.assertEqual(summary["model"], "gpt-4o-mini")
        self.assertEqual(summary["host"], "api.openai.com")

        unlocked = self.vault.unlock("4821")
        self.assertEqual(unlocked.base_url, "https://api.openai.com/v1")
        self.assertEqual(unlocked.model, "gpt-4o-mini")
        self.assertEqual(unlocked.api_key, secret)
        self.assertTrue(unlocked.allow_remote)

    def test_wrong_pin_rejected(self) -> None:
        config = AIConnectionConfig(
            provider_preset="lm_studio",
            base_url="http://127.0.0.1:1234/v1",
            model="qwen2.5-coder",
        )
        self.vault.save(config, "1234")
        with self.assertRaises(PinError):
            self.vault.unlock("9999")

    def test_tampered_ciphertext_rejected(self) -> None:
        config = AIConnectionConfig(
            provider_preset="ollama",
            base_url="http://127.0.0.1:11434/v1",
            model="llama3.2",
        )
        self.vault.save(config, "2468")
        payload = json.loads(self.vault_path.read_text(encoding="utf-8"))
        payload["ciphertext"] = "AAAA" + payload["ciphertext"][4:]
        self.vault_path.write_text(json.dumps(payload), encoding="utf-8")

        with self.assertRaises(PinError):
            self.vault.unlock("2468")

    def test_change_pin_and_reset(self) -> None:
        config = AIConnectionConfig(
            provider_preset="lm_studio",
            base_url="http://127.0.0.1:1234/v1",
            model="local-model",
        )
        self.vault.save(config, "1111")
        self.vault.change_pin("1111", "2222")

        with self.assertRaises(PinError):
            self.vault.unlock("1111")
        self.assertEqual(self.vault.unlock("2222").model, "local-model")

        self.vault.reset()
        self.assertFalse(self.vault.exists())

    def test_config_validation_rules(self) -> None:
        with self.assertRaises(ConfigValidationError):
            AIConnectionConfig(
                provider_preset="openai",
                base_url="https://api.openai.com/v1",
                model="gpt-4o",
                api_key="",
                allow_remote=True,
            ).validate()

        with self.assertRaises(ConfigValidationError):
            AIConnectionConfig(
                provider_preset="custom",
                base_url="https://example.com/v1",
                model="some-model",
                allow_remote=False,
            ).validate()

        valid_local = AIConnectionConfig(
            provider_preset="lm_studio",
            base_url="http://127.0.0.1:1234/v1/",
            model="qwen2.5",
        ).validate()
        self.assertEqual(valid_local.base_url, "http://127.0.0.1:1234/v1")
        self.assertTrue(valid_local.is_local)

    def test_deepseek_preset_and_validation(self) -> None:
        preset = PROVIDER_PRESETS["deepseek"]
        self.assertEqual(preset["base_url"], "https://api.deepseek.com/v1")
        self.assertTrue(preset["allow_remote"])
        self.assertTrue(preset["key_required"])

        with self.assertRaises(ConfigValidationError):
            AIConnectionConfig(
                provider_preset="deepseek",
                base_url=str(preset["base_url"]),
                model="deepseek-chat",
                api_key="",
                allow_remote=bool(preset["allow_remote"]),
            ).validate()

        valid_deepseek = AIConnectionConfig(
            provider_preset="deepseek",
            base_url=str(preset["base_url"]),
            model="deepseek-chat",
            api_key="  sk-deepseek-test  ",
            allow_remote=bool(preset["allow_remote"]),
        ).validate()
        self.assertEqual(valid_deepseek.api_key, "sk-deepseek-test")
        self.assertTrue(valid_deepseek.allow_remote)

        self.vault.save(valid_deepseek, "1357")
        unlocked = self.vault.unlock("1357")
        self.assertEqual(unlocked.provider_preset, "deepseek")
        self.assertEqual(unlocked.base_url, "https://api.deepseek.com/v1")
        self.assertEqual(unlocked.api_key, "sk-deepseek-test")

    def test_provider_presets_include_deepseek_and_claude(self) -> None:
        self.assertEqual(
            list(PROVIDER_PRESETS.keys()),
            ["lm_studio", "ollama", "deepseek", "openai", "claude", "custom"],
        )
        for preset_key, expected_url, model_name in (
            ("deepseek", "https://api.deepseek.com/v1", "deepseek-flash"),
            ("claude", "https://api.anthropic.com/v1", "claude-sonnet-5-5"),
        ):
            with self.assertRaises(ConfigValidationError):
                AIConnectionConfig(
                    provider_preset=preset_key,
                    base_url=expected_url,
                    model=model_name,
                    api_key="",
                    allow_remote=True,
                ).validate()
            validated = AIConnectionConfig(
                provider_preset=preset_key,
                base_url=expected_url,
                model=model_name,
                api_key="sk-test-key",
                allow_remote=True,
            ).validate()
            self.assertEqual(validated.base_url, expected_url)

    def test_v2_uses_os_credential_protection_on_windows(self) -> None:
        if os.name != "nt":
            self.skipTest("Windows DPAPI test")
        config = AIConnectionConfig(
            provider_preset="deepseek",
            base_url="https://api.deepseek.com/v1",
            model="deepseek-flash",
            api_key="sk-dpapi-secret",
            allow_remote=True,
        )
        self.vault.save(config, "4321")
        payload = json.loads(self.vault_path.read_text(encoding="utf-8"))
        self.assertEqual(payload["version"], VAULT_VERSION)
        self.assertEqual(payload["protection"], "win_dpapi")
        self.assertEqual(self.vault.unlock("4321").api_key, "sk-dpapi-secret")
        with self.assertRaises(PinError):
            self.vault.unlock("0000")

    def test_v2_macos_keychain_protection_blocks_offline_bruteforce(self) -> None:
        keychain: dict[str, bytes] = {}

        def fake_set(account: str, secret: bytes) -> None:
            keychain[account] = secret

        def fake_get(account: str) -> bytes:
            if account not in keychain:
                raise OSError("missing")
            return keychain[account]

        def fake_delete(account: str) -> None:
            keychain.pop(account, None)

        config = AIConnectionConfig(
            provider_preset="openai",
            base_url="https://api.openai.com/v1",
            model="gpt-4o-mini",
            api_key="sk-keychain-secret",
            allow_remote=True,
        )
        with patch.object(auth_store, "_is_windows", return_value=False), patch.object(
            auth_store.sys, "platform", "darwin"
        ), patch.object(auth_store, "_macos_keychain_set", side_effect=fake_set), patch.object(
            auth_store, "_macos_keychain_get", side_effect=fake_get
        ), patch.object(auth_store, "_macos_keychain_delete", side_effect=fake_delete):
            self.vault.save(config, "5678")
            payload = json.loads(self.vault_path.read_text(encoding="utf-8"))
            self.assertEqual(payload["version"], VAULT_VERSION)
            self.assertEqual(payload["protection"], "macos_keychain")
            self.assertEqual(self.vault.unlock("5678").api_key, "sk-keychain-secret")

            # Without the Keychain device secret, even the right PIN cannot unlock.
            keychain.clear()
            with self.assertRaises(PinError):
                self.vault.unlock("5678")

    def test_legacy_v1_vault_remains_unlockable_and_upgrades_on_change_pin(self) -> None:
        config = AIConnectionConfig(
            provider_preset="lm_studio",
            base_url="http://127.0.0.1:1234/v1",
            model="legacy-model",
        ).validate()
        plaintext = json.dumps(
            {
                "provider_preset": config.provider_preset,
                "base_url": config.base_url,
                "model": config.model,
                "api_key": "",
                "allow_remote": False,
                "allow_lan_http": False,
            },
            sort_keys=True,
        ).encode("utf-8")
        salt = b"0123456789abcdef"
        nonce = b"fedcba9876543210"
        enc_key, mac_key = auth_store._derive_keys("1234", salt)
        ciphertext = auth_store._xor_bytes(plaintext, auth_store._keystream(enc_key, nonce, len(plaintext)))
        mac = hmac.new(mac_key, b"v1" + salt + nonce + ciphertext, hashlib.sha256).digest()
        envelope = {
            "version": LEGACY_VAULT_VERSION,
            "kdf": "pbkdf2_hmac_sha256",
            "iterations": auth_store.PBKDF2_ITERATIONS,
            "salt": base64.b64encode(salt).decode("ascii"),
            "nonce": base64.b64encode(nonce).decode("ascii"),
            "ciphertext": base64.b64encode(ciphertext).decode("ascii"),
            "mac": base64.b64encode(mac).decode("ascii"),
            "meta": {"preset_label": config.preset_label, "host": "127.0.0.1:1234", "model": "legacy-model"},
        }
        self.vault_path.write_text(json.dumps(envelope), encoding="utf-8")
        self.assertTrue(self.vault.exists())
        self.assertEqual(self.vault.unlock("1234").model, "legacy-model")

    def test_default_vault_path_platform_fallbacks(self) -> None:
        with tempfile.TemporaryDirectory() as home_dir:
            home = Path(home_dir)
            with patch.dict(os.environ, {}, clear=False), patch.object(Path, "home", return_value=home):
                os.environ.pop("SONATOOLS_PREFS_DIR", None)
                os.environ.pop("MAYA_APP_DIR", None)
                with patch.object(auth_store.sys, "platform", "darwin"), patch.object(auth_store, "_is_windows", return_value=False):
                    mac_path = default_vault_path()
                    self.assertEqual(
                        mac_path,
                        home / "Library" / "Preferences" / "Autodesk" / "maya" / "SonaTools" / "prefs" / "maya_agent_vault.json",
                    )
                with patch.object(auth_store.sys, "platform", "win32"), patch.object(auth_store, "_is_windows", return_value=True):
                    (home / "Documents" / "maya").mkdir(parents=True)
                    win_path = default_vault_path()
                    self.assertEqual(
                        win_path,
                        home / "Documents" / "maya" / "SonaTools" / "prefs" / "maya_agent_vault.json",
                    )


if __name__ == "__main__":
    unittest.main()
