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

## Batch 09 建材の拡張とツール改善

    uv run forge09.py prepare runs/09

Batch 08 の登録 API を前提に、凝灰岩と方解石の派生形・模様入り建材の Java 3件、クリエイティブタブと戦利品の補助クラス1件、料金計算モジュールと単体テスト1件を準備します。石切台レシピ29件はローカルで生成します。新規ワールドや既存プロジェクトへの適用は行いません。

各フォルダの input.jsonl を確認してから送信してください。3バッチとも課金対象です。出力上限は Terra が4096×3、Astra が6144×2です。

    uv run forge09.py submit runs/09 --confirm
    uv run forge09.py wait runs/09

wait は30秒間隔で確認し、終了したジョブから回収します。中断後は同じ wait で再開できます。送信の途中で停止した場合、submit は job があるものをスキップし、attempt だけがある場合は停止します。送信結果が不明なときはダッシュボードと照合してください。

全ジョブ終了後に runs/09.zip を作ります。入力・出力・エラーとレシピが含まれ、既存 ZIP は上書きしません。失敗した応答も分析用に含めます。生成コードは実行しません。料金モジュールはレビュー前の候補で、report の金額にはまだキャッシュ書き込みの割増分が含まれません。

## 独立バッチの一括操作

plans/phase2.json は銅装備、酸化設計3案、戦闘計算2件、CLI設計5案、コードレビュー2件を別々の5バッチにまとめます。全件 GPT-6.3 Astra を使用します。槍の式は設計検討用の仮仕様です。

    uv run campaign.py prepare runs/10-14
    uv run campaign.py submit runs/10-14 --confirm
    uv run campaign.py status runs
    uv run campaign.py wait runs/10-14

prepare はローカル処理です。14 の入力には作業コピーの batch.py、forge09.py、campaign.py が含まれます。ローカル変更や機密情報がないことを送信前に確認してください。submit は有料です。job があるものをスキップし、送信結果が不明な場合は停止します。入力変更時は別フォルダで再準備してください。

status は指定ディレクトリ以下の input.jsonl を探索して一度表示します。wait は指定した一括実行だけを30秒おきに確認し、終了したものから結果を回収します。Ctrl+C 後も同じ wait で再開できます。全件終了時に隣接する runs/10-14.zip に入力・出力・エラーを保存します。既存ZIPは上書きしません。生成されたコードの適用・実行は行いません。

### 回収時の整合性

新規送信では input.sha256 に入力のハッシュを記録し、verify 時に照合します。旧形式の実行はハッシュ照合の対象外です。campaign.py と forge09.py の wait は、終了したジョブに失敗や欠落がある場合も調査用 ZIP を保存し、終了コード 1 を返します。ZIP は同一ボリューム内で一時作成後に公開します。Windows 以外ではハードリンク対応の作業領域を使用してください。
