# 最終発表 Web版

`index.html` 1ファイルだけで動く（オフライン可、フォント埋め込み）。Chrome / Edge で開く。

| 操作 | キー |
|---|---|
| 次の場面 | → / Space / Enter / PageDown / スクロール / クリック |
| 前の場面 | ← / PageUp / 画面左端クリック |
| 発表者ビュー（いまの文・次の文・タイマー） | P |
| 字幕（台本の現在の文） | C |
| 全画面 | F |
| 画面を暗転 | B |
| タイマーのリセット | R |
| スライド単位で移動 | 下部のバーをクリック |

URL末尾の `#8.3`（スライド8の3文目）で、その場面から開ける。

## 編集

`src/index.html` の `SCRIPT` が台本（1要素＝1場面）、その下が画面の要素。編集後に作り直す。

```sh
pip install fonttools brotli
python presentation/build.py   # Inter と JetBrains Mono（OFL）が必要
```

台本はNotion「卒研最終発表｜Kokoro練習版」に基づく。
実験1のグラフは `evidence/lod/reducer-comparison.csv`（残存率25%）の値。球・頭部・AssetCheckerの例は説明用の図で、実験データそのものではない。
