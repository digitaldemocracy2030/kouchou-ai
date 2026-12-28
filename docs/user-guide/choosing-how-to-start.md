# 広聴AI の始め方（どの方法で使うか）

広聴AI は、目的によって使い方が変わります。まず「何をしたいか」で選び、次に「どの構成で動かすか」を決めます。環境構築で迷ったら、**最初の分岐は OS ではなく「誰が・何台で使うか」**です。

[![CLI版はコマンドと設定ファイルで分析コアを実行。サーバー版はブラウザのGUIからサーバー上の同じ分析コアを起動し、レポートを蓄積。ブラウザ完結版はブラウザ内で分析し、端末に保存します。](../images/usage-modes.png)](../images/usage-modes.png)

広聴AI は、集まった意見にどんな話題やまとまりがあるか（意見の構造）をつかむための道具です。賛成が何 % か、世論がどちらに傾いているかを測るものではありません。結果をどこまで頼ってよいかは [結果の信頼性・限界・責任の所在](reliability-and-responsibility.md) を参照してください。

## まず、何をしたいか

| やりたいこと | 方法 | 参照 |
| --- | --- | --- |
| 渡されたレポートを**読む / 見せる** | 環境構築は不要。ブラウザで開くだけ | [レポートの読み方](report-reading-guide.md) |
| **自分のデータで**レポートを作る | 分析を実行する環境が必要（下記参照） | [導入を検討する方へ](adoption-guide.md) |
| **CLI・分析コア**で分析・研究する | Python パッケージを使う | [CLI クイックスタート](cli-quickstart.md) |
| **Web UI・本体を開発**する | ローカル開発環境を構築 | [開発者向けガイド](../development/contributing.md) |

## レポートを作る：どの構成にするか

自分のデータでレポートを作るには、分析を実行する環境が必要です。次から選びます。

| 選択肢 | 向いている人 | 補足 |
| --- | --- | --- |
| **自分で環境を建てる（セルフホスト）** | 技術的な準備ができる人・組織 | 下記「環境構築の決定フロー」へ |
| **ブラウザ版** | まず手軽に試したい人（おすすめ） | インストール不要。本体を作り直した別の実装で、同じ機能や同じ結果は保証しない（[ブラウザ版を開く](https://digitaldemocracy2030.github.io/kouchou-ai-serverless/)・[書籍を読んだ方へ](../book.md)） |
| **建ててくれる人に相談する** | 自分では建てない人 | 組織内の担当者・支援者・コミュニティへ |
| **誰かが運用するサービス（managed）** | — | **現状提供されていません**（将来の余地あり） |

費用・個人情報（データの送信先）・相談先の詳しい判断材料は [導入を検討する方へ](adoption-guide.md) を参照してください。

## 環境構築の決定フロー（自分で建てる場合）

**最初に決めるのは OS ではなく「使い方」です。**

1. **まず試す・非技術者が 1 台で動かす** → GUI 中心のセットアップ（下記 OS 別ガイド）
2. **開発・本格運用・複数人で使う** → Docker Compose で起動（[クイックスタート](../self-hosting/quickstart.md)）

OS 別のセットアップガイド:

- [Windows セットアップ](../self-hosting/windows-setup.md)
- [Mac セットアップ](../self-hosting/mac-setup.md)
- [Linux セットアップ](../self-hosting/linux-setup.md)

### Docker Desktop を使えない場合 {#without-docker-desktop}

組織の規程やライセンス、PC の権限などで Docker Desktop を使えないときは、次の方法があります。組織の PC では、使ってよいソフトを管理者に確認してください。制限を回避して進めないでください。

| 方法 | 必要なソフト | API キーを置く場所 | できること・注意 |
| --- | --- | --- | --- |
| [ブラウザ版](https://digitaldemocracy2030.github.io/kouchou-ai-serverless/) | ブラウザだけ | ブラウザ版の画面で設定する | 本体を作り直した別の実装。同じ機能や同じ結果は保証しない（[説明](https://github.com/digitaldemocracy2030/kouchou-ai-serverless)） |
| [CLI](cli-quickstart.md) | Python 3.12 以上 | 環境変数、または実行するディレクトリの `.env` | 分析と、結果の確認用 HTML の出力まで。管理画面と公開ビューアは含まない |
| [Docker を使わずに API と管理画面を起動](../self-hosting/quickstart.md#ローカル開発dockerを使わずに起動) | Python 3.12 以上、rye、Node.js、pnpm | `apps/api/.env` | 開発者向けの手順。公開ビューアの起動は含まない |
| [Linux で Docker Engine と Docker Compose v2 を使う](../self-hosting/linux-setup.md) | Docker Engine、Docker Compose v2 | リポジトリ直下の `.env` | Docker Desktop なしで使う手順。管理画面と公開ビューアも含む |

Windows の WSL2 に Docker Engine を入れる方法と、Podman を使う方法は、**動作を確かめていません**。Issue [#496](https://github.com/digitaldemocracy2030/kouchou-ai/issues/496) で確認します。

どの方法でも、既定の設定では入力したコメントを外部の AI に送ります。送信先と、外部に送らない構成は [導入を検討する方への 1 章](adoption-guide.md#1-入力したコメントはどこへ送られますかデータの扱い) を参照してください。

## 起動方法ごとの、つまずきやすい点 {#pitfalls}

設定を変えたのに反映されない、という問題の多くは、環境変数の置き場所と、変えた後の操作が起動方法で違うことから起こります。

| 起動方法 | 環境変数の置き場所 | 変えた後にすること |
| --- | --- | --- |
| **Docker Compose**（セットアップスクリプトを含む） | リポジトリ直下（ダウンロードして展開したフォルダ）の `.env` | `docker compose up -d --build` で作り直す |
| **Docker なし**（API と管理画面を個別に起動） | API は `apps/api/.env`、管理画面は `apps/admin/.env` | それぞれのプロセスを止めて、起動し直す |
| **CLI** | `export` した環境変数、または実行するディレクトリ（なければその親）の `.env` | 次の実行から反映される |

**Docker Compose**

- `NEXT_PUBLIC_` で始まる値などは、イメージのビルド時に画面へ埋め込まれます。`docker compose restart` や、`--build` を付けない起動では反映されません。
- `setup_win.bat`・`setup_mac.sh`・`setup_linux.sh` をもう一度実行すると、`.env` は上書きされます。自分で足した設定（Azure OpenAI の接続先など）は消えるので、先に控えを取るか、スクリプトを使わずに `.env` を直接編集してください。

**Docker なし**

- リポジトリ直下の `.env` は読まれません。
- `ADMIN_API_KEY` は 2 つのファイルで同じ値にします。違うと、管理画面から API を呼べません。
- `packages/analysis-core` の editable install（`pip install -e`）が必要です。忘れると `No module named analysis_core` で止まります。手順は [クイックスタート](../self-hosting/quickstart.md#ローカル開発dockerを使わずに起動) にあります。

**CLI**

- リポジトリの clone も editable install も要りません。PyPI から `pip install 'kouchou-ai-analysis-core[embeddings,clustering]'` で入れます。`[embeddings,clustering]` を付けないと、分析に必要なライブラリが入りません。
- 同じ名前の環境変数を `export` してあると、`.env` の値より優先されます。
- 既定では、先頭の 1000 件だけを分析します。それより多いデータを分析するときは、設定ファイルの `extraction.limit` を件数以上にしてください。一部だけで試すときは、[無作為に選ぶ](cli-quickstart.md#一部の回答で試してから全件を分析する)こともできます。

## 関連ページ

- [導入を検討する方へ](adoption-guide.md) — 費用・個人情報・相談先
- [レポートの読み方](report-reading-guide.md) — 出力（散布図・クラスタ）の読み方
- [CLI クイックスタート](cli-quickstart.md) — 分析者・研究者向け
