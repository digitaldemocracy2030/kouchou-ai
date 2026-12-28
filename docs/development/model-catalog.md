# モデル一覧・検証状態・料金の更新

!!! note "このページの対象読者"
    本ページは **WebUI（管理画面）が参照するモデルカタログの保守手順** です。CLI / analysis-core で使うモデルやプロバイダの指定方法は [CLI クイックスタート](../user-guide/cli-quickstart.md) を参照してください。

正本は `apps/api/src/services/model_catalog.json`。新規作成・複製画面は
`GET /admin/models?provider=...` を同じhookで読み、料金APIと計算処理も同じデータを使う。
フロントエンドにモデル一覧や説明のコピーを追加しない。

## モデルの追加

1. provider / value（APIモデルID）の組を一意に追加する。label、description、available、deprecatedを記載する。
2. verifiedは実API検証の証拠がなければfalse。falseでも選択可能で「動作未検証」と表示する。
   #906 / #907の4モデルは指示に合わせunverified_labelを「動作未確認」とし、検証先を#912 / #913へ記載した。
   trueへの変更にはverification_source（検証結果のURL）が必要。既存モデルも検証記録を移入していないためfalseから始める。
3. priceは不明ならnull。既知ならUSD/100万テキストtokenのinput / output、source、checked_at、conditionsを記載する。
   現行の旧単価は移行値でchecked_at=null。最新確認済みとは扱わない。
   埋め込みモデル（kind=embedding）は入力トークンだけが課金されるので、inputに単価を書きoutputは0にする。
   管理画面はこの単価を作成前確認の費用の目安（埋め込み分）にも使う。
4. 提供終了は行を消さずavailable=false、deprecated=trueにする。保存済み設定を表示し、再選択を案内する。
   管理画面はプロバイダーごとに先頭の選択可能なモデルを初期値にする。先頭が変わる時は、モデルを省略した接続確認
   （`apps/api/src/routers/admin_report.py`の`model_map`）も同じモデルに揃える。
5. APIのcatalog / pricingテストとadminのhook / componentテストを実行する。

新モデルの実API検証と一覧追加は別作業。schema、送信パラメーター、思考token、課金集計の検証は#912 / #913で追跡する。

## 動的一覧

Gemini / OpenRouter / LocalLLMは提供元一覧をカタログに合流する。未登録モデルはverified=false、price=null。
動的一覧に同じIDがあっても、カタログの廃止状態や検証結果は上書きしない。
Gemini / OpenRouterの取得失敗時はサーバーカタログを返し、discovery_warningを画面に表示する。
API自体に接続できない場合は再取得を案内する。新規作成も複製も取得中・失敗中の送信を止める。

## 推定料金

未知モデル・未知単価はnullで返す（無料の0と異なる）。保存済みの過去の推定値は書き換えない。
モデル名は価格検索前に正規化するが、未登録のsnapshotを任意に既知モデルへ推測しない。
valid_untilを過ぎた単価は不明に戻す（モデルは選べる）。次の単価が公表されていれば、priceと同じ形でnext_priceに書く。
valid_untilの翌日（サーバーの日付）からnext_priceを使う。切り替わった後は、next_priceの内容をpriceに移して整理する。
例: Gemini 3.8 Flashは2026-12-31まで入力0.75 / 出力3.75、2027-01-01から入力1.50 / 出力7.50。
GPT-5.6の長文料金はリクエスト別token数が必要なため、累積入力が272,000を超えた場合は保守的に不明とする。
通常単価の概算であり、キャッシュ割引・追加サービス課金・契約割引は反映しない。

## Azure

実際の接続先は既存の `AZURE_CHATCOMPLETION_DEPLOYMENT_NAME` が決める。
UIのモデル選択は固定で、OpenAIのカタログを流用しない。
実モデル名は任意の `AZURE_CHATCOMPLETION_MODEL_NAME` に、`gpt-5-mini` のような実モデル ID で設定する。
表示・料金に加えて推論モデルの判定（下記）にも使うので、`Azure GPT-5 mini` のような表示名ではなくモデル ID を入れる。
推定に使う単価は `AZURE_CHATCOMPLETION_INPUT_PRICE` / `AZURE_CHATCOMPLETION_OUTPUT_PRICE` に
管理者が契約単価を設定する（USD/100万text token）。モデル名と両単価が揃わない、不正値の場合は料金不明。
これらは接続先を変更しない。OpenAI単価へのfallbackはない。

推論モデル（o系 / GPT-5,6系）は `temperature` を受け付けないため、analysis-core は推論モデルへのリクエストから
`temperature` を外す。Azure ではデプロイ名がモデル名と一致するとは限らないので、次の順で判定する。

1. `AZURE_CHATCOMPLETION_REASONING` が `true` / `false` ならそれに従う（空・`auto` は自動判定）
2. そうでなければ、`AZURE_CHATCOMPLETION_MODEL_NAME` と `AZURE_CHATCOMPLETION_DEPLOYMENT_NAME` の
   どちらかが推論モデル名（`gpt-5` / `gpt-6` / `o1` / `o3` / `o4` で始まる）なら推論モデルとみなす

推論モデルに `temperature=0` を送ると400になるが、通常モデルから `temperature` を外しても決定性が下がるだけで失敗はしない。
そのため自動判定は、どちらか一方でも推論モデルに見えれば外す側に倒す。
推論モデルに見えるデプロイ名（例: `o1-team-deploy`）で通常モデルを使っていて `temperature=0` を送りたい場合は、
`AZURE_CHATCOMPLETION_REASONING=false` を明示する。

推論モデルをモデル名と違う名前（例: `kouchou-chat`）でデプロイした場合は、`AZURE_CHATCOMPLETION_MODEL_NAME`
（または `AZURE_CHATCOMPLETION_REASONING=true`）の設定が必須。設定しないと全リクエストが400（unsupported_value）で失敗する。
`AZURE_CHATCOMPLETION_MODEL_NAME` だけを設定すると管理画面の実モデル名表示にも出るが、両単価が揃わない限り料金は不明のまま。
