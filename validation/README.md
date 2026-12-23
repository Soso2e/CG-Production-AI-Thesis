# CG制作における要求ベースのAI支援｜追加検証

2026年12月23日、公開版の製品コードを Maya 2026 Standalone で実行した。AI条件は DeepSeek Flash API。シーンは実験用に作成し、推論・Mayaの実行・結果計測には実環境を使った。

| 成果物 | 内容 |
|---|---|
| [統合レポート](reports/integrated.md) | 卒論との対応、委任範囲、研究上の限界 |
| [MayaAgent](reports/mayaagent.md) | 10要求×5回×2方式。実シーン差分・ツール選択・停止・Undo |
| [AI LOD Generator](reports/lod.md) | 3形状×2予算。同一の実測三角形数で重み決定方式を比較 |
| [AssetChecker](reports/assetchecker.md) | 8要求×5回×2方式。事後の反例10試行、保存済みPython定義の再生5試行 |
| [発表用要約](reports/presentation.md) | 口頭発表用の数値・図・説明 |
| [事前計画](protocol.md)・[追加対照](follow-up.md) | 正解条件・評価指標と、採取後に追加した対照の対象 |
| [集計](summary/)・[グラフ](graphs/)・[比較画像](images/) | 試行別CSV、機械可読の集計、共通投影で出力した形状比較 |
| [生データ](raw/)・[再現スクリプト](scripts/) | 実環境、実送信リクエスト・完了応答、条件、途中結果、Maya出力 |

## 再現

PowerShellでリポジトリのルートから実行する。Maya 2026とそのライセンス、MayaAgent用のpydantic・jsonschema、AI条件では `DEEPSEEK_API_KEY` が必要。テストに使ったMayaのビルド、Pythonや依存ライブラリのバージョン、計画・実験コードのハッシュは各測定先の `environment.json` に記録した。コードを動かした元コミット `73afd03` と公開先の親 `fe241da` 間の変更は発表ページのみ。

```powershell
$mayapy = 'C:/Program Files/Autodesk/Maya2026/bin/mayapy.exe'
$env:PYTHONPATH = "$env:USERPROFILE/Documents/maya/modules/MayaAgent/_dependencies"
$env:PYTHONUTF8 = '1'
$env:QT_QPA_PLATFORM = 'offscreen'
$env:MAYA_SKIP_USERSETUP_PY = '1'
$env:SONATOOLS_FEEDBACK_TEST_MODE = '1'
$rerun = Join-Path $env:TEMP ('cg-thesis-rerun-' + [guid]::NewGuid())

foreach ($instrument in @('agent', 'asset', 'lod')) {
    $env:MAYA_APP_DIR = Join-Path $rerun "$instrument-prefs"
    & $mayapy validation/scripts/run.py $instrument (Join-Path $rerun $instrument)
    if ($LASTEXITCODE -ne 0) { throw "$instrument failed, see output above" }
}
```

- 推論なしで比較する場合は、MayaAgent／AssetCheckerに `--arms fixed` を指定する。元の試行順と同じ方式名は `fixed` と `ai`。
- 命名反例はAssetCheckerに `--cases V02-infix` を指定し、新しい出力先で実行する。マテリアルの診断は `--cases V05 --arms fixed --repeats 1`。
- V02保存定義は、同じ保存パッケージを `--saved-v02 <path-to-original.python.json>` に渡す。パッケージのハッシュと、採取に使った定義・生成コードは [記録](raw/asset-saved-v02/definition.json) にある。製品が実行環境やパッケージの不整合を検出した場合はエラーとして記録する。
- LODの保存判断で削減だけを再実行する場合は `--replay-decisions validation/raw/lod` を指定する。モデル入力と元メッシュのハッシュが一致した場合に限り重みを使う。保存判断の再生時にAPI所要時間は計上しない。
- 人間条件を加える場合は `--human-input <weights.json>` を指定する。最上位キーは `robot`、`jar`、`cover`。各値の `weights` に0〜1の部位重み、任意の `reason` に記述者の理由を指定する。部位IDは [ケース定義](scripts/lod_trials.py) の `MODELS` を参照。指定済みのモデルだけ人間条件を実行する。

収録済みの試行からCSVとグラフを再生成するには、通常のPythonで `python validation/scripts/summarize.py` と `python validation/scripts/figures.py` を実行する。作図には Matplotlib と NumPy が必要（実行版3.11.2、2.5.5）。完全性チェックは `python validation/scripts/verify.py`。各再試行の出力先を別にすることで、既存の生データを保持できる。

生データの `api` には、実際に送信したモデル設定・メッセージ、応答本文の選択肢・モデルID・使用量・時間を保存している。HTTPヘッダーと要求IDは収録していない。Agentの診断パスはリポジトリ相対値に変換した。試行時に付けた補助スコアと公開集計の関係は [MayaAgent](reports/mayaagent.md) と [AssetChecker](reports/assetchecker.md) に記した。
