#!/usr/bin/env python3
"""既存レポートの hierarchical_result.json / hierarchical_status.json から非公開キーを取り除く（レポートは温存）。

PR #868 (2026-05-29 merge、v4.1.0 に含まれる) から PR #1136 の修正までの間に生成・再集計されたレポートでは、
``config.user_api_key``（管理画面で入力したユーザー API キー）、サーバー内部パス
（``_output_base_dir`` などの ``_`` 始まりのキー）、前回 status の ``error_stack_trace`` が
hierarchical_result.json に書き出されていた。

また抽出・意見分類の実行中は hierarchical_status.json にも ``user_api_key`` が書かれ、
異常終了するとそのまま残っていた。

このスクリプトは hierarchical_result.json の ``config`` 配下からそれらのキーだけを再帰的に削除し、
意見・クラスタ・ラベル・概要などレポートの中身には触れない。hierarchical_status.json からは
``user_api_key`` だけを削除する（内部パスやスタックトレースは実行状態として残す）。
再生成や LLM の再実行は行わない。

API サーバーのコンテナ（作業ディレクトリ apps/api）で実行する想定:

    # 1. 確認だけ（既定。ファイルは変更しない）
    python scripts/scrub_report_secrets.py

    # 2. 修正する。元ファイルは --backup-dir に退避（キーを含むので扱いに注意）
    python scripts/scrub_report_secrets.py --apply --backup-dir /secure/place

    # 3. 修正後のファイルをストレージ（Azure Blob 等）へ上書きし、公開ビューアのキャッシュを破棄
    python scripts/scrub_report_secrets.py --apply --backup-dir /secure/place --sync-storage --revalidate

--report-dir を省略すると、API の設定（src.config.settings.REPORT_DIR）を使う。
--slug で対象を絞れる（複数指定可）。

注意:
- ストレージを使う構成では、起動時にストレージからレポートをダウンロードする。
  --sync-storage を付けないと、再起動時に修正前のファイルで上書きされる。
- --sync-storage は、修正が要らなかったファイルも含めて対象をすべて上書きする。付け忘れたときや、
  アップロードに失敗して [ERROR] が出たときは、付けて再実行すればストレージも直る。
- 静的書き出し（ZIP）や管理画面からダウンロード済みの JSON は、このスクリプトでは直せない。
- 漏れたキーそのものは、利用者に無効化・再発行してもらう必要がある。
- --revalidate は公開ビューアの応答（HTTP 200）を確かめ、失敗したら [ERROR] として終了コード 1 を返す。
  そのときファイルは修正済みなので、再実行しても対象にならない。REVALIDATE_URL / REVALIDATE_SECRET を
  確かめたうえで、公開ビューアの URL を check_report_secret_leak.py で確認すること
  （古い版の公開ビューアは、破棄後の最初のアクセスでまだ古いページを返すことがある）。
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any

NON_PUBLIC_CONFIG_KEYS = {"user_api_key", "error_stack_trace"}
STATUS_SECRET_KEYS = {"user_api_key"}
RESULT_FILE = "hierarchical_result.json"
# 公開用のホワイトリスト版（analysis_core.public_result）。config の形は結果ファイルと同じなので同じ scrubber で扱う
PUBLIC_RESULT_FILE = "public_result.json"
STATUS_FILE = "hierarchical_status.json"
REMOTE_REPORT_DIR_PREFIX = "outputs"  # src.services.report_sync.ReportSyncService と同じ
REVALIDATE_TIMEOUT_SECONDS = 10


def _is_non_public(key: Any) -> bool:
    return isinstance(key, str) and (key.startswith("_") or key in NON_PUBLIC_CONFIG_KEYS)


def _is_status_secret(key: Any) -> bool:
    return key in STATUS_SECRET_KEYS


def scrub_config(obj: Any, path: str = "config", is_removed=_is_non_public) -> tuple[Any, list[str]]:
    """非公開キーを除いたコピーと、削除したキーの JSON パス一覧を返す。"""
    removed: list[str] = []
    if isinstance(obj, dict):
        cleaned = {}
        for key, value in obj.items():
            child = f"{path}.{key}"
            if is_removed(key):
                removed.append(child)
                continue
            cleaned[key], sub = scrub_config(value, child, is_removed)
            removed += sub
        return cleaned, removed
    if isinstance(obj, list):
        cleaned_list = []
        for i, item in enumerate(obj):
            cleaned_item, sub = scrub_config(item, f"{path}[{i}]", is_removed)
            cleaned_list.append(cleaned_item)
            removed += sub
        return cleaned_list, removed
    return obj, removed


def scrub_result(result: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """result の config だけを書き換える。config 以外のキーと順序はそのまま。"""
    config = result.get("config")
    if not isinstance(config, dict):
        return result, []
    cleaned, removed = scrub_config(config)
    if not removed:
        return result, []
    return {**result, "config": cleaned}, removed


def scrub_status(status: Any) -> tuple[Any, list[str]]:
    """status からユーザー API キーだけを再帰的に除く。"""
    if not isinstance(status, dict):
        return status, []
    cleaned, removed = scrub_config(status, "$", _is_status_secret)
    if not removed:
        return status, []
    return cleaned, removed


SCRUBBERS = {RESULT_FILE: scrub_result, PUBLIC_RESULT_FILE: scrub_result, STATUS_FILE: scrub_status}


def _atomic_write_json(path: Path, data: dict[str, Any]) -> None:
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
        os.chmod(tmp, path.stat().st_mode & 0o777)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise


def _add_api_to_sys_path() -> None:
    """API の ``src`` パッケージを import できるよう、作業ディレクトリ（apps/api）を sys.path に足す。

    ``python scripts/scrub_report_secrets.py`` では sys.path[0] が scripts/ になり、``src`` が見つからない。
    """
    cwd = str(Path.cwd())
    if cwd not in sys.path:
        sys.path.insert(0, cwd)


def _revalidate_report_cache(slug: str) -> None:
    """公開ビューアのキャッシュ破棄を要求し、成功（HTTP 200）しなければ例外を投げる。

    API の invalidate_report_cache は失敗をログに出すだけで呼び出し元に伝えないので、ここでは直接呼ぶ。
    """
    import requests  # type: ignore

    from src.config import settings  # type: ignore

    response = requests.post(
        settings.REVALIDATE_URL,
        json={"tag": f"report-{slug}", "secret": settings.REVALIDATE_SECRET},
        timeout=REVALIDATE_TIMEOUT_SECONDS,
        headers={"Content-Type": "application/json"},
    )
    if response.status_code != 200:
        raise RuntimeError(f"公開ビューアが HTTP {response.status_code} を返しました")


def _default_report_dir() -> Path | None:
    try:
        _add_api_to_sys_path()
        from src.config import settings  # type: ignore

        return Path(settings.REPORT_DIR)
    except Exception:
        return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument(
        "--report-dir", type=Path, help="レポートの親ディレクトリ（<dir>/<slug>/hierarchical_result.json など）"
    )
    parser.add_argument("--slug", action="append", default=[], help="対象 slug（複数指定可。省略時は全件）")
    parser.add_argument("--apply", action="store_true", help="実際に書き換える（省略時は確認のみ）")
    parser.add_argument("--backup-dir", type=Path, help="--apply 時の元ファイル退避先（レポートディレクトリの外）")
    parser.add_argument("--no-backup", action="store_true", help="退避せずに書き換える")
    parser.add_argument("--sync-storage", action="store_true", help="対象のファイルをすべて API のストレージへ上書き")
    parser.add_argument("--revalidate", action="store_true", help="公開ビューアのキャッシュを破棄（REVALIDATE_URL）")
    args = parser.parse_args(argv)

    report_dir = args.report_dir or _default_report_dir()
    if report_dir is None or not report_dir.is_dir():
        parser.error("--report-dir を指定してください（API の設定から REPORT_DIR を取得できませんでした）")
    report_dir = report_dir.resolve()

    if args.apply and not args.no_backup:
        if args.backup_dir is None:
            parser.error("--apply には --backup-dir（または --no-backup）が必要です")
        backup_root = args.backup_dir.resolve()
        if backup_root == report_dir or report_dir in backup_root.parents:
            # レポートディレクトリ内の .json はストレージ同期の対象になるため、キー入りの退避ファイルを置かない
            parser.error("--backup-dir はレポートディレクトリの外にしてください")
        backup_root = backup_root / datetime.now().strftime("%Y%m%d-%H%M%S")

    if (args.sync_storage or args.revalidate) and not args.apply:
        parser.error("--sync-storage / --revalidate は --apply と一緒に指定してください")

    storage = None
    if args.sync_storage or args.revalidate:
        # --report-dir を指定すると _default_report_dir() を通らないので、ここでも足す
        _add_api_to_sys_path()
        try:
            import src.config  # type: ignore  # noqa: F401
        except ModuleNotFoundError as e:
            parser.error(f"API の src を import できません（{e}）。apps/api（src/ がある場所）で実行してください")
    if args.sync_storage:
        from src.services.storage import get_storage_service  # type: ignore

        storage = get_storage_service()

    paths: list[Path] = []
    if args.slug:
        for s in args.slug:
            # status は結果ファイルの無い実行中・異常終了のレポートにもあるので、存在するものを対象にする
            found = [report_dir / s / name for name in SCRUBBERS if (report_dir / s / name).exists()]
            paths += found or [report_dir / s / RESULT_FILE]
    else:
        for name in SCRUBBERS:
            paths += sorted(report_dir.glob(f"*/{name}"))

    affected = 0
    failed = 0
    for path in paths:
        slug = path.parent.name
        name = path.name
        target = slug if name == RESULT_FILE else f"{slug}/{name}"
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as e:
            print(f"[ERROR] {target}: 読み込めません: {e}")
            failed += 1
            continue
        cleaned, removed = SCRUBBERS[name](data)
        if removed:
            affected += 1
            has_key = any(p.endswith(".user_api_key") for p in removed)
            label = "LEAK " if has_key else "PATH "
            print(f"[{label}] {target}: {', '.join(removed)}")
        else:
            print(f"[OK]    {target}")
        if not args.apply:
            continue
        if removed:
            try:
                if not args.no_backup:
                    dest = backup_root / slug / name
                    dest.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                    shutil.copy2(path, dest)
                    os.chmod(dest, 0o600)
                _atomic_write_json(path, cleaned)
            except Exception as e:
                print(f"[ERROR] {target}: {e}")
                failed += 1
                continue
            print("          -> 修正済み")
        if storage is not None:
            # 前回アップロードに失敗した・--sync-storage を付けずに直した場合、ストレージにだけキーが残っている。
            # ローカルのファイルからは見分けられないので、修正が要らなかったファイルも上書きする
            remote = f"{REMOTE_REPORT_DIR_PREFIX}/{slug}/{name}"
            try:
                if storage.upload_file(str(path), remote) is False:
                    raise RuntimeError("アップロードできませんでした")
                print(f"          -> ストレージへ反映: {remote}")
            except Exception as e:
                print(
                    f"[ERROR] {target}: ストレージへの反映に失敗（修正前のファイルが残っている可能性があります。"
                    f"--sync-storage を付けて再実行してください）: {remote}: {e}"
                )
                failed += 1
        if not removed:
            continue
        if args.revalidate and name == RESULT_FILE:
            try:
                _revalidate_report_cache(slug)
            except Exception as e:
                print(f"[ERROR] {target}: キャッシュ破棄に失敗（ファイルは修正済み）: {e}")
                failed += 1
                continue
            print(
                "          -> キャッシュを破棄（公開ビューアの URL を check_report_secret_leak.py で確認してください）"
            )

    mode = "修正" if args.apply else "確認のみ（--apply で修正）"
    print(f"\n{mode}: 対象 {len(paths)} 件 / 要修正 {affected} 件 / エラー {failed} 件")
    if args.apply and not args.no_backup and affected:
        print(f"元ファイルの退避先: {backup_root}（API キーを含むため、確認後に安全に削除してください）")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
