# misete

アプリの紹介や操作説明の動画を作るアプリです。台本を書けば、録画、待ち時間のカット、テロップ、囲みやズーム、解説音声、話すキャラクターまで自動で付きます。手元の録画を編集して作ることもできます。処理は自分のパソコンの中で行い、外部の音声サービスを選んだときだけ、話す文章を送ります。

## 始める

Python 3.10以上を入れて、次のファイルを開きます。初回だけ、準備に数分かかります。

- Windows: `start.bat`
- Mac: `start.command`
- Linux: `./start.sh`(画面のない環境では `libegl1`、`libgl1` と日本語フォントも必要)

ホーム画面から「新しく作る」か「台本から作る」を選びます。動画は `Misete` フォルダに入ります。

## 見た目を画像から作る

編集画面の「見た目」か、ホーム画面の「見た目のテンプレート」に、イメージ画像を入れます。写真、ロゴ、ウェブサイトの画面などが使えます。

1. 画像の色を調べ、背景・タイトル画面・強調・文字に割り当てた候補を4つ出します。
2. 色、角の丸み、書体、背景の柄、キャラの位置、ロゴを直せます。文字が読みにくい組み合わせは知らせ、色味を保ったまま直せます。
3. 名前を付けて保存すると、ほかの動画でも使えます。

画像は外へ送りません。AIも使わないので、料金はかかりません。書体や柄は画像から読み取れないので、自分で選びます。

```sh
misete template photo.png                         # 候補を見比べる画像を作る
misete template photo.png --name 自社 --pick 2 --logo logo.png
misete make script.yaml --template 自社
```

テンプレートは `template.yaml` とロゴの入ったフォルダです。`--out` で好きな場所に作れば、リポジトリに入れて共有できます。

## コマンド

`start.sh` で準備した後は、`.venv/bin/misete`(Windowsは `.venv\Scripts\misete`)で使えます。

| コマンド | すること |
|---|---|
| `misete` | アプリを開く |
| `misete make 台本.yaml` | 録画 → 編集 → 書き出し。`--draft` で小さく速く |
| `misete record 台本.yaml` | 録画と自動編集まで |
| `misete edit フォルダ` | 編集画面を直接開く |
| `misete import 動画.mp4 --project フォルダ` | 手持ちの動画から始める |
| `misete render フォルダ --size 1080x1920` | 書き出し。縦長にもできる |
| `misete stills フォルダ` | 見どころの静止画を1枚に並べる |
| `misete template` | 見た目のテンプレート |
| `misete connect` | 音声サービスの接続 |
| `misete doctor` | 必要なものがそろっているか調べる |

台本の書き方は [SCRIPT.md](SCRIPT.md) にあります。録画し直すと `project.json` は作り直されます。画面で直した前の版は `backup` に残ります。

## AIに作らせる

AIに [SCRIPT.md](SCRIPT.md) を読ませ、「この機能の操作説明の動画を作って」と頼みます。AIは台本を書き、録画し、静止画で仕上がりを見て直せます。

## 声を選ぶ

編集画面の「声の設定」で、サービス、声、速さを選び、試しに聞いてから切り替えられます。

| サービス | 台本の `engine` | 必要なもの |
|---|---|---|
| 内蔵の声 | `openjtalk` | なし |
| VOICEVOX / AivisSpeech | `voicevox` / `aivis` | アプリを起動しておく(無料、端末内で動く) |
| Google Cloud | `google` | APIキー、または gcloud のログイン |
| AWS(Amazon Polly) | `aws` | アクセスキー、または aws のログイン |
| Azure(Speech) | `azure` | キーとリージョン |
| OpenAI | `openai` | APIキー |
| ElevenLabs | `elevenlabs` | APIキー |
| その他 | `compatible` | OpenAI互換(`/audio/speech`)のURL。自前のサーバーも可 |
| 声なし | `none` | なし(字幕だけ) |

編集画面から登録できます。端末からは次のとおりです。

```sh
misete connect openai    # 登録(鍵の入力は画面に出ない)
misete connect           # 状況と必要な権限
misete voices google     # 選べる声の一覧
```

- 接続情報は1つのファイルに、暗号化せずに保存します。本人だけが読める権限にします。場所は `misete connect` で確かめられます。
- [dev-harness](https://github.com/Koki-13-2/dev-harness) で接続を登録しているパソコンでは、その保存場所をそのまま使います。
- AWSとGoogle Cloudは、鍵の代わりに各社のコマンドのログインを使えます。
- 録画のために起動するアプリには、音声サービスの鍵を渡しません。
- 外部サービスには、話す内容の文章が送られます。料金と利用条件は各社の契約によります。AI音声であることの明示を求める規約もあるので、公開前に確かめてください。
- 同じ文は作り直しません。直した文だけを送ります。
- Anthropic の Claude は文字だけを出力するので、声としては選べません。台本作りに使ってください。
- 内蔵の声で公開するときは `Voice: HTS Voice "Mei" (Nagoya Institute of Technology, CC BY 3.0)` の表記が必要です。VOICEVOX の利用条件は声のキャラクターごとに違います。
- 自分の声を使うときは、編集画面で声を選び「自分の声のファイルを使う」を押します。

## キャラクター

出さないときは、編集画面の「キャラを隠す」、台本の `character: false`、または書き出し時の `--no-character` を使います。録画は画面の中央に映ります。場面ごとに隠すこともできます。

内蔵キャラは「ねこ」「くま」「うさぎ」の3種で、すべてこのツール用に図形で描いています。台本に `character: { look: neko }`(または `kuma` / `usagi`)と書いて選びます。自分の立ち絵を使うときは、同じ大きさの透過PNGをフォルダに入れ、`character: { look: フォルダ名 }` と書きます。

    base.png                         体と顔
    mouth_n.png  mouth_a.png         閉じた口と開いた口 (mouth_i / u / e / o もあれば使う)
    eyes_open.png  eyes_closed.png   まばたき (なくてもよい)
    base_happy.png など              表情ごとの体 (なくてもよい)

## できないこと

- 台本による自動操作はウェブ画面が対象です。デスクトップやスマホのアプリは、編集画面の「画面を録画」か動画の取り込みを使ってください。
- 画面録画ではマウスカーソルの描き直しと、操作に合わせた囲みの自動配置は行いません。
- 複数キャラクターの掛け合いには対応していません。

## 開発

```sh
pip install -e . -r tests/requirements.txt
python tests/test_design.py && python tests/test_core.py && python tests/test_cloud.py
python tests/test_editor.py プロジェクトのフォルダ
```

## ライセンス

[MIT License](LICENSE)
