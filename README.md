# simple-batch

OpenAI Batch API の Responses リクエストを実行ごとのフォルダで管理する小さな CLI。Python 3.10 以上の標準ライブラリだけで動作します。常駐プロセスは不要です。

## オフラインで試す

```sh
uv run python -m unittest
uv run batch.py prepare runs/demo examples/recipes.json --model mock
```

サンプルは Minecraft Java 1.20.1 向けの雪レンガと氷塊レンガのレシピ生成です。入力は id と input を持つオブジェクトの配列です。id は英数字、ハイフン、アンダースコアで最大64文字。mock は準備用の仮名です。生成した runs/demo/input.jsonl は送信せずに確認できます。

## 実行

環境変数 OPENAI_API_KEY を設定してください。.env は自動で読み込みません。MODEL_NAME は利用可能な [Batch 対応モデル](https://developers.openai.com/api/docs/guides/batch) に置き換えます。prepare は新規ディレクトリを要求します。出力上限は各リクエスト2048トークンです。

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
