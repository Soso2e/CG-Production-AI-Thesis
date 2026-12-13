# 検証データと再現手順

## 論文v3-2との対応

| 論文箇所 | 収録ファイル | 読み方 |
|---|---|---|
| 4.1・付録A/B | [assetchecker.csv](assetchecker.csv) | 保存定義10件の事後検証と、別のスポット監査の要約。 |
| 表4-3 | [lod/recognition-trials.csv](lod/recognition-trials.csv) | 同一人型・固定分割9領域・3入力×3試行。75%以上の参照カテゴリかつ同じ左右で構成される5領域を採点した。 |
| 表4-3の追加検証 | [DeepSeekとQwenの比較ログ](lod/2026-12-13-provider-comparison/README.md) | 同じ幾何入力とJSON Object形式で各3回。両モデルとも採点対象5領域が全件Unknown。 |
| 表4-3の画像付き追加検証 | [Maya Step 2でのDeepSeekとQwenのログ](lod/2026-12-13-step2-providers/README.md) | 同一の4視点画像・幾何入力で、ランドマークを追加した場合と比較。部位認識の応答と重要度指定を記録。 |
| 表4-4・表C-1 | [lod/lod-trials.csv](lod/lod-trials.csv)、[lod/lod-anatomical-rois.csv](lod/lod-anatomical-rois.csv) | Balancedのみ。E01はプリセット、E02/E03はAIの顔／手指優先、E04/E05は手動の顔／手指指定。目標と実測の三角形数を併記。 |
| 4.2.3の追試 | [lod/fixed-target-25.csv](lod/fixed-target-25.csv)、[lod/matched-25.csv](lod/matched-25.csv) | 保存したウェイトの再生を、固定の要求値と要求値探索に分けて記録。許容範囲は基準4,132±41三角形。 |
| 4.2.4 | [lod/importance-control.csv](lod/importance-control.csv) | AIなしの旧版・新版各112出力。Aは全体0.5、B/Cは頭優先／非優先、D/Eは左右腕の優先反転、F/Gは一様0／1。部位は粗い座標マスク。 |
| 表4-5 | [lod/lod-trials.csv](lod/lod-trials.csv)、[lod/lod-region-floors.csv](lod/lod-region-floors.csv) | E01・0.1のStrict／Balanced／Quality First。配分不足と出力後の不足は別指標。 |
| 表4-6 | [lod/reducer-comparison.csv](lod/reducer-comparison.csv) | AIなしの5方式×3残存率。本文は25%。四角形率は出力全ポリゴン中の四角形の割合。 |
| 6.2 | [lod/intent-pilot.csv](lod/intent-pilot.csv) | 既知の部位IDに対する意図抽出の予備試験。形状品質の試験とは別条件。 |
| 5章・付録D | [mayaagent.csv](mayaagent.csv) | 旧版実機シナリオと別版のテストの要約。 |

実人型の元形状は16,544三角形・8,274頂点。Maya 2026.2 StandaloneとAI LOD Generator v0.13.0を使用した。AIはローカルQwen3-VL-4B-Instruct（Q4_K_M、温度0）。顔の元2,192三角形、両手指の計3,012三角形が保持率の分母。局所誤差は元の固定面重心サンプルからLOD表面への平均最近接距離（Mayaシーン単位）。表の値は保存済みの測定で、掲載した数値からメッシュや推論の生応答を復元することはできない。

## 実装を確認する

次の例はWindows PowerShell。Maya用の空の設定ディレクトリとテスト用のフィードバックモードを指定する。MayaAgentのテストにはMaya Pythonから読み込めるpydanticとjsonschemaが必要。

```powershell
$env:PYTHONUTF8 = '1'
$env:QT_QPA_PLATFORM = 'offscreen'
$env:MAYA_APP_DIR = Join-Path $env:TEMP 'CGProductionThesis-Maya'
$env:SONATOOLS_FEEDBACK_TEST_MODE = '1'

$env:PYTHONPATH = "$PWD/maya"
python -m unittest discover -s maya/AssetChecker/tests

$mayapy = 'C:/Program Files/Autodesk/Maya2026/bin/mayapy.exe'
$env:PYTHONPATH = "$PWD/maya/ai_lod_generator;$PWD/maya"
& $mayapy -m unittest ai_lod_generator.tests.test_importance_layers ai_lod_generator.tests.test_importance_pipeline ai_lod_generator.tests.test_semantic_quad_poly_reduce ai_lod_generator.tests.test_capability_facade

$env:PYTHONPATH = "$PWD/maya;$PWD/maya/_capability_host/vendor/src"
& $mayapy -m unittest MayaAgent.tests.test_p0_tool_integration MayaAgent.tests.test_readonly_integration MayaAgent.tests.test_maya_runtime MayaAgent.tests.test_action_hardening_runtime
```

LODの[測定コード](../docs/ai_lod/benchmark_thesis_maya.py)は対象シーンと参照領域の座標を前提とする。公開集計はその保存済み結果。別の素材を使う場合は参照領域を定義し直し、結果を別実験として記録する。AssetCheckerとMayaAgentの要約に含まれる当時の保存定義・生シーン・生ログは、この候補の収録範囲外。

## 研究用の構成図

- [AssetCheckerの検証フロー](figures/assetchecker_workflow.svg)
- [AI LOD Generatorの処理フロー](figures/lod_workflow.png)
- [MayaAgentの構成と操作フロー](figures/mayaagent_workflow.svg)

構成図は処理の説明用。実機で測定した範囲は上の各表を参照。
