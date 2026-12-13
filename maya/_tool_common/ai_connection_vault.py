# -*- coding: utf-8 -*-
"""Shared encrypted AI connection config and 4-digit passcode vault.

Compatible with MayaAgent's vault format so credentials saved with a 4-digit
passcode in one SonaTools AI tool can be unlocked from another.

Author: Sona
"""
from __future__ import annotations

import base64
import ctypes
from ctypes.util import find_library
from dataclasses import asdict, dataclass
import hashlib
import hmac
import ipaddress
import json
import os
from pathlib import Path
import secrets
import sys
import tempfile
from typing import Any, Dict, Optional
from urllib.parse import urlsplit

PBKDF2_ITERATIONS = 200_000
VAULT_VERSION = 2
LEGACY_VAULT_VERSION = 1
KEYCHAIN_SERVICE = "SonaTools.MayaAgent.VaultKey"
LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})


class PinError(ValueError):
    """Raised when a 4-digit passcode is invalid or fails verification."""


class ConfigValidationError(ValueError):
    """Raised when an AI connection configuration is invalid."""


PROVIDER_PRESETS: Dict[str, Dict[str, Any]] = {
    "lm_studio": {
        "label": "LM Studio (ローカルAI)",
        "base_url": "http://127.0.0.1:1234/v1",
        "allow_remote": False,
        "allow_lan_http": False,
        "key_required": False,
        "url_visible": False,
        "key_visible": False,
        "network_options_visible": False,
        "model_placeholder": "例: qwen2.5-coder (モデル取得で選択)",
        "key_placeholder": "",
        "default_models": (),
    },
    "ollama": {
        "label": "Ollama (ローカルAI)",
        "base_url": "http://127.0.0.1:11434/v1",
        "allow_remote": False,
        "allow_lan_http": False,
        "key_required": False,
        "url_visible": False,
        "key_visible": False,
        "network_options_visible": False,
        "model_placeholder": "例: qwen2.5-coder (モデル取得で選択)",
        "key_placeholder": "",
        "default_models": (),
    },
    "deepseek": {
        "label": "DeepSeek API",
        "base_url": "https://api.deepseek.com/v1",
        "allow_remote": True,
        "allow_lan_http": False,
        "key_required": True,
        "url_visible": False,
        "key_visible": True,
        "network_options_visible": False,
        "model_placeholder": "例: deepseek-v4-flash / deepseek-flash",
        "key_placeholder": "必須: DeepSeek API Key (sk-...)",
        "default_models": ("deepseek-v4-flash", "deepseek-flash", "deepseek-v4-pro"),
    },
    "openai": {
        "label": "OpenAI API",
        "base_url": "https://api.openai.com/v1",
        "allow_remote": True,
        "allow_lan_http": False,
        "key_required": True,
        "url_visible": False,
        "key_visible": True,
        "network_options_visible": False,
        "model_placeholder": "例: gpt-6.2-sol / gpt-6.2-astra",
        "key_placeholder": "必須: OpenAI API Key (sk-...)",
        "default_models": ("gpt-6.2-sol", "gpt-6.2-astra", "gpt-6.1-terra", "gpt-6-luna"),
    },
    "claude": {
        "label": "Claude API (Anthropic)",
        "base_url": "https://api.anthropic.com/v1",
        "allow_remote": True,
        "allow_lan_http": False,
        "key_required": True,
        "url_visible": False,
        "key_visible": True,
        "network_options_visible": False,
        "model_placeholder": "例: claude-sonnet-5-5 / claude-opus-5-5",
        "key_placeholder": "必須: Anthropic API Key (sk-ant-...)",
        "default_models": (
            "claude-sonnet-5-5",
            "claude-opus-5-5",
            "claude-haiku-5-5",
            "claude-fable-5-2",
        ),
    },
    "custom": {
        "label": "カスタム (OpenAI互換)",
        "base_url": "",
        "allow_remote": False,
        "allow_lan_http": False,
        "key_required": False,
        "url_visible": True,
        "key_visible": True,
        "network_options_visible": True,
        "model_placeholder": "例: qwen2.5-coder / gpt-4o-mini",
        "key_placeholder": "ローカルAIの場合は空欄可",
        "default_models": (),
    },
}


def is_local_host(hostname: str) -> bool:
    """Return True when the hostname points to the local loopback interface.

    Args:
        hostname: Parsed URL hostname.

    Returns:
        True if the host is localhost or a loopback IP address.
    """
    host = (hostname or "").strip().lower()
    if host in LOCAL_HOSTS:
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def is_private_lan_host(hostname: str) -> bool:
    """Return True when the hostname is a private LAN IP address.

    Args:
        hostname: Parsed URL hostname.

    Returns:
        True if the host is a private, non-loopback IP address.
    """
    try:
        address = ipaddress.ip_address((hostname or "").strip())
    except ValueError:
        return False
    return address.is_private and not address.is_loopback


def validate_endpoint_url(
    base_url: str,
    *,
    allow_remote: bool = False,
    allow_lan_http: bool = False,
) -> str:
    """Validate and normalize an OpenAI-compatible API base URL.

    Args:
        base_url: Raw endpoint URL string.
        allow_remote: Whether non-localhost destinations are permitted.
        allow_lan_http: Whether plaintext HTTP to private LAN hosts is permitted.

    Returns:
        Normalized URL without trailing slash.

    Raises:
        ConfigValidationError: If the URL is malformed or violates transport policy.
    """
    raw = (base_url or "").strip().rstrip("/")
    if not raw:
        raise ConfigValidationError("API Base URLを入力してください。")
    parsed = urlsplit(raw)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ConfigValidationError("API Base URLは http:// または https:// で正しく入力してください。")

    host = parsed.hostname.lower()
    local = is_local_host(host)
    if not local and not allow_remote:
        raise ConfigValidationError(
            "外部API・LANサーバーへの送信には送信許可のチェックが必要です。"
        )
    if parsed.scheme == "http" and not local:
        if not (allow_lan_http and is_private_lan_host(host)):
            raise ConfigValidationError(
                "外部サーバーとの通信は https:// を使用してください（LAN上のHTTPは明示許可が必要です）。"
            )
    return raw


@dataclass(frozen=True)
class AIConnectionConfig:
    """Validated AI endpoint configuration unlocked for the active session."""

    provider_preset: str
    base_url: str
    model: str
    api_key: str = ""
    allow_remote: bool = False
    allow_lan_http: bool = False

    @property
    def is_local(self) -> bool:
        """Return True when the configured host is a local loopback address."""
        parsed = urlsplit(self.base_url.strip())
        return is_local_host(parsed.hostname or "")

    @property
    def preset_label(self) -> str:
        """Return the human-readable provider preset name."""
        preset = PROVIDER_PRESETS.get(self.provider_preset)
        if preset:
            return str(preset["label"])
        return "カスタム"

    @property
    def display_label(self) -> str:
        """Return a concise label showing provider and model for UI badges."""
        short_name = self.preset_label.split(" (", 1)[0]
        model_name = self.model.strip() or "未設定"
        return f"{short_name} / {model_name}"

    def validate(self, *, require_model: bool = True) -> "AIConnectionConfig":
        """Validate URL, model, network flags, and required API key.

        Args:
            require_model: When True, require a non-empty model identifier.

        Returns:
            Normalized AIConnectionConfig instance.

        Raises:
            ConfigValidationError: If any connection setting is invalid.
        """
        preset_key = self.provider_preset if self.provider_preset in PROVIDER_PRESETS else "custom"
        base_url = validate_endpoint_url(
            self.base_url,
            allow_remote=bool(self.allow_remote),
            allow_lan_http=bool(self.allow_lan_http),
        )
        model = self.model.strip()
        api_key = self.api_key.strip()
        preset_info = PROVIDER_PRESETS[preset_key]

        if require_model and not model:
            raise ConfigValidationError("モデルIDを入力または取得して選択してください。")
        if preset_info.get("key_required") and not self.is_local and not api_key:
            raise ConfigValidationError(f"{preset_info['label']} にはAPI Keyの入力が必要です。")

        return AIConnectionConfig(
            provider_preset=preset_key,
            base_url=base_url,
            model=model,
            api_key=api_key,
            allow_remote=bool(self.allow_remote),
            allow_lan_http=bool(self.allow_lan_http),
        )


def validate_pin(pin: str) -> str:
    """Validate that a passcode consists of exactly 4 ASCII digits.

    Args:
        pin: Candidate passcode string.

    Returns:
        Validated 4-digit passcode string.

    Raises:
        PinError: If the passcode is not exactly 4 ASCII digits.
    """
    if not isinstance(pin, str) or len(pin) != 4 or not (pin.isascii() and pin.isdigit()):
        raise PinError("パスコードは半角数字4桁で入力してください。")
    return pin


def _is_windows() -> bool:
    """Return True when running on Windows."""
    return os.name == "nt"


def default_vault_path() -> Path:
    """Determine the shared persistent storage path for the encrypted vault file.

    Shares the same path as MayaAgent so credentials unlocked by 4-digit PIN
    work consistently across SonaTools AI tools.

    Returns:
        Path to maya_agent_vault.json inside SonaTools preferences.
    """
    override = os.environ.get("SONATOOLS_PREFS_DIR")
    if override:
        return Path(override) / "maya_agent_vault.json"
    maya_app_dir = os.environ.get("MAYA_APP_DIR")
    if maya_app_dir:
        return Path(maya_app_dir) / "SonaTools" / "prefs" / "maya_agent_vault.json"

    legacy = Path.home() / "maya" / "SonaTools" / "prefs" / "maya_agent_vault.json"
    if sys.platform == "darwin":
        preferred = (
            Path.home()
            / "Library"
            / "Preferences"
            / "Autodesk"
            / "maya"
            / "SonaTools"
            / "prefs"
            / "maya_agent_vault.json"
        )
        if preferred.is_file() or not legacy.is_file():
            return preferred
        return legacy
    if _is_windows():
        docs_maya = Path.home() / "Documents" / "maya"
        preferred = docs_maya / "SonaTools" / "prefs" / "maya_agent_vault.json"
        if preferred.is_file() or (docs_maya.is_dir() and not legacy.is_file()):
            return preferred
        return legacy
    return legacy


def _derive_keys(pin: str, salt: bytes, device_secret: bytes = b"") -> tuple[bytes, bytes]:
    material = pin.encode("utf-8") + device_secret
    derived = hashlib.pbkdf2_hmac("sha256", material, salt, PBKDF2_ITERATIONS, dklen=64)
    return derived[:32], derived[32:]


def _keystream(enc_key: bytes, nonce: bytes, length: int) -> bytes:
    chunks = []
    counter = 0
    generated = 0
    while generated < length:
        block = hashlib.sha256(enc_key + nonce + counter.to_bytes(4, "big")).digest()
        chunks.append(block)
        generated += len(block)
        counter += 1
    return b"".join(chunks)[:length]


def _xor_bytes(data: bytes, mask: bytes) -> bytes:
    return bytes(a ^ b for a, b in zip(data, mask))


class _DATA_BLOB(ctypes.Structure):
    _fields_ = [("cbData", ctypes.c_uint32), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _make_blob(data: bytes) -> tuple[_DATA_BLOB, Any]:
    buf = ctypes.create_string_buffer(data, len(data))
    return _DATA_BLOB(len(data), buf), buf


def _win_dpapi_protect(plaintext: bytes, entropy: bytes) -> bytes:
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    in_blob, _in_buf = _make_blob(plaintext)
    ent_blob, _ent_buf = _make_blob(entropy)
    out_blob = _DATA_BLOB()
    ok = crypt32.CryptProtectData(
        ctypes.byref(in_blob),
        "MayaAgentVault",
        ctypes.byref(ent_blob),
        None,
        None,
        0x1,
        ctypes.byref(out_blob),
    )
    if not ok:
        raise OSError("Windows DPAPI CryptProtectData failed")
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        kernel32.LocalFree(out_blob.pbData)


def _win_dpapi_unprotect(ciphertext: bytes, entropy: bytes) -> bytes:
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    in_blob, _in_buf = _make_blob(ciphertext)
    ent_blob, _ent_buf = _make_blob(entropy)
    out_blob = _DATA_BLOB()
    ok = crypt32.CryptUnprotectData(
        ctypes.byref(in_blob),
        None,
        ctypes.byref(ent_blob),
        None,
        None,
        0x1,
        ctypes.byref(out_blob),
    )
    if not ok:
        raise OSError("Windows DPAPI CryptUnprotectData failed")
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        kernel32.LocalFree(out_blob.pbData)


def _macos_security_framework() -> Any:
    library = find_library("Security") or "/System/Library/Frameworks/Security.framework/Security"
    security = ctypes.CDLL(library)
    security.SecKeychainFindGenericPassword.argtypes = [
        ctypes.c_void_p, ctypes.c_uint32, ctypes.c_char_p, ctypes.c_uint32,
        ctypes.c_char_p, ctypes.POINTER(ctypes.c_uint32), ctypes.POINTER(ctypes.c_void_p),
        ctypes.POINTER(ctypes.c_void_p),
    ]
    security.SecKeychainAddGenericPassword.argtypes = [
        ctypes.c_void_p, ctypes.c_uint32, ctypes.c_char_p, ctypes.c_uint32,
        ctypes.c_char_p, ctypes.c_uint32, ctypes.c_char_p, ctypes.POINTER(ctypes.c_void_p),
    ]
    security.SecKeychainItemModifyAttributesAndData.argtypes = [
        ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_void_p,
    ]
    security.SecKeychainItemFreeContent.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    security.SecKeychainItemDelete.argtypes = [ctypes.c_void_p]
    security.SecKeychainFindGenericPassword.restype = ctypes.c_int32
    security.SecKeychainAddGenericPassword.restype = ctypes.c_int32
    security.SecKeychainItemModifyAttributesAndData.restype = ctypes.c_int32
    security.SecKeychainItemFreeContent.restype = ctypes.c_int32
    security.SecKeychainItemDelete.restype = ctypes.c_int32
    return security


def _release_cf_item(item: Any) -> None:
    if item and item.value:
        cf = ctypes.CDLL(
            find_library("CoreFoundation")
            or "/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation"
        )
        cf.CFRelease.argtypes = [ctypes.c_void_p]
        cf.CFRelease(item)


def _macos_keychain_set(account: str, secret: bytes) -> None:
    security = _macos_security_framework()
    service = KEYCHAIN_SERVICE.encode("utf-8")
    acct = account.encode("utf-8")
    encoded = base64.b64encode(secret)
    pw_len = ctypes.c_uint32()
    pw_ptr = ctypes.c_void_p()
    item = ctypes.c_void_p()
    status = security.SecKeychainFindGenericPassword(
        None, len(service), service, len(acct), acct,
        ctypes.byref(pw_len), ctypes.byref(pw_ptr), ctypes.byref(item),
    )
    if status == 0:
        status = security.SecKeychainItemModifyAttributesAndData(item, None, len(encoded), encoded)
        _release_cf_item(item)
        security.SecKeychainItemFreeContent(None, pw_ptr)
    else:
        status = security.SecKeychainAddGenericPassword(
            None, len(service), service, len(acct), acct,
            len(encoded), encoded, ctypes.byref(item),
        )
        _release_cf_item(item)
    if status != 0:
        raise OSError(f"macOS Keychain write failed (status={status})")


def _macos_keychain_get(account: str) -> bytes:
    security = _macos_security_framework()
    service = KEYCHAIN_SERVICE.encode("utf-8")
    acct = account.encode("utf-8")
    pw_len = ctypes.c_uint32()
    pw_ptr = ctypes.c_void_p()
    item = ctypes.c_void_p()
    status = security.SecKeychainFindGenericPassword(
        None, len(service), service, len(acct), acct,
        ctypes.byref(pw_len), ctypes.byref(pw_ptr), ctypes.byref(item),
    )
    if status != 0 or not pw_ptr.value:
        raise OSError(f"macOS Keychain read failed (status={status})")
    try:
        raw = ctypes.string_at(pw_ptr, pw_len.value)
        return base64.b64decode(raw, validate=True)
    finally:
        security.SecKeychainItemFreeContent(None, pw_ptr)
        _release_cf_item(item)


def _macos_keychain_delete(account: str) -> None:
    try:
        security = _macos_security_framework()
    except OSError:
        return
    service = KEYCHAIN_SERVICE.encode("utf-8")
    acct = account.encode("utf-8")
    item = ctypes.c_void_p()
    status = security.SecKeychainFindGenericPassword(
        None, len(service), service, len(acct), acct,
        None, None, ctypes.byref(item),
    )
    if status == 0 and item.value:
        security.SecKeychainItemDelete(item)
        _release_cf_item(item)


class PinVault:
    """OS-credential-backed 4-digit PIN vault shared across SonaTools AI tools."""

    def __init__(self, path: Optional[Path | str] = None) -> None:
        """Initialize a vault bound to a local file path.

        Args:
            path: Optional custom path for the vault JSON file.
        """
        self.path = Path(path) if path is not None else default_vault_path()

    def _keychain_account(self) -> str:
        user = os.environ.get("USER") or os.environ.get("USERNAME") or "maya-user"
        path_hash = hashlib.sha256(str(self.path.resolve()).encode("utf-8")).hexdigest()[:16]
        return f"{user}:{path_hash}"

    def exists(self) -> bool:
        """Return True if a readable vault file already exists.

        Returns:
            Whether the vault JSON file exists and appears populated.
        """
        if not self.path.is_file():
            return False
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError):
            return False
        return (
            isinstance(payload, dict)
            and payload.get("version") in (LEGACY_VAULT_VERSION, VAULT_VERSION)
            and "ciphertext" in payload
        )

    def summary(self) -> Dict[str, str]:
        """Return non-sensitive metadata describing the saved connection.

        Returns:
            Dictionary containing preset_label, host, and model.
        """
        if not self.path.is_file():
            return {}
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError):
            return {}
        meta = payload.get("meta")
        if not isinstance(meta, dict):
            return {}
        return {
            "preset_label": str(meta.get("preset_label", "")),
            "host": str(meta.get("host", "")),
            "model": str(meta.get("model", "")),
        }

    def save(self, config: AIConnectionConfig, pin: str) -> Path:
        """Validate, encrypt, and atomically persist an AI configuration.

        Args:
            config: AI connection configuration to store.
            pin: 4-digit passcode used together with OS credential protection.

        Returns:
            Path to the written vault file.

        Raises:
            ConfigValidationError: If config validation fails.
            PinError: If the PIN is not 4 digits.
        """
        normalized = config.validate(require_model=False)
        valid_pin = validate_pin(pin)

        plaintext = json.dumps(asdict(normalized), ensure_ascii=False, sort_keys=True).encode("utf-8")
        salt = secrets.token_bytes(16)
        nonce = secrets.token_bytes(16)
        parsed_url = urlsplit(normalized.base_url)
        meta = {
            "preset_label": normalized.preset_label,
            "host": parsed_url.netloc or normalized.base_url,
            "model": normalized.model,
        }

        envelope = self._build_envelope(plaintext, valid_pin, salt, nonce, meta)
        self._atomic_write(envelope)
        return self.path

    def _build_envelope(
        self,
        plaintext: bytes,
        valid_pin: str,
        salt: bytes,
        nonce: bytes,
        meta: Dict[str, str],
    ) -> Dict[str, Any]:
        if _is_windows():
            try:
                enc_key, mac_key = _derive_keys(valid_pin, salt)
                ciphertext = _win_dpapi_protect(plaintext, enc_key + nonce)
                mac_input = b"v2:win_dpapi" + salt + nonce + ciphertext
                mac = hmac.new(mac_key, mac_input, hashlib.sha256).digest()
                return {
                    "version": VAULT_VERSION,
                    "protection": "win_dpapi",
                    "kdf": "pbkdf2_hmac_sha256",
                    "iterations": PBKDF2_ITERATIONS,
                    "salt": base64.b64encode(salt).decode("ascii"),
                    "nonce": base64.b64encode(nonce).decode("ascii"),
                    "ciphertext": base64.b64encode(ciphertext).decode("ascii"),
                    "mac": base64.b64encode(mac).decode("ascii"),
                    "meta": meta,
                }
            except OSError:
                pass
        elif sys.platform == "darwin":
            try:
                device_secret = secrets.token_bytes(32)
                account = self._keychain_account()
                _macos_keychain_set(account, device_secret)
                enc_key, mac_key = _derive_keys(valid_pin, salt, device_secret=device_secret)
                ciphertext = _xor_bytes(plaintext, _keystream(enc_key, nonce, len(plaintext)))
                mac_input = b"v2:macos_keychain" + salt + nonce + ciphertext
                mac = hmac.new(mac_key, mac_input, hashlib.sha256).digest()
                return {
                    "version": VAULT_VERSION,
                    "protection": "macos_keychain",
                    "keychain_account": account,
                    "kdf": "pbkdf2_hmac_sha256",
                    "iterations": PBKDF2_ITERATIONS,
                    "salt": base64.b64encode(salt).decode("ascii"),
                    "nonce": base64.b64encode(nonce).decode("ascii"),
                    "ciphertext": base64.b64encode(ciphertext).decode("ascii"),
                    "mac": base64.b64encode(mac).decode("ascii"),
                    "meta": meta,
                }
            except OSError:
                pass

        enc_key, mac_key = _derive_keys(valid_pin, salt)
        ciphertext = _xor_bytes(plaintext, _keystream(enc_key, nonce, len(plaintext)))
        mac_input = b"v1" + salt + nonce + ciphertext
        mac = hmac.new(mac_key, mac_input, hashlib.sha256).digest()
        return {
            "version": LEGACY_VAULT_VERSION,
            "protection": "pbkdf2_legacy",
            "kdf": "pbkdf2_hmac_sha256",
            "iterations": PBKDF2_ITERATIONS,
            "salt": base64.b64encode(salt).decode("ascii"),
            "nonce": base64.b64encode(nonce).decode("ascii"),
            "ciphertext": base64.b64encode(ciphertext).decode("ascii"),
            "mac": base64.b64encode(mac).decode("ascii"),
            "meta": meta,
        }

    def unlock(self, pin: str) -> AIConnectionConfig:
        """Verify the 4-digit passcode and decrypt the saved AI configuration.

        Args:
            pin: 4-digit passcode entered by the user.

        Returns:
            Decrypted and validated AIConnectionConfig.

        Raises:
            PinError: If the PIN is wrong, vault is missing, or data is tampered.
        """
        valid_pin = validate_pin(pin)
        if not self.path.is_file():
            raise PinError("保存された接続設定が見つかりません。")
        try:
            envelope = json.loads(self.path.read_text(encoding="utf-8"))
            salt = base64.b64decode(envelope["salt"], validate=True)
            nonce = base64.b64decode(envelope["nonce"], validate=True)
            ciphertext = base64.b64decode(envelope["ciphertext"], validate=True)
            expected_mac = base64.b64decode(envelope["mac"], validate=True)
        except Exception as exc:
            raise PinError("接続設定ファイルの形式が不正です。再設定してください。") from exc

        version = envelope.get("version")
        if version not in (LEGACY_VAULT_VERSION, VAULT_VERSION) or len(salt) != 16 or len(nonce) != 16:
            raise PinError("接続設定ファイルのバージョンが非対応です。再設定してください。")

        if version == VAULT_VERSION:
            protection = envelope.get("protection")
            if protection == "win_dpapi":
                if not _is_windows():
                    raise PinError("この接続設定はWindows専用形式で保護されています。再設定してください。")
                enc_key, mac_key = _derive_keys(valid_pin, salt)
                computed_mac = hmac.new(
                    mac_key, b"v2:win_dpapi" + salt + nonce + ciphertext, hashlib.sha256
                ).digest()
                if not hmac.compare_digest(computed_mac, expected_mac):
                    raise PinError("パスコードが正しくありません。")
                try:
                    plaintext = _win_dpapi_unprotect(ciphertext, enc_key + nonce)
                except OSError as exc:
                    raise PinError("OS資格情報ストアから接続設定を復号できませんでした。再設定してください。") from exc
            elif protection == "macos_keychain":
                if sys.platform != "darwin":
                    raise PinError("この接続設定はmacOS Keychainで保護されています。再設定してください。")
                account = str(envelope.get("keychain_account") or self._keychain_account())
                try:
                    device_secret = _macos_keychain_get(account)
                except OSError as exc:
                    raise PinError("macOS Keychainから保護キーを取得できませんでした。再設定してください。") from exc
                enc_key, mac_key = _derive_keys(valid_pin, salt, device_secret=device_secret)
                computed_mac = hmac.new(
                    mac_key, b"v2:macos_keychain" + salt + nonce + ciphertext, hashlib.sha256
                ).digest()
                if not hmac.compare_digest(computed_mac, expected_mac):
                    raise PinError("パスコードが正しくありません。")
                plaintext = _xor_bytes(ciphertext, _keystream(enc_key, nonce, len(ciphertext)))
            else:
                raise PinError("接続設定ファイルの保護形式が非対応です。再設定してください。")
        else:
            enc_key, mac_key = _derive_keys(valid_pin, salt)
            computed_mac = hmac.new(mac_key, b"v1" + salt + nonce + ciphertext, hashlib.sha256).digest()
            if not hmac.compare_digest(computed_mac, expected_mac):
                raise PinError("パスコードが正しくありません。")
            plaintext = _xor_bytes(ciphertext, _keystream(enc_key, nonce, len(ciphertext)))

        try:
            raw = json.loads(plaintext.decode("utf-8"))
            config = AIConnectionConfig(
                provider_preset=str(raw.get("provider_preset", "custom")),
                base_url=str(raw.get("base_url", "")),
                model=str(raw.get("model", "")),
                api_key=str(raw.get("api_key", "")),
                allow_remote=bool(raw.get("allow_remote", False)),
                allow_lan_http=bool(raw.get("allow_lan_http", False)),
            )
            return config.validate(require_model=False)
        except Exception as exc:
            raise PinError("復号後の設定が破損しています。再設定してください。") from exc

    def reset(self) -> None:
        """Delete the saved vault file and any associated OS Keychain secret."""
        if sys.platform == "darwin":
            account = self._keychain_account()
            if self.path.is_file():
                try:
                    payload = json.loads(self.path.read_text(encoding="utf-8"))
                    if isinstance(payload, dict) and payload.get("keychain_account"):
                        account = str(payload["keychain_account"])
                except (OSError, ValueError, TypeError):
                    pass
            _macos_keychain_delete(account)
        if self.path.exists():
            self.path.unlink()

    def _atomic_write(self, payload: Dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        serialized = json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True)
        fd, tmp_name = tempfile.mkstemp(prefix=".maya_agent_vault_", suffix=".tmp", dir=str(self.path.parent))
        tmp_path = Path(tmp_name)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(serialized)
            try:
                os.chmod(tmp_path, 0o600)
            except OSError:
                pass
            os.replace(tmp_path, self.path)
            try:
                os.chmod(self.path, 0o600)
            except OSError:
                pass
        except Exception:
            if tmp_path.exists():
                try:
                    tmp_path.unlink()
                except OSError:
                    pass
            raise
