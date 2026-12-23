# CG制作における要求ベースのAI支援の設計

卒業研究の3つのMayaツールと検証資料を収録した公開版。基準となる実装は研究用リポジトリのスナップショットから切り出した。論文中の旧版試行、追加検証の版、ここに収録した検証用コードの版には違いがある。

| ツール | このスナップショット | 確認する内容 |
|---|---|---|
| [AssetChecker](maya/AssetChecker/) | v1.4.5 | 自然言語の品質要求を検査条件にする。期待した検出件数と、実行終了の表示を照合する。 |
| [AI LOD Generator](maya/ai_lod_generator/) | v0.13.0 | 部位候補、重要度指定、削減、生成後の誤差・部位予算の検証を行う。 |
| [MayaAgent](maya/MayaAgent/) | v0.2.0 | 許可されたCapabilityの選択、承認、事後検証、停止を扱う。 |

3ツールの画面やLODの形状比較は [スクリーンショット・比較画像一覧](photos/README.md) から確認できる。

## Mayaで閲覧・起動する

検証対象はWindowsのMaya 2026系。評価用のOSユーザー環境で `maya/install.py` をドラッグ＆ドロップし、3ツールを選択する。インストーラーは共通モジュールを配置し、MayaAgentの依存ライブラリをセットアップする。MayaAgentはPython 3.11以降とpydantic／jsonschemaを使用する。Windowsではインストール先がユーザーの `Documents/maya/modules` になる。 `MAYA_APP_DIR` を変えるだけではこのインストール先は切り替わらない。

Maya Script EditorのPythonタブから、展開したディレクトリを読み込んでコードを確認することもできる。下記のモジュール名はソースの起動入口。MayaAgentをソースから起動する際は、`maya/_capability_host/vendor/src` をPythonの検索パスに加え、pydantic／jsonschemaをMaya Pythonに用意する。

```python
from pathlib import Path
import sys

root = Path(r"C:\path\to\CG-Production-AI-Thesis")
sys.path.insert(0, str(root / "maya"))
sys.path.insert(0, str(root / "maya/_capability_host/vendor/src"))

from AssetChecker.scripts import run as run_asset_checker
from ai_lod_generator.scripts import run as run_lod
from MayaAgent.scripts import run as run_agent

run_lod()  # 表示したいツールの起動関数に変更する
```

このスナップショットには研究用の共有テレメトリ接続設定を含めていない。AIを使う場合は提供元をツールで設定する。既定のLODやAIなしの処理の確認には外部AIの認証情報は不要。

## 検証結果を読む

[検証データと再現手順](evidence/README.md) に、論文の表とCSVの対応、試行条件、再現できる範囲を記載した。AssetCheckerとMayaAgentのCSVは一次記録の要約。AI LOD Generatorでは数値の一次集計に加え、DeepSeekとQwenの追試に限り匿名化した幾何入力、画像ハッシュ、構造化応答、部位別採点を収録した。アセットそのもの、使用許諾を確認していない撮影画像、認証情報、会話・通信の生ログは収録していない。

## 利用条件

卒業研究の閲覧と非商用の再現検証を認める[利用条件](LICENSE.md)を参照。Autodesk Mayaの使用権は別途必要。

ローカルの確認結果は[確認記録](VERIFY.md)を参照。

論文から参照するときは、鈴木颯太「CG制作における要求ベースのAI支援の設計」研究公開資料、タグ [thesis-v3.2](https://github.com/Soso2e/CG-Production-AI-Thesis/tree/thesis-v3.2) を用いる。
