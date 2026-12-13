# ローカル確認記録

Windowsで、この切り出し先を作業ディレクトリとして実行。

| 確認 | 結果 |
|---|---|
| AssetCheckerの既存unittest | 285件中273件成功、12件スキップ。スキップにはMaya依存のテストを含む。 |
| AI LOD Generatorの選択回帰テスト、Maya 2026 mayapy | 52件中51件成功、1件スキップ。重要度・Quad Reducer・Capabilityを対象。 |
| MayaAgentの選択回帰テスト、Maya 2026 mayapy | 64件成功。Maya Python用のpydantic／jsonschemaはローカルの既存依存を利用。 |
| オフスクリーンQtの追加確認、Maya 2026 mayapy | AI LOD Generatorのエディター・生成フロー5件、MayaAgentのUI連携4件、計9件成功。 |
| インストールステージの検証 | 3ツールと共通SonaToolsをそれぞれ一時ディレクトリへ展開し、必須ファイルを検証。 |

Maya 2026 Standaloneで、隔離したWindowsユーザーデータ先へ3ツールをインストールし、バージョン別のモジュール定義の生成を確認した。インタラクティブなMaya画面での起動、追加の実LLM推論、論文と同じ実アセットの再測定は未確認。掲載許諾を確認していない実アセット画像は収録範囲外。
