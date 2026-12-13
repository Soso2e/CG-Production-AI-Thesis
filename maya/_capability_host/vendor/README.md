# Sona Agent Core

PETIT・Nocord・Linkraftに共通する、エージェント実行、文脈管理、記憶、外部連携、安全制御のための基盤を設計・実装するリポジトリです。

## Vision

> 文脈を次の行動へ変換し、人・制作・プロジェクトの継続を支える。

このリポジトリは、3つのプロダクトを1つのアプリへ統合するものではありません。

```text
PETIT
= 個人の生活・制作・予定・記憶を横断する専属AI

Nocord
= Discord・Notionなどを横断するチーム進行AI

Linkraft
= 教え子と講師のための制作継続・支援プラットフォーム
```

各プロダクトの固有体験とデータ正本を維持しながら、重複する技術的責任を安全に共通化します。

## Documents

- [Common Core Concept](docs/COMMON_CORE_CONCEPT.md)  
  3プロダクトに共通する思想、責任分担、安全境界、実装方針を定義します。

- [Current System Inventory](docs/CURRENT_SYSTEM_INVENTORY.md)  
  PETIT・Nocord・Linkraftの現行実装、データ正本、強み、課題、重複、抽出候補を整理します。

- [Common Core Boundaries](docs/COMMON_CORE_BOUNDARIES.md)  
  Core・PETIT・Nocord・Linkraftの責任、依存方向、データ正本、認証・認可・Scope・承認の境界を定義します。

- [Common Core Interface](docs/COMMON_CORE_INTERFACE.md)  
  Scope、Identity、Execution Context、Model、Tool、Policy、Approval、Audit、Error、Syncの共通型と状態遷移を定義します。

- [Migration Plan](docs/MIGRATION_PLAN.md)  
  Core実装と既存製品への導入を、細かな長期作業表ではなく、目的と完了条件を持つマイルストーンとして定義します。

- [ADR-0001: Project Task Provider](docs/decisions/ADR-0001-PROJECT_TASK_PROVIDER.md)  
  Nocordの構造化プロジェクト管理でTask Providerを採用し、プロジェクト設定から明示的に選択する方針を定義します。

## Flowcharts

Mermaid図を設計フローの正本として管理します。

- [3プロダクト全体フロー](docs/flows/OVERVIEW.md)
- [PETIT Flow](docs/flows/PETIT_FLOW.md)
- [Nocord Flow](docs/flows/NOCORD_FLOW.md)
- [Linkraft Flow](docs/flows/LINKRAFT_FLOW.md)

## Planned Documents

- `docs/LINKRAFT_AGENT_API.md`
- `CHANGELOG.md`

## Current Phase

共通アーキテクチャと最小Packageを土台に、PETITで縦切り導入を検証しています。

1. 共通思想を定義する。完了
2. 現行システムを棚卸しする。完了
3. 共通化する責任と境界を確定する。初版完了
4. 共通インターフェースを設計する。初版完了
5. マイルストーン中心の移行計画を確定する。初版完了
6. Core v0.1 Foundationを実装する。完了
7. PETITの`get_schedule`で縦切り検証する。完了
8. PETITの安全なローカル予定書き込みを検証する。実装・自動検証完了、実ブラウザE2E未確認
9. Nocord、Linkraft連携へ段階的に広げる。

## Milestones

```text
Milestone 1
Core v0.1 Foundation

Milestone 2
PETIT get_schedule Vertical Slice

Milestone 3
PETIT Safe Write

Milestone 4
Nocord Context and Knowledge Tool

Milestone 5
Project Management Provider Boundary / Linkraft Agent API

Milestone 6
Stabilization and Adoption
```

マイルストーンごとに、目的、対象範囲、完了条件、検証結果、Git tagまたはCommitを残します。細かな実装作業はIssueやPull Requestで管理します。

## Important Source Boundaries

同じNotionでも、用途は統合しません。

```text
PETITのNotion「たすく」DB
= 個人の日常タスク、思いつき、行動候補

NocordのNotion
= 議事録、決定事項、説明文、通常文書の知識源

Linkraftのタスク
= 制作プロジェクト、担当、期限、状態、支援に関係する構造化タスク
```

PETITの個人タスクをプロジェクトタスクとして扱わず、Nocordの議事録用NotionをタスクDBとして扱いません。

Nocordが構造化プロジェクト管理を行う場合は、プロジェクトごとに`ProjectTaskProvider`を明示します。

```text
project.task_provider = none | linkraft | notion_database | github_issues | other
```

Providerの識別をLLMの推測へ任せません。未設定時はRAGや文書からタスク状態を推測せず、構造化タスク管理先が設定されていないことを返します。

## Initial Implementation Decisions

- 最初の縦切りはPETITの`get_schedule`。
- 共通モデルはPydantic v2。
- Protocolは非同期を基本とする。
- 配布はGit dependencyを利用し、マイルストーンごとにGit tagを付ける。
- 既存実装はAdapterで包み、Feature Flagで旧経路を残す。
- ApprovalはInMemoryから開始し、その後SQLite永続化を検討する。
- AuditはMemoryとJSON Linesから開始する。
- 最初からRAG、Memory、Notion連携を丸ごと移植しない。
- `ProjectTaskProvider`は採用するが、Core v0.1の必須実装には含めず、Milestone 5で最初のProtocolとProviderを具体化する。

## Initial Implementation Scope

最初のPackageでは、以下を対象にします。

```text
ScopeRef / ScopeSet
Principal / Actor / Client
ExecutionContext
SourceReference / Freshness
CoreError
ToolDefinition / ToolCall / ToolInvocation / ToolResult
PolicyDecision
ApprovalRequest / ApprovalDecision
AuditEvent
SyncState
```

最初のAdapter検証は、既存のTool Registry・Tool Calling・承認処理を持つPETITで行います。その後、Nocordへ構造化Tool、Scope、Approval、Auditを導入します。

## Core Principles

- PETIT・Nocord・Linkraftを1つの製品へ統合しない。
- Coreを巨大な正本データベースにしない。
- 各データの正式な保存先を維持する。
- 構造化データとRAGを分離する。
- LLMにデータベースを直接変更させない。
- 外部書き込みには検証、権限、承認、監査を導入する。
- すべての検索とTool実行にScopeを持たせる。
- 個人記憶とチーム記憶を分離する。
- 既存プロダクトを壊さず、段階的に共通化する。
- 共通化自体ではなく、各製品の目的達成と設計改善を優先する。

## Repository Structure

```text
Sona-Agent-Core/
├─ README.md
├─ docs/
│  ├─ COMMON_CORE_CONCEPT.md
│  ├─ CURRENT_SYSTEM_INVENTORY.md
│  ├─ COMMON_CORE_BOUNDARIES.md
│  ├─ COMMON_CORE_INTERFACE.md
│  ├─ MIGRATION_PLAN.md
│  ├─ decisions/
│  │  └─ ADR-0001-PROJECT_TASK_PROVIDER.md
│  └─ flows/
│     ├─ OVERVIEW.md
│     ├─ PETIT_FLOW.md
│     ├─ NOCORD_FLOW.md
│     └─ LINKRAFT_FLOW.md
└─ src/    # Milestone 1で追加
```
