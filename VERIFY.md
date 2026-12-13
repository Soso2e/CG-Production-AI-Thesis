# ローカル確認記録

Windowsで、この切り出し先を作業ディレクトリとして実行。

| 確認 | 結果 |
|---|---|
| AssetCheckerの既存unittest | 285件中273件成功、12件スキップ。スキップにはMaya依存のテストを含む。 |
| AI LOD Generatorの選択回帰テスト、Maya 2026 mayapy | 52件中51件成功、1件スキップ。重要度・Quad Reducer・Capabilityを対象。 |
| MayaAgentの選択回帰テスト、Maya 2026 mayapy | 64件成功。Maya Python用のpydantic／jsonschemaはローカルの既存依存を利用。 |
| インストールステージの検証 | 3ツールと共通SonaToolsをそれぞれ一時ディレクトリへ展開し、必須ファイルを検証。 |

インタラクティブなMaya画面での初回インストールと起動、追加の実LLM推論、論文と同じ実アセットの再測定は未実施。共通Coreを含む利用条件と同梱ファイルの公開可否、掲載を見合わせた実験画像の許諾は公開前の確認事項。
