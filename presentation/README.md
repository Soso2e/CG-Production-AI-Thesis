# 最終発表 Web版

`index.html` 1ファイルだけで動く（オフライン可、フォント埋め込み）。Google Chromeで開く。

## 本番の準備

1. ディスプレイを「拡張」にして、`index.html` をプロジェクター側のChromeで開く。
2. `P` で発表者画面を開き、手元のディスプレイへ移す。
3. 観客画面を一度クリックして `F`（全画面）。

## 操作

| 操作 | キー |
|---|---|
| 次の説明（ページをまたぐ） | Space / Enter / PageDown |
| 前の説明（ページをまたぐ） | Shift+Space / Backspace / PageUp |
| ページ内の説明を進める・戻す | ↓ ↑ / 縦スクロール |
| 前後のページ | ← → |
| 全画面 | F |
| 暗転 | B |
| 発表者画面 | P |
| ページを選ぶ | 下部のバーをクリック |

発表者画面だけのキー：`E` 原稿とメモを編集（`Ctrl`/`⌘`+`S` 保存、`Esc` 閉じる）、`T` タイマー開始・停止、`R` タイマーを戻す。
タイマーは15分で、最初に先へ進んだときに始まる。

## 原稿とメモの編集

保存した内容はそのPCのChrome（localStorage）に残り、HTMLファイルには書き込まれない。
別のPCやブラウザに移すときは、編集画面の「全ての編集を書き出す」「読み込む」を使う。
シークレットウィンドウや閲覧データの削除では消える。
初期の原稿は `src/index.html` の `SCRIPT`、初期メモは `src/notes.js`。

URL末尾の `#8.3`（8ページの3番目の説明）で、その場面から開ける。

## 編集

`src/index.html` が画面の要素、`src/control.js` が操作と発表者画面。編集後に作り直す。

```sh
pip install fonttools brotli
python presentation/build.py   # Inter と JetBrains Mono（OFL）が必要
```

台本はNotion「卒研最終発表｜Kokoro練習版」に基づく。
LODの実験1は [削減方式の比較](../evidence/lod/reducer-comparison.csv) の残存率25%の値。実験2は [同一三角形数での追加検証](../validation/reports/lod.md) を参照。頭部とAssetCheckerの図は説明用。
