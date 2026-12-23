# 動画の台本(AI向け)

アプリの操作説明や紹介の動画を作るときに使う。台本を書くと、録画、編集、音声合成をする。

## 手順

録画には試験用のデータだけを使う。実際の個人情報や業務データの入った環境は録画しない。

1. アプリのソースを読み、実在するセレクタを確かめる。`#id`、`text=保存`、`[data-testid=x]` など Playwright の書き方が使える。
2. 台本をアプリの `videos/` に書き、`misete check script.yaml` を通す。
3. `misete record script.yaml` を実行する。止まったら、エラーの場面・手順と `out/error.png` を見て直す。
4. `misete stills script.misete` の画像を開いて見る。文字が大事な部分を隠していないか、囲みの位置は合っているか、個人情報や鍵が写っていないか。気になる瞬間は `--at 12.5,18` で見る。
5. 直したら 3 に戻る。よければ `misete render script.misete`。
6. 出力に出る権利表記を、必ず利用者に伝える。

利用者が編集画面で直した後は、録画し直さず `script.misete/project.json` を直接直す(録画し直すと手直しは backup に移る)。

## 台本

```yaml
title: 動画の名前
url: http://localhost:3000        # または HTML ファイル
app: npm run dev                  # 任意。url が応答しなければ起動し、録画後に止める
viewport: [1280, 720]
size: [1920, 1080]                # 縦長は [1080, 1920]
layout: stage                     # stage: キャラと字幕を横に置く / full: 録画を全面に出す
mask: ["#email", ".api-key"]      # 録画の時点でぼかす。秘密の情報は必ずここへ
storage_state: auth.json          # 任意。Playwright のログイン状態
voice: { engine: openjtalk, speed: 1.05 }   # openjtalk / voicevox / aivis / none / google / aws / azure / openai / elevenlabs / compatible
#voice: { engine: openai, voice: marin, style: 明るく }   # 外部サービスは voice に声の名前、model にモデル名(省略可)
character: true                   # false で出さない。場面ごとにも書ける
readings: { API: エーピーアイ }    # 読みの辞書
bgm: builtin                      # ファイル名、false も可
template: 自社                    # 見た目のテンプレート。名前か、template.yaml のあるフォルダ
theme: { bg: "#C9DED8", ink: "#17302C", accent: "#F0532D" }   # テンプレートの一部だけ変える
max_still: 0.7                    # これより長く動かない時間は切る(秒)
scenes:
  - name: 場面の名前               # 目次になる
    telop: 1. 見出し               # 左上に出る
    say: 場面の始めに話すこと。
    do: [ ...手順... ]
  - name: おわりに
    card: { title: "大きな文字", subtitle: 小さな文字, credit: true }   # 録画を出さない場面
    emotion: happy
    say: 締めの言葉。
```

### 手順 (do)

| 書き方 | 働き |
|---|---|
| `click: 対象` / `dblclick` / `hover` | カーソルが動いて操作する |
| `type: [対象, 文字]` | 入力。`cps: 14` で速さ |
| `press: Enter` / `select: [対象, 表示名]` | |
| `scroll: 対象` または `scroll: 600` | |
| `goto: /path` / `eval: JS` | |
| `wait_for: 対象` | 出てくるまで待つ。待ち時間は動画から切られる。`timeout: 60` |
| `say: 文` | 前の声が終わってから話す。`say: { text: 文, emotion: happy }` も可 |
| `sync:` / `pause: 1.5` | 声が終わるまで / 指定秒、絵を止める |
| `highlight: 対象` | 囲む。`label: 文字`、`dur: 2.4`。その間、絵は止まる |
| `spotlight` / `arrow` | 周りを暗くする / 矢印で指す。使い方は highlight と同じ |
| `blur: 対象` | 場面の終わりまでモザイク |
| `zoom: 対象` / `zoom: out` | 寄る / 戻る |
| `telop: 文字` | 強調。`style: note` で補足、`x` `y`(0〜1)で位置、`dur` で長さ |
| `insert: 画像か動画` | 差し込み。`dur: 3`、`mode: pip` で小窓 |

表情は normal / happy / surprised / think / sorry / explain。

## 見た目を画像から作る

利用者がイメージ画像を渡したら、`misete template 画像` を実行し、できた `template-candidates.jpg` を見て画像の印象に合う番号を選ぶ。`--name 名前 --pick 番号` で保存し、台本に `template: 名前` と書く。リポジトリで共有するなら `--out videos/brand` のように保存先を決める。

`theme` で使える項目: `bg` 背景、`card` タイトル画面、`accent` 強調、`ink` 文字、`paper` 字幕の台、`radius` 角の丸み(0〜48)、`font_kind`(gothic / maru / mincho)、`font`(書体名かファイル)、`pattern`(none / gradient / dots)、`side` キャラの位置(right / left)、`logo`(画像)。

## 台本のこつ

- 1つの声は1〜2文、1文は40字くらいまで。長い動画より 30〜90秒。
- 見せる直前に話す。`say` → `highlight` → `click` の順が自然。
- `{行間|ぎょうかん}` と書くと、字幕は「行間」、読みは「ぎょうかん」になる。英字の製品名は読みを付ける。
- 強調テロップは1場面に1つまで。囲みと重なるなら `y` を変える。
- 外部の音声サービスは文字数に応じて料金がかかる。利用者が選んだときだけ使い、`misete check` で文字数を伝える。台本が固まるまでは openjtalk で試す。APIキーを台本に書いたり、利用者にチャットで尋ねたりせず、`misete connect サービス名` を実行してもらう。
- 動画の中の説明は、実際に録画できた動作だけを書く。
