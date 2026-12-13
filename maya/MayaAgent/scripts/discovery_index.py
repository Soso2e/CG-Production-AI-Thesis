"""Offline, read-only search for Maya docs and *registered* Core capabilities.

This module never imports Maya, executes code, or grants a tool permission. Runtime
availability is always evaluated from the caller's current registry snapshot.
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import unicodedata
from typing import Any, Iterable, Mapping, Optional, Sequence


KINDS = frozenset({"runtime_capability", "maya_command_doc", "product_doc", "skill_doc", "external_tool"})
# The SQLite default tokenizer does not segment natural Japanese sentences well.
# Search-time translations are deliberately compact; these are discovery hints,
# not proof that a command works or is installed.
ALIASES = {
    "ポリゴン": ("polygon", "polyEvaluate", "face", "mesh"),
    "面数": ("face", "count", "mesh"),
    "フェース": ("face", "count"),
    "三角": ("triangle", "count"),
    "頂点": ("vertex", "count"),
    "オブジェクト": ("object", "mesh"),
    "メッシュ": ("mesh",),
    "多い": ("count", "mesh"),
    "数": ("count",),
    "選択": ("selection",),
    "一覧": ("list",),
    "軽量化": ("lod", "reduce"),
    "検査": ("validate", "check"),
    "チェック": ("validate", "check"),
    "マテリアル": ("material", "shader"),
    "ノード": ("node",),
    "変換": ("transform",),
    "回転": ("rotate", "transform"),
    "移動": ("move", "transform"),
    "アセット": ("asset", "validate"),
    "立方体": ("polyCube", "cube"),
    "キューブ": ("polyCube", "cube"),
    "法線": ("normal", "normals"),
    "ノーマル": ("normal", "normals"),
    "反転": ("reverse", "flip"),
    "結合": ("combine", "merge"),
    "分離": ("separate",),
    "フリーズ": ("freeze",),
    "履歴": ("history",),
    "クリーンアップ": ("cleanup",),
    "リネーム": ("rename",),
}


@dataclass(frozen=True)
class DiscoveryRecord:
    kind: str
    stable_id: str
    name: str
    description: str
    aliases: str = ""
    version: str = ""
    source_url: str = ""
    source_revision: str = ""

    def validate(self) -> None:
        """Reject unknown kinds and oversized or incomplete untrusted metadata."""
        if self.kind not in KINDS or not self.stable_id.strip() or not self.name.strip():
            raise ValueError("invalid discovery identity")
        if any(len(value) > 4000 for value in vars(self).values()):
            raise ValueError("oversized discovery field")

    @property
    def key(self) -> str:
        return json.dumps([self.kind, self.stable_id, self.version], ensure_ascii=False)


@dataclass(frozen=True)
class DiscoveryHit:
    kind: str
    stable_id: str
    name: str
    description: str
    version: str
    source_url: str
    source_revision: str
    source_hash: str
    executable: bool
    risk: str
    score: float


class LocalDiscoveryIndex:
    """SQLite FTS5 discovery catalog; never authoritative for execution."""

    def __init__(self, path: str = ":memory:") -> None:
        self.connection = sqlite3.connect(path)
        self._fts = True
        self.connection.row_factory = sqlite3.Row
        self.connection.execute("""
            CREATE TABLE IF NOT EXISTS discovery_records (
                record_key TEXT PRIMARY KEY, kind TEXT NOT NULL,
                stable_id TEXT NOT NULL, name TEXT NOT NULL,
                description TEXT NOT NULL, aliases TEXT NOT NULL,
                version TEXT NOT NULL, source_url TEXT NOT NULL,
                source_revision TEXT NOT NULL, source_hash TEXT NOT NULL
            )
        """)
        try:
            self.connection.execute("""
                CREATE VIRTUAL TABLE IF NOT EXISTS discovery_fts USING fts5(
                    record_key UNINDEXED, name, description, aliases,
                    tokenize='unicode61'
                )
            """)
            # An existing virtual table can make CREATE IF NOT EXISTS a no-op
            # even when this SQLite build cannot load its FTS5 module.
            self.connection.execute("SELECT 1 FROM discovery_fts LIMIT 0")
        except sqlite3.OperationalError as exc:
            if "no such module: fts5" not in str(exc).lower():
                self.connection.close()
                raise
            # Maya 2026's bundled sqlite on Windows omits FTS5.
            self._fts = False
        if self._fts and self.connection.execute(
            "SELECT 1 FROM sqlite_master WHERE name = 'discovery_fts_stale'"
        ).fetchone():
            with self.connection:
                self.connection.execute("DELETE FROM discovery_fts")
                self.connection.execute("""
                    INSERT INTO discovery_fts SELECT record_key, name, description, aliases
                    FROM discovery_records
                """)
                self.connection.execute("DROP TABLE discovery_fts_stale")
        self.connection.commit()

    def close(self) -> None:
        self.connection.close()

    def upsert(self, record: DiscoveryRecord) -> None:
        """Store inert metadata. README/doc strings are *never* evaluated."""
        record.validate()
        digest = hashlib.sha256(
            json.dumps(vars(record), ensure_ascii=False, sort_keys=True).encode("utf-8")
        ).hexdigest()
        with self.connection:
            if self._fts:
                self.connection.execute("DELETE FROM discovery_fts WHERE record_key = ?", (record.key,))
            else:
                self.connection.execute("CREATE TABLE IF NOT EXISTS discovery_fts_stale (dirty INTEGER)")
            self.connection.execute("""
                INSERT OR REPLACE INTO discovery_records VALUES (?,?,?,?,?,?,?,?,?,?)
            """, (record.key, record.kind, record.stable_id, record.name,
                  record.description, record.aliases, record.version,
                  record.source_url, record.source_revision, digest))
            if self._fts:
                self.connection.execute("""
                    INSERT INTO discovery_fts(record_key,name,description,aliases)
                    VALUES (?,?,?,?)
                """, (record.key, record.name, record.description, record.aliases))

    @staticmethod
    def _terms(text: str) -> list[str]:
        normalized = unicodedata.normalize("NFKC", str(text)).casefold()[:500]
        found = re.findall(r"[a-z][a-z0-9_]*|[\u3040-\u30ff\u3400-\u9fff]+", normalized)
        for japanese, english in ALIASES.items():
            if japanese in normalized:
                found.extend(english)
        # FTS MATCH uses quoted tokens to prevent syntax injection. Word limits
        # bound CPU and the number of candidates returned to the LLM.
        return list(dict.fromkeys(t.casefold() for t in found if t))[:16]

    def search(
        self,
        query: str,
        *,
        runtime_snapshot: Optional[Mapping[str, str]] = None,
        maya_version: str = "2026",
        limit: int = 8,
    ) -> list[DiscoveryHit]:
        """Return docs and tool candidates, checking live registry *at search time*.

        Args:
            query: User intent or model-generated search terms.
            runtime_snapshot: Tool name -> host-verified risk (not LLM metadata).
            maya_version: Active host version for Maya command docs.
            limit: Number of short candidate descriptions to return.
        """
        terms = self._terms(query)
        if not terms:
            return []
        if self._fts:
            match = " OR ".join('"' + term + '"' for term in terms)
            rows = self.connection.execute("""
                SELECT d.*, bm25(discovery_fts, 0.0, 5.0, 1.0, 3.0) AS rank
                FROM discovery_fts JOIN discovery_records AS d
                  ON d.record_key = discovery_fts.record_key
                WHERE discovery_fts MATCH ? ORDER BY rank LIMIT 64
            """, (match,))
        else:
            rows = self._scan(terms)
        runtime = runtime_snapshot or {}
        hits = []
        for row in rows:
            if row["kind"] == "maya_command_doc" and row["version"] != maya_version:
                continue
            risk = str(runtime.get(row["stable_id"], "")) if row["kind"] == "runtime_capability" else ""
            # Discoverable != executable. Read-only is the only eligible risk in B1.
            allowed = row["kind"] == "runtime_capability" and risk == "read_only"
            name_match = row["name"].casefold() == query.strip().casefold()
            hits.append(DiscoveryHit(
                kind=row["kind"], stable_id=row["stable_id"], name=row["name"],
                description=row["description"][:500], version=row["version"],
                source_url=row["source_url"], source_revision=row["source_revision"],
                source_hash=row["source_hash"], executable=allowed, risk=risk,
                score=float(row["rank"]) - (10.0 if name_match else 0.0),
            ))
        return sorted(hits, key=lambda hit: (hit.score, hit.stable_id))[: max(1, min(int(limit), 20))]

    def _scan(self, terms):
        for row in self.connection.execute("SELECT * FROM discovery_records"):
            rank = sum(
                -weight
                for field, weight in (("name", 5), ("aliases", 3), ("description", 1))
                for term in terms
                if term in row[field].casefold()
            )
            if rank:
                yield {**dict(row), "rank": rank}


def seed_maya_2026(index: LocalDiscoveryIndex, *, include_features: bool = False) -> None:
    """Seed *documentation*, not runnable cmds functions (source: Autodesk)."""
    source = "https://help.autodesk.com/cloudhelp/2026/ENU/Maya-Tech-Docs/CommandsPython/"
    index.upsert(DiscoveryRecord(
        kind="maya_command_doc", stable_id="maya.cmds.polyEvaluate",
        name="polyEvaluate", description="Count polygon faces, triangles, vertices and other mesh statistics; requires explicit targets for reliable scene analysis.",
        aliases="polygon count mesh face triangle vertex ポリゴン 面数 三角形数 頂点数",
        version="2026", source_url=source + "polyEvaluate.html", source_revision="Autodesk Maya 2026 docs",
    ))
    for command, description, aliases in (
        ("move", "オブジェクトを移動します。絶対移動と相対移動を切り替えられます。", "移動 平行移動 translate transform relative world"),
        ("rotate", "オブジェクトを回転します。角度はシーンの作業単位に従います。", "回転 角度 rotate transform rotation"),
        ("polyCube", "ポリゴンの立方体を作成します。サイズや分割数を指定できます。", "立方体 キューブ 作成 cube primitive polygon"),
    ):
        index.upsert(DiscoveryRecord(
            kind="maya_command_doc", stable_id="maya.cmds." + command, name=command,
            description=description, aliases=aliases, version="2026",
            source_url=source + command + ".html", source_revision="Autodesk Maya 2026 docs",
        ))
    index.upsert(DiscoveryRecord(
        kind="maya_command_doc", stable_id="maya.cmds.ls", name="ls",
        description="List scene nodes, object names, mesh shapes or selected objects using documented flags.",
        aliases="list scene nodes mesh shapes objects 選択 一覧 オブジェクト",
        version="2026", source_url=source + "ls.html", source_revision="Autodesk Maya 2026 docs",
    ))
    if include_features:
        seed_maya_features(index)


def seed_maya_features(index: LocalDiscoveryIndex) -> int:
    """Index bundled Maya feature notes (maya_features_seed.json) for offline discovery."""
    seed_path = Path(__file__).resolve().parent / "maya_features_seed.json"
    if not seed_path.is_file():
        return 0
    try:
        items = json.loads(seed_path.read_text(encoding="utf-8")).get("features", [])
    except Exception:
        return 0
    count = 0
    for item in items:
        label = str(item.get("label") or "").strip()
        if not label:
            continue
        command = str(item.get("command") or "").strip()
        stable_id = "maya.feature." + (command or label)
        note = str(item.get("note") or "").strip()
        path = str(item.get("path") or "").strip()
        keywords = str(item.get("keywords") or "").strip()
        desc = f"{note} ({path})" if note and path else (note or path or label)
        index.upsert(DiscoveryRecord(
            kind="maya_command_doc",
            stable_id=stable_id,
            name=command or label,
            description=desc[:1500],
            aliases=f"{label} {command} {keywords}".strip()[:1500],
            version="2026",
            source_revision="Maya feature seed",
        ))
        count += 1
    return count


def snapshot_read_risks(definitions: Iterable[Any]) -> dict[str, str]:
    """Derive a minimal host registry snapshot, never from retrieved documents.

    Definitions must originate from CapabilityProvider's live registry, not LLM output.
    Fail closed on missing/ambiguous risks.
    """
    output: dict[str, str] = {}
    for definition in definitions:
        if not isinstance(definition, Mapping):
            definition = definition.model_dump() if callable(getattr(definition, "model_dump", None)) else {}
        name = definition.get("name")
        risks = definition.get("risks")
        if not isinstance(name, str) or not name or not isinstance(risks, (tuple, list)):
            continue
        risk = risks[0] if len(risks) == 1 and risks[0] == "read_only" else "blocked"
        if name in output:  # Duplicate IDs are never safe.
            output[name] = "blocked"
        else:
            output[name] = risk
    return output


def index_runtime_definitions(
    index: LocalDiscoveryIndex,
    definitions: Sequence[Any],
    *,
    cards: Optional[Mapping[str, Mapping[str, Any]]] = None,
) -> dict[str, str]:
    """Index tool *names/descriptions* while keeping schema and permission in Host."""
    snapshot = snapshot_read_risks(definitions)
    for definition in definitions:
        raw = definition if isinstance(definition, Mapping) else (
            definition.model_dump() if callable(getattr(definition, "model_dump", None)) else {})
        name = raw.get("name")
        if not isinstance(name, str) or name not in snapshot:
            continue
        card = (cards or {}).get(name, {})
        alias_parts = [name.replace(".", " ").replace("_", " ")]
        alias_parts.extend(str(x) for x in card.get("domains", ()))
        alias_parts.extend(str(x) for x in card.get("keywords", ()))
        if card.get("when_to_use"):
            alias_parts.append(str(card["when_to_use"]))
        if card.get("product"):
            alias_parts.append(str(card["product"]))
        aliases = " ".join(" ".join(alias_parts).split())[:1500]
        index.upsert(DiscoveryRecord(
            kind="runtime_capability", stable_id=name, name=name,
            description=str(raw.get("description", ""))[:1500],
            aliases=aliases,
            version=str(raw.get("version", "")), source_revision="live Core registry",
        ))
    return snapshot
