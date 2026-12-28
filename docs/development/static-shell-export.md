# shell配布物の組み立て

shell方式は画面をリリース時に一度ビルドし、レポート出力時には共通assetsと公開用JSONから配布物を作ります。FastAPIの[書き出しAPI](#fastapi)がこの方式を使い、[管理画面のHTML書き出し](#admin)はこのAPIを呼びます。書き出すたびに`next build`を動かしていた`static-site-builder`は廃止しました。

## 画面の事前ビルド（開発・リリース時）

```sh
pnpm --filter @kouchou-ai/public-viewer build:shell
```

`apps/public-viewer/out`を未加工の共通assetsとして保存します。配下パスで配信する場合はビルド時に`NEXT_PUBLIC_STATIC_EXPORT_BASE_PATH`を設定します。レポートの追加・変更でこのビルドを繰り返す必要はありません。

## Pythonで組み立てる（レポート出力時）

入力ディレクトリは次の構成です。各JSONの形は公開APIの`/meta/metadata.json`、`/reports`、`/reports/{slug}`と同じです。レポート本文（`reports/<slug>.json`）は[公開用レポート結果](public-result.md)の形です。分析の全部入りである`hierarchical_result.json`をそのまま置くと、再分析用の設定まで配布物に入るので、公開APIの応答か`public_result.json`を使ってください。

```text
export-data/
  metadata.json
  reports.json
  reports/
    example.json
```

限定公開レポートを含める場合は、選択したレポートの記述を`reports.json`に加え、本文にも`visibility: "unlisted"`を含めます。公開APIの通常の一覧には限定公開レポートが含まれない点に注意してください。組立処理はAPIに接続せず、入力済みのJSONを使います。

```sh
python3 apps/api/src/services/shell_export.py \
  --assets apps/public-viewer/out \
  --data export-data \
  --output packaged-site
```

Python標準ライブラリだけで動作し、組立時のNodeやAPIキーは不要です。`package_shell`関数をFastAPIなどから呼ぶこともできます。出力先はassetsの外側にある新しいディレクトリを指定します。古いレポートが残らないよう、既存の配布物への上書きは受け付けません。

- 各レポートHTMLに「質問 - レポーター」のタイトルと、レポートの概要（`overview`）を使った説明文（description）をHTMLエスケープして挿入します。一覧の説明文には、`metadata.json`の`message`を使います。
- `--site-url https://example.com`のように公開先のURLを渡すと、全ページ共通のOGP画像（`meta/ogp.png`）の指定も付けます。配下パスは画面のビルド時の値を使うので、URLには含めません。画像ファイルは、共通assetsに入っているものを使います。
- 限定公開には`noindex, nofollow`を最初から含めます。公開には`index, follow`を設定します。
- 限定公開は配布物内の一覧にも載せません。privateや公開状態の不整合はエラーにします。
- ブラウザで一覧・詳細を移動した場合も同じタイトルとrobotsを設定します。検索除外はJavaScriptの実行だけには依存しません。

## FastAPIから書き出す {#fastapi}

`POST /admin/reports/static-export`は、公開中（readyかつpublic）のレポートを組み立ててzipで返します。APIのDockerイメージには事前ビルドした共通assetsが入っていて、設定は要りません。Dockerを使わない場合や別の共通assetsを使う場合は、APIの環境変数`STATIC_SHELL_ASSETS_DIR`にその場所を設定してください。

```sh
curl -X POST http://localhost:8000/admin/reports/static-export \
  -H "x-api-key: $ADMIN_API_KEY" -H "Content-Type: application/json" \
  -d '{"slugs": ["example"]}' -o kouchou-ai.zip
```

- `slugs`を空にすると、公開中の全レポートを書き出します。限定公開・非公開のレポートは、指定しても含めません。
- 指定したslugの一部だけを書き出せなかった場合（限定公開・非公開、処理中、存在しないなど）は、残りをzipにして200を返し、含めなかったslugを`X-Skipped-Slugs`ヘッダーで知らせます。値はslugごとにURLエンコードし、カンマで区切ります。すべて書き出せたときは、このヘッダーを付けません。
- 一覧と本文は公開APIと同じ内容です。
- `meta/`の画像は、共通assetsをビルドした時点のものではなく、書き出す時点の`apps/api/public/meta`のものを使います（`custom`を優先し、見本の`reporter.png`は含めません）。
- 該当するレポートがなければ404、`STATIC_SHELL_ASSETS_DIR`が未設定か共通assetsがなければ503、`metadata.json`に`reporter`がない、共通assetsに以前のデータが残っているなど、組み立てられない状態なら409を返します。
- レポートのIDが`faq`や`images`など画面側の出力と重なる場合と、`Survey`と`survey`のように大文字小文字だけが違うIDを一緒に書き出す場合も、409を返します。`detail`に出るIDを外し、残りを`slugs`で指定すれば書き出せます。画面側の出力と重なるIDは、レポートの作成・複製のときに断ります（`apps/api/src/utils/slug_utils.py`の`RESERVED_SLUGS`）。画面にページや共通ファイルの置き場を足したときは、ここにも足してください。
- 選んだレポートに結果を読めないものが1件でもあれば、zipは作らず、そのslugを添えて500を返します。

## 管理画面から使う {#admin}

管理画面のHTML書き出しは、上のAPIを使います。設定は要りません。

- `NEXT_PUBLIC_STATIC_EXPORT_BASE_PATH`と`NEXT_PUBLIC_GA_MEASUREMENT_ID`は、APIのイメージを作るときに画面へ埋め込まれます。変えたら`docker compose up -d --build api`で作り直してください（`docker compose restart`では反映されません）。
- 書き出せなかった理由（該当するレポートがない、IDが重なるなど）は、adminのログに出ます。
- レポート別のtitle・robots・説明文（description）が付きます。SNSなどで共有したときの画像（OGP画像）は、全ページ共通の`meta/ogp.png`です。
- OGP画像の指定には、公開先のURLが要ります。`.env`の`NEXT_PUBLIC_SITE_URL`に`https://example.com`のように設定し、`docker compose up -d api`で反映してから書き出してください（イメージの作り直しは不要です）。配下パスで公開する場合も、このURLには配下パスを含めません。未設定や`http://localhost:3000`のままなら、画像の指定だけを省いて書き出し、APIのログで知らせます。
- レポートの本文は、JavaScriptで同梱のJSONから読み込みます。本文を最初のHTMLに含めたい場合は、`make client-build-static`を使ってください。
- 以前のバージョンから更新したときは、使わなくなった`static-site-builder`のコンテナが残ります。`docker compose up -d --build --remove-orphans`で消せます。`.env`の`CLIENT_STATIC_BUILD_BASEPATH`と`STATIC_EXPORT_BACKEND`も使わないので、消してかまいません。Azureは[デプロイの手順](../deployment/azure.md#remove-static-site-builder)を見てください。

## 閲覧・公開

```sh
python3 -m http.server 3000 --bind 127.0.0.1 --directory packaged-site
```

ローカル閲覧はこのHTTPサーバーで行います。Web公開する場合は配布物全体を配置してください。`noindex`は検索エンジン向けの指示で、閲覧制限・認証の代わりにはなりません。レポート別のOGP画像の生成はこの処理の対象外です。

#939は#935作者が挙げたレポート別title / noindexの制約への対応です。E2Eの`package-shell.mjs`はfixtureを用意するアダプターであり、実際の組立処理には上のPython実装を使います。
