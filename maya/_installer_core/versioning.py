"""Strict, dependency-free Semantic Version helpers."""
from __future__ import annotations

import re
from functools import total_ordering

_SEMVER = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:-([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?(?:\+[0-9A-Za-z.-]+)?$")


@total_ordering
class Version:
    def __init__(self, value: str):
        match = _SEMVER.fullmatch(str(value).strip())
        if not match:
            raise ValueError("Semantic Version形式ではありません: %r" % value)
        self.value = match.group(0)
        self.core = tuple(int(part) for part in match.group(1, 2, 3))
        self.pre = match.group(4)

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Version) and self.core == other.core and self.pre == other.pre

    def __lt__(self, other: object) -> bool:
        if not isinstance(other, Version):
            return NotImplemented
        if self.core != other.core:
            return self.core < other.core
        if self.pre is None or other.pre is None:
            return self.pre is not None and other.pre is None
        for left, right in zip(self.pre.split("."), other.pre.split(".")):
            if left == right:
                continue
            if left.isdigit() and right.isdigit():
                return int(left) < int(right)
            if left.isdigit() != right.isdigit():
                return left.isdigit()
            return left < right
        return len(self.pre.split(".")) < len(other.pre.split("."))


def is_newer(candidate: str, installed: str) -> bool:
    """Return True if candidate SemVer is strictly newer than installed.

    Args:
        candidate: Candidate version string in SemVer format.
        installed: Currently installed version string in SemVer format.

    Returns:
        True when candidate is greater than installed, False otherwise.
    """
    return Version(candidate) > Version(installed)


def bump_semver(current_version: str, bump_level: str) -> str:
    """Increment a SemVer string according to the specified bump level.

    Any pre-release or build metadata on current_version is cleared on bump.

    Args:
        current_version: Current SemVer string (e.g., "1.3.0").
        bump_level: One of "major", "minor", or "patch".

    Returns:
        The bumped SemVer string.

    Raises:
        ValueError: If current_version is not valid SemVer or bump_level is unsupported.
    """
    major, minor, patch = Version(current_version).core
    normalized_level = str(bump_level).strip().lower()
    if normalized_level == "major":
        return f"{major + 1}.0.0"
    if normalized_level == "minor":
        return f"{major}.{minor + 1}.0"
    if normalized_level == "patch":
        return f"{major}.{minor}.{patch + 1}"
    raise ValueError(
        f"未対応のバンプ種別です: {bump_level!r} (major / minor / patch のいずれかを指定してください)"
    )
