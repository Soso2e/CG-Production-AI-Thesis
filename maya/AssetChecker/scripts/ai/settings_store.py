# -*- coding: utf-8 -*-
"""Non-secret AI provider settings persisted with Maya optionVar."""

from __future__ import annotations

import json
import os
import hashlib
import hmac
import secrets
import ctypes
from ctypes.util import find_library
from typing import Any
from urllib.parse import urlparse

SETTINGS_OPTION_VAR = "SonaTools_AssetChecker_AI_Settings_v1"
KEYCHAIN_SERVICE = "SonaTools.AssetChecker.DeepSeek"
PIN_HASH_ITERATIONS = 200_000
LOCAL_PROVIDER = "local"
DEEPSEEK_PROVIDER = "deepseek"
COLLECTOR_MODE_STRICT = "strict"
COLLECTOR_MODE_EXTENDED = "extended"
DEFAULT_SETTINGS = {
    "provider": LOCAL_PROVIDER,
    "local_base_url": "http://127.0.0.1:1234/v1",
    "local_model": "",
    "local_reasoning": "auto",
    "deepseek_base_url": "https://api.deepseek.com/v1",
    "deepseek_model": "",
    "timeout_seconds": 90.0,
    "remote_acknowledged": False,
    "trace_logging_enabled": False,
    "collector_access_mode": COLLECTOR_MODE_STRICT,
    "deepseek_keychain_enabled": False,
    "deepseek_pin_salt": "",
    "deepseek_pin_hash": "",
}


class KeychainError(RuntimeError):
    """Raised when the macOS Keychain cannot save or retrieve a credential."""


def _validate_pin(pin: str) -> str:
    value = str(pin or "").strip()
    if len(value) != 4 or not (value.isascii() and value.isdigit()):
        raise ValueError("Passは半角数字4桁で設定してください。")
    return value


def _pin_digest(pin: str, salt: str) -> str:
    return hashlib.pbkdf2_hmac(
        "sha256", _validate_pin(pin).encode("utf-8"), salt.encode("ascii"), PIN_HASH_ITERATIONS
    ).hex()


def _keychain_account() -> str:
    return os.environ.get("USER") or os.environ.get("USERNAME") or "maya-user"


def save_keychain_api_key(api_key: str) -> None:
    if os.sys.platform != "darwin":
        raise KeychainError("DeepSeek API Keyの保存はmacOSのKeychainでのみ利用できます。")
    value = str(api_key or "").strip()
    if not value:
        raise ValueError("API Keyを入力してください。")
    security = _security_framework()
    service = KEYCHAIN_SERVICE.encode("utf-8")
    account = _keychain_account().encode("utf-8")
    password = value.encode("utf-8")
    password_length = ctypes.c_uint32()
    password_pointer = ctypes.c_void_p()
    item = ctypes.c_void_p()
    status = security.SecKeychainFindGenericPassword(
        None, len(service), service, len(account), account,
        ctypes.byref(password_length), ctypes.byref(password_pointer), ctypes.byref(item)
    )
    if status == 0:
        status = security.SecKeychainItemModifyAttributesAndData(
            item, None, len(password), password
        )
        _release_keychain_item(security, item)
        security.SecKeychainItemFreeContent(None, password_pointer)
    else:
        status = security.SecKeychainAddGenericPassword(
            None, len(service), service, len(account), account,
            len(password), password, ctypes.byref(item)
        )
        _release_keychain_item(security, item)
    if status != 0:
        raise KeychainError("macOS KeychainへAPI Keyを保存できませんでした。")


def load_keychain_api_key() -> str:
    if os.sys.platform != "darwin":
        raise KeychainError("DeepSeek API Keyの読み出しはmacOSのKeychainでのみ利用できます。")
    security = _security_framework()
    service = KEYCHAIN_SERVICE.encode("utf-8")
    account = _keychain_account().encode("utf-8")
    password_length = ctypes.c_uint32()
    password_pointer = ctypes.c_void_p()
    item = ctypes.c_void_p()
    status = security.SecKeychainFindGenericPassword(
        None, len(service), service, len(account), account,
        ctypes.byref(password_length), ctypes.byref(password_pointer), ctypes.byref(item)
    )
    if status != 0 or not password_pointer.value:
        raise KeychainError("保存済みのDeepSeek API Keyが見つかりません。")
    try:
        return ctypes.string_at(password_pointer, password_length.value).decode("utf-8").strip()
    finally:
        security.SecKeychainItemFreeContent(None, password_pointer)
        _release_keychain_item(security, item)


def delete_keychain_api_key() -> None:
    if os.sys.platform != "darwin":
        return
    security = _security_framework()
    service = KEYCHAIN_SERVICE.encode("utf-8")
    account = _keychain_account().encode("utf-8")
    item = ctypes.c_void_p()
    status = security.SecKeychainFindGenericPassword(
        None, len(service), service, len(account), account,
        None, None, ctypes.byref(item)
    )
    if status == 0 and item.value:
        status = security.SecKeychainItemDelete(item)
        _release_keychain_item(security, item)
        if status != 0:
            raise KeychainError("macOS KeychainからAPI Keyを削除できませんでした。")


def _security_framework() -> Any:
    library = find_library("Security") or "/System/Library/Frameworks/Security.framework/Security"
    try:
        security = ctypes.CDLL(library)
    except OSError as error:
        raise KeychainError("macOS Security frameworkを読み込めませんでした。") from error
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


def _release_keychain_item(security: Any, item: Any) -> None:
    if item and item.value:
        core_foundation = ctypes.CDLL(
            find_library("CoreFoundation") or "/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation"
        )
        core_foundation.CFRelease.argtypes = [ctypes.c_void_p]
        core_foundation.CFRelease(item)


def configure_keychain_credential(cmds_module: Any, api_key: str, pin: str) -> dict[str, Any]:
    """Save the key in Keychain and only the PIN verifier in optionVar."""
    normalized_pin = _validate_pin(pin)
    save_keychain_api_key(api_key)
    salt = secrets.token_hex(16)
    settings = load_settings(cmds_module)
    settings.update({
        "deepseek_keychain_enabled": True,
        "deepseek_pin_salt": salt,
        "deepseek_pin_hash": _pin_digest(normalized_pin, salt),
    })
    return save_settings(cmds_module, settings)


def unlock_keychain_credential(settings: dict[str, Any], pin: str) -> str:
    normalized_pin = _validate_pin(pin)
    salt = str(settings.get("deepseek_pin_salt", ""))
    expected = str(settings.get("deepseek_pin_hash", ""))
    if not salt or not expected or not hmac.compare_digest(_pin_digest(normalized_pin, salt), expected):
        raise ValueError("Passが正しくありません。")
    return load_keychain_api_key()


def normalize_base_url(value: str) -> str:
    raw = str(value or "").strip().rstrip("/")
    if not raw:
        raise ValueError("Base URLを入力してください。")
    if not raw.startswith(("http://", "https://")):
        raw = "http://" + raw
    parsed = urlparse(raw)
    if not parsed.hostname:
        raise ValueError("Base URLが正しくありません。")
    if not parsed.path or parsed.path == "/":
        raw += "/v1"
    return raw.rstrip("/")


def normalize_settings(settings: dict[str, Any] | None) -> dict[str, Any]:
    source = dict(settings or {})
    result = dict(DEFAULT_SETTINGS)
    provider = str(source.get("provider", result["provider"])).strip().lower()
    result["provider"] = provider if provider in {LOCAL_PROVIDER, DEEPSEEK_PROVIDER} else LOCAL_PROVIDER
    for key in ("local_base_url", "deepseek_base_url"):
        try:
            result[key] = normalize_base_url(str(source.get(key, result[key])))
        except ValueError:
            result[key] = DEFAULT_SETTINGS[key]
    result["local_model"] = str(source.get("local_model", "") or "").strip()
    reasoning = source.get("local_reasoning", "auto")
    result["local_reasoning"] = reasoning if reasoning in ("auto", "off", "on", "low", "medium", "high") else "auto"
    result["deepseek_model"] = str(source.get("deepseek_model", "") or "").strip()
    try:
        timeout = float(source.get("timeout_seconds", result["timeout_seconds"]))
    except (TypeError, ValueError):
        timeout = float(DEFAULT_SETTINGS["timeout_seconds"])
    result["timeout_seconds"] = max(1.0, min(600.0, timeout))
    result["remote_acknowledged"] = bool(source.get("remote_acknowledged", result["remote_acknowledged"]))
    result["trace_logging_enabled"] = bool(source.get("trace_logging_enabled", False))
    mode = str(source.get("collector_access_mode", COLLECTOR_MODE_STRICT)).strip().lower()
    result["collector_access_mode"] = mode if mode in {COLLECTOR_MODE_STRICT, COLLECTOR_MODE_EXTENDED} else COLLECTOR_MODE_STRICT
    result["deepseek_keychain_enabled"] = bool(source.get("deepseek_keychain_enabled", False))
    result["deepseek_pin_salt"] = str(source.get("deepseek_pin_salt", "") or "")
    result["deepseek_pin_hash"] = str(source.get("deepseek_pin_hash", "") or "")
    return result


def load_settings(cmds_module: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {}
    try:
        if cmds_module.optionVar(exists=SETTINGS_OPTION_VAR):
            raw = cmds_module.optionVar(query=SETTINGS_OPTION_VAR)
            parsed = json.loads(raw) if raw else {}
            if isinstance(parsed, dict):
                payload = parsed
    except (RuntimeError, TypeError, ValueError):
        payload = {}
    return normalize_settings(payload)


def save_settings(cmds_module: Any, settings: dict[str, Any]) -> dict[str, Any]:
    normalized = normalize_settings(settings)
    cmds_module.optionVar(
        stringValue=(SETTINGS_OPTION_VAR, json.dumps(normalized, ensure_ascii=False, sort_keys=True))
    )
    return normalized


def reset_settings(cmds_module: Any) -> dict[str, Any]:
    try:
        delete_keychain_api_key()
    except KeychainError:
        pass
    try:
        if cmds_module.optionVar(exists=SETTINGS_OPTION_VAR):
            cmds_module.optionVar(remove=SETTINGS_OPTION_VAR)
    except RuntimeError:
        pass
    return dict(DEFAULT_SETTINGS)


def runtime_settings(settings: dict[str, Any], *, session_api_key: str = "") -> dict[str, Any]:
    normalized = normalize_settings(settings)
    provider = normalized["provider"]
    if provider == DEEPSEEK_PROVIDER:
        if not normalized["remote_acknowledged"]:
            raise ValueError("DeepSeekへの外部送信に同意してください。")
        api_key = session_api_key.strip() or os.environ.get("DEEPSEEK_API_KEY", "").strip()
        if not api_key:
            raise ValueError("DeepSeek API Keyを入力するか、DEEPSEEK_API_KEYを設定してください。")
        return {
            "provider": provider,
            "base_url": normalized["deepseek_base_url"],
            "model": normalized["deepseek_model"],
            "timeout_seconds": normalized["timeout_seconds"],
            "api_key": api_key,
            "trace_logging_enabled": normalized["trace_logging_enabled"],
            "collector_access_mode": normalized["collector_access_mode"],
        }
    return {
        "provider": provider,
        "base_url": normalized["local_base_url"],
        "model": normalized["local_model"],
        "reasoning": normalized["local_reasoning"],
        "timeout_seconds": normalized["timeout_seconds"],
        "api_key": os.environ.get("ASSET_CHECKER_LOCAL_API_KEY", "") or "local",
        "trace_logging_enabled": normalized["trace_logging_enabled"],
        "collector_access_mode": normalized["collector_access_mode"],
    }
