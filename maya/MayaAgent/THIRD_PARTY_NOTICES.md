# Third Party Notices

このファイルはMaya AI製品で利用または接続する第三者OSSを記録します。現MVPは下記OSSのソースをRepositoryへコピーしておらず、外部に導入されたGatewayへAdapterで接続します。販売ZIPへ同梱する場合は、実際に同梱した全transitive dependencyとライセンス本文をリリース時に再生成・確認してください。

| Project | Version / range | License | URL | Usage |
|---|---|---|---|---|
| dcc-mcp-maya | 0.9.27 integration target | MIT | https://github.com/dcc-mcp/dcc-mcp-maya | Maya plugin、typed tools、Skills、sidecar、Gatewayへの実行先。現MVPでは別途導入し、コードは非同梱 |
| dcc-mcp-core | `>=0.19.45,<1.0.0`; 0.20.33 observed during research | MIT | https://github.com/dcc-mcp/dcc-mcp-core | dcc-mcp-mayaのGateway、Skill discovery、REST/MCP control plane。直接importせず、コードは非同梱 |

両ProjectのMIT Licenseは、ソフトウェアの使用・複製・変更・配布・販売を許可しますが、著作権表示と許諾表示をコピーまたは重要部分へ含めることを要求します。正式配布物では各公式`LICENSE`全文を同梱してください。

Autodesk Maya、Maya API、Mayaロゴ等はAutodeskの製品・商標です。本製品はAutodesk本体を再配布しません。対応バージョン表記と商標表記は販売公開前に確認してください。
