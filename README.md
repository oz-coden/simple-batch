# simple-batch

OpenAI Batch API の Responses リクエストを実行ごとのフォルダで管理する小さな CLI。Python 3.10 以上の標準ライブラリだけで動作します。常駐プロセスは不要です。

## オフラインで試す

```sh
uv run python -m unittest
uv run batch.py prepare runs/demo examples/recipes.json --model mock
```

サンプルは Minecraft Java 1.20.1 向けの雪レンガと氷塊レンガのレシピ生成です。入力は id と input を持つオブジェクトの配列です。id は英数字、ハイフン、アンダースコアで最大64文字。mock は準備用の仮名です。生成した runs/demo/input.jsonl は送信せずに確認できます。

## 実行

環境変数 OPENAI_API_KEY を設定してください。.env は自動で読み込みません。MODEL_NAME は利用可能な [Batch 対応モデル](https://developers.openai.com/api/docs/guides/batch) に置き換えます。prepare は新規ディレクトリを要求します。出力上限は既定で各リクエスト2048トークンです。タスクの max_output_tokens で変更できます。

```sh
uv run batch.py prepare runs/01 examples/recipes.json --model MODEL_NAME
# input.jsonl の内容と費用を確認してから送信
uv run batch.py submit runs/01 --confirm
uv run batch.py status runs/01
# 終了後
uv run batch.py collect runs/01
uv run batch.py verify runs/01
uv run batch.py repair runs/01 runs/02
```

- submit は入力を OpenAI に送信し、課金が発生し得ます。送信後は input.jsonl を変更しないでください。実行データにはプロンプトや応答が含まれるため runs/ 配下に保管してください。
- 通信断でも attempt が残り、同じフォルダからの再送を防ぎます。送信結果が不明ならダッシュボードの Batch 一覧で upload 内のファイル ID と照合し、対応する Batch ID を job に保存して status から再開します。該当ジョブがないと確認できた場合のみ別フォルダで再準備してください。
- collect は生の output.jsonl と error.jsonl を保存します。verify は custom_id で照合し、完了したテキストを results.json に保存します。欠落・失敗・重複・未知の ID で異常終了します。生成内容の正しさは別途確認してください。
- repair は失敗・欠落した入力だけを新規フォルダに抽出します。自動修正や再送信は行いません。全件成功時はフォルダを作りません。
- 生成コードの自動実行や既存プロジェクトへの書き込みは行いません。

## Forge 1.20.1 の Java 生成実験

Java 17 と Forge 47.x の公式マッピングを対象に、独立したクラス10件を生成します。既存の Mod への組み込みは行いません。

    uv run batch.py prepare runs/02 examples/forge.json --model gpt-5.4-mini
    uv run batch.py submit runs/02 --confirm
    uv run batch.py status runs/02

処理終了後に実行します。

    uv run batch.py collect runs/02
    uv run batch.py report runs/02
    uv run batch.py java runs/02

report は応答の成否と output.jsonl 内の利用量を集計します。GPT-5.4 mini、GPT-6 Luna、GPT-6.1 Terra、GPT-6.2 Sol、GPT-6.3 Astra は短い入力の通常 Batch 単価で概算します。キャッシュ書き込みや追加料金は計算外です。[料金表](https://developers.openai.com/api/docs/pricing)を参照してください。

java はパッケージ名・クラス名とコードフェンスの有無を簡易確認し、runs/02/review にソースを書き出します。既存ディレクトリは上書きしません。コンパイルや安全性の確認は別途必要です。生成物は実行前にレビューしてください。

API 失敗・欠落分のみ別モデル向けに再準備する例（送信なし）

    uv run batch.py repair runs/02 runs/02-retry --model gpt-6.3-astra

形式エラーやコンパイル失敗を比較する場合は examples/forge.json から対象 ID だけを別の配列にコピーし、prepare で新規実行を作成してください。

## Batch 04 複数ファイルとレシピの統合実験

prepare はローカルで2組の入力を作ります。Astra は3クラスを1リクエスト（出力上限6144）、Luna は雪と氷塊のレンガ・ハーフ・階段を6リクエスト（各1024）で生成します。各 submit は個別に課金対象です。

    uv run forge04.py prepare runs/04
    uv run batch.py submit runs/04/java --confirm
    uv run batch.py submit runs/04/recipes --confirm
    uv run batch.py status runs/04/java
    uv run batch.py status runs/04/recipes

両方の完了後に回収します。

    uv run batch.py collect runs/04/java
    uv run batch.py collect runs/04/recipes
    uv run forge04.py check runs/04

check はレシピを正解データと照合し、Java のパッケージ・クラス宣言と登録 ID の文字列表現を確認します。等価でも異なる書き方は不合格になり得ます。合格時のみ review に書き出します。コンパイルや実行はしません。単独で起動できる Mod にはメタデータやアセットが別途必要です。

## Batch 08 建材の分担実装と監査

Terra が建材5系統（各4ブロック）、Astra が共通登録処理とエントリーポイントを担当します。Java の登録部分を検証する実験です。アセット・レシピ・Mod メタデータは含みません。

    uv run forge08.py prepare runs/08
    uv run batch.py submit runs/08/terra --confirm
    uv run batch.py submit runs/08/astra --confirm
    uv run batch.py status runs/08/terra
    uv run batch.py status runs/08/astra

両方の終了後に回収して監査入力を用意します。

    uv run batch.py collect runs/08/terra
    uv run batch.py collect runs/08/astra
    uv run forge08.py audit runs/08

audit はクラス名を確認し、登録 ID のリテラルが想定と異なる場合は警告します。review にソースを保存し、元の指示と生成コードのみを監査入力にまとめます。コンパイルや実行は行いません。送信前に audit/input.jsonl を確認してください。各 submit は有料です。

    uv run batch.py submit runs/08/audit --confirm
    uv run batch.py status runs/08/audit

監査の終了後に結果を確認します。

    uv run batch.py collect runs/08/audit
    uv run batch.py report runs/08/audit

監査結果は runs/08/audit/results.json に保存されます。
