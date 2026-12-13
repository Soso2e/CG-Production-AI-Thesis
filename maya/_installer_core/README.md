# _installer_core

標準MayaツールのD&D、更新、確認付きアンインストールを共有します。
購入者向けZIPには対象ツール、SonaTools、_installer_coreを同じ階層に入れます。

```powershell
$env:PYTHONPATH='maya'
python -m unittest discover -s maya/_installer_core/tests -v
python maya/_installer_core/validate_release.py
python maya/_installer_core/release.py maya/my_tool --prepare-docs
python maya/_installer_core/release.py maya/my_tool --draft
python maya/_installer_core/release.py maya/my_tool
```

`--prepare-docs` は欠けたREADME/規約/履歴のみ作成します。既存文書を上書きしません。
`--draft` は未記入文書のある検証専用ZIP。通常ビルドは未記入文書・不足構造・版不一致を拒否します。
生成先は `dist/draft` または `dist/release`。同名ZIPの上書きは拒否します。
所有情報の一致しないインストールは更新・削除せず停止します。
アンインストール時は本体をバックアップへ退避し、.modと所有シェルフボタンを解除します。
ユーザー設定と共有基盤は保持します。

詳細は [共通仕様](../README_Mayaツール共通.md) と [調査結果](../RELEASE_AUDIT.md) を参照。
