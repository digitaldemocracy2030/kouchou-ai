"""同じコミットで動いた PR の workflow がすべて成功したかを、1 つのチェックにまとめる。

多くの workflow は paths で絞ってあり、動かなかったものを必須チェックにすると PR が待ち続けて
merge できない。このスクリプトは「動いたものは全部成功したか」を見るので、必須にできる。
使い方は .github/workflows/merge-gate.yml。
"""

import json
import os
import subprocess
import sys
import time

PASSED = {"success", "skipped", "neutral"}
POLL_SECONDS = 15
TIMEOUT_SECONDS = 40 * 60


def judge(runs: list[dict], own_path: str) -> tuple[list[str], list[str]]:
    """(まだ終わっていない workflow, 失敗した workflow) を返す。同じ workflow は最新の実行だけを見る。"""
    latest: dict[int, dict] = {}
    for run in runs:
        if run["path"] == own_path:
            continue
        workflow_id = run["workflow_id"]
        if workflow_id not in latest or run["run_number"] > latest[workflow_id]["run_number"]:
            latest[workflow_id] = run
    pending = [run["name"] for run in latest.values() if run["status"] != "completed"]
    failed = [
        f"{run['name']} ({run['conclusion']}) {run['html_url']}"
        for run in latest.values()
        if run["status"] == "completed" and run["conclusion"] not in PASSED
    ]
    return sorted(pending), sorted(failed)


def workflow_runs(query: str) -> list[dict]:
    command = ["gh", "api", "--paginate", query, "--jq", ".workflow_runs[]"]
    result = subprocess.run(command, check=True, capture_output=True, text=True)
    return [json.loads(line) for line in result.stdout.splitlines()]


def main() -> int:
    repo = os.environ["GITHUB_REPOSITORY"]
    # 例: owner/repo/.github/workflows/merge-gate.yml@refs/pull/1/merge
    own_path = os.environ["GITHUB_WORKFLOW_REF"].split("@")[0].removeprefix(f"{repo}/")
    query = f"repos/{repo}/actions/runs?event=pull_request&head_sha={os.environ['HEAD_SHA']}&per_page=100"
    deadline = time.monotonic() + TIMEOUT_SECONDS
    quiet = 0
    while time.monotonic() < deadline:
        try:
            runs = workflow_runs(query)
        except subprocess.CalledProcessError as error:
            # 一時的な API の失敗では落とさず、時間切れまで読み直す
            print(f"実行の一覧を読めませんでした: {error.stderr}", flush=True)
            quiet = 0
            time.sleep(POLL_SECONDS)
            continue
        pending, failed = judge(runs, own_path)
        if failed:
            print("失敗した workflow があります。直すか再実行した後、この merge-gate も再実行してください。")
            print("\n".join(f"- {name}" for name in failed))
            return 1
        # workflow の登録が遅れることがあるので、2 回続けて全部終わっているのを見てから通す
        quiet = 0 if pending else quiet + 1
        if quiet >= 2:
            print("動いた workflow はすべて成功しました。")
            return 0
        print(f"待っています: {', '.join(pending) or '(登録の遅れがないかを確認中)'}", flush=True)
        time.sleep(POLL_SECONDS)
    print("時間切れです。終わっていない workflow があります。")
    return 1


if __name__ == "__main__":
    sys.exit(main())
