# 卒業研究のスクリーンショットと比較画像

Maya向けの3ツールのGUIを記録したスクリーンショット39点。撮影時のUIを残し、公開用コピーでは人物モデルが写る領域、端末内のパス、計測の送信履歴、詳細なツールログを必要に応じて切り出しや黒塗りで除いた。スクリーンショットは操作や表示の記録。追加検証の測定条件と結果は [検証レポート](../validation/README.md) を参照。

## 発表で参照しやすい画像

- **AssetChecker・偽成功**。[接頭辞チェック時のMaya Outliner](assetchecker/prefix-check-scene-hierarchy.png) と [接頭辞チェックの「成功・問題0件」表示](assetchecker/prefix-check-success-detail.png) を並べると、接頭辞の違いと結果表示が読める。
- **LOD Generator・設定UI**。[v0.10.0のLOD設計・残存率と重み設定](lod-generator/lod-design-v0-10-0.png) で、残存率の設定と重要度マップの入口を確認できる。
- **LOD Generator・追加実測**。[壺10%の比較画像](../validation/images/jar-10.png) は固定・AI・明示優先ルールがすべて280三角形。正面・側面・真上から口縁を比較できる。
- **MayaAgent・作業モード**。[作業モードで原点への移動が完了した表示](mayaagent/action-mode-move-to-origin.png) と [作業モードで編集を取り消した表示](mayaagent/action-mode-undo.png) で、自然言語の依頼に対する応答とUndoの表示を確認できる。

## AssetChecker（31点）

### 条件作成と確認質問

- [旧AI Validator Builder](assetchecker/legacy-ai-validator-builder.png)
- [チェック項目作成で必要な機能を設計する画面](assetchecker/validator-builder-capability-planning.png)
- [チェック条件を再解析する画面](assetchecker/validator-builder-reanalyze-conditions.png)
- [カテゴリ別の三角形数上限に関する確認質問](assetchecker/category-triangle-budget-questions.png)
- [三角形数上限チェックの仕様確認エラー](assetchecker/triangle-budget-specification-error.png)
- [UV範囲検査の仕様エラー](assetchecker/uv-range-contract-error.png)
- [スキンウェイト検査の仕様エラー](assetchecker/skin-weights-contract-error.png)
- [対応できないスキンウェイト検査要求](assetchecker/skin-weights-unsupported-rule.png)
- [対応できないテクスチャ参照チェック要求](assetchecker/texture-reference-unsupported-rule.png)

### 検査結果とテスト時のエラー

- [接頭辞チェック時のMaya Outliner](assetchecker/prefix-check-scene-hierarchy.png)
- [接頭辞チェックの「成功・問題0件」表示](assetchecker/prefix-check-success-detail.png)
- [カテゴリ別の三角形数チェックの要確認表示](assetchecker/category-triangle-budget-warning.png)
- [カテゴリ別の三角形数チェックの失敗表示](assetchecker/category-triangle-budget-failure.png)
- [UV範囲外チェックの要確認結果](assetchecker/uv-range-warning.png)
- [マテリアル数検査のテストエラー](assetchecker/material-count-test-error.png)
- [テクスチャ検査のテストエラー](assetchecker/texture-validation-test-error.png)
- [テクスチャ参照チェックのテストエラー](assetchecker/texture-reference-test-error.png)
- [ルート移動量検査のテストエラー](assetchecker/root-motion-test-error.png)
- [保存済みチェックの不合格結果](assetchecker/saved-validator-failed-results.png)
- [保存済みチェックの実行エラー一覧](assetchecker/saved-validator-execution-errors.png)

### インストールと初期UI

- [v1.0.0のインストーラー初期画面](assetchecker/installer-v1-0-0-initial.png)
- [v1.0.0のインストーラーログにフォーカスした画面](assetchecker/installer-v1-0-0-log-focus.png)
- [Maya内から開いたv1.0.0のインストーラー](assetchecker/installer-v1-0-0-in-maya.png)
- [インストール完了とMayaメニュー登録](assetchecker/installer-completed.png)
- [Mayaメニューの起動項目](assetchecker/maya-menu.png)
- [userSetup.pyのチェックサム確認](assetchecker/user-setup-checksum-dialog.png)
- [Asset Validatorの初期UI](assetchecker/early-asset-validator-ui.png)
- [旧UIのTopologyタブ・検査前](assetchecker/legacy-topology-before-run.png)
- [旧UIのTopology検査結果一覧](assetchecker/legacy-topology-results-list.png)
- [旧UIのNゴン検査の詳細](assetchecker/legacy-topology-ngon-detail.png)
- [旧UIの検査ログと基本図形のシーン](assetchecker/legacy-topology-viewport-and-log.png)

## AI LOD Generator（5点）

- [v0.10.0の準備・対象メッシュと制作意図](lod-generator/lod-setup-v0-10-0.png)
- [v0.10.0のLOD設計・残存率と重み設定](lod-generator/lod-design-v0-10-0.png)
- [3面図エディターの部位ピン設定](lod-generator/region-landmark-controls.png)
- [重要度のブラシペイント設定](lod-generator/importance-map-brush-controls.png)
- [部位クリックによる重要度編集設定](lod-generator/importance-map-region-controls.png)

## MayaAgent（3点）

- [作業モードで原点への移動が完了した表示](mayaagent/action-mode-move-to-origin.png)
- [作業モードで編集を取り消した表示](mayaagent/action-mode-undo.png)
- [旧読み取り専用モードの依頼と完了欄](mayaagent/legacy-read-only-check.png)

## 研究の比較画像とグラフ

| アセット | 25%目標 | 10%目標 |
|---|---|---|
| ロボット | [比較](../validation/images/robot-25.png) | [比較](../validation/images/robot-10.png) |
| 壺 | [比較](../validation/images/jar-25.png) | [比較](../validation/images/jar-10.png) |
| 機械カバー | [比較](../validation/images/cover-25.png) | [比較](../validation/images/cover-10.png) |

- [LODの部位・全体誤差](../validation/graphs/lod-tradeoffs.png)
- [AssetCheckerの検出結果](../validation/graphs/assetchecker.png)
- [MayaAgentのシーン検証結果](../validation/graphs/mayaagent.png)
- [論文掲載の構成図](../evidence/README.md#研究用の構成図)
