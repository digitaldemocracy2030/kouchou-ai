"""管理画面の操作（作成・複製・設定の編集・ダウンロード・モデル一覧・進捗）の、要求の受け渡しと失敗の返し方のテスト"""

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.repositories import cluster_repository, config_repository
from src.routers import admin_report
from src.services import report_duplicate, report_status, report_sync

ADMIN_KEY = "admin-test-key"
ADMIN = {"x-api-key": ADMIN_KEY}
USER_KEY = {**ADMIN, "x-user-api-key": "user-test-key"}
REPORT_BODY = {
    "input": "new-report",
    "question": "質問",
    "intro": "概要",
    "cluster": [3, 5],
    "model": "gpt-4o-mini",
    "workers": 1,
    "prompt": {"extraction": "ex", "initial_labelling": "il", "merge_labelling": "ml", "overview": "ov"},
    "comments": [{"id": "1", "comment": "hello"}],
}
SECRET_DETAIL = "/srv/private/path sk-secret"


@pytest.fixture
def env(tmp_path, monkeypatch):
    """保存先を一時ディレクトリに向け、状態ごとのレポートを 1 件ずつ置く。"""
    dirs = SimpleNamespace(
        configs=tmp_path / "configs",
        inputs=tmp_path / "inputs",
        outputs=tmp_path / "outputs",
        status=tmp_path / "report_status.json",
    )
    for directory in (dirs.configs, dirs.inputs, dirs.outputs):
        directory.mkdir()
    for module in (admin_report, report_duplicate, report_status, config_repository, cluster_repository):
        monkeypatch.setattr(module.settings, "ADMIN_API_KEY", ADMIN_KEY)
        monkeypatch.setattr(module.settings, "CONFIG_DIR", dirs.configs)
        monkeypatch.setattr(module.settings, "INPUT_DIR", dirs.inputs)
        monkeypatch.setattr(module.settings, "REPORT_DIR", dirs.outputs)
    reports = {
        slug: {"slug": slug, "status": status, "title": "元の題名", "description": "元の概要", "visibility": "unlisted"}
        for slug, status in {
            "ready-report": "ready",
            "failed-report": "error",
            "running-report": "processing",
            "deleted-report": "deleted",
        }.items()
    }
    dirs.status.write_text(json.dumps(reports), encoding="utf-8")
    monkeypatch.setattr(report_status, "STATE_FILE", dirs.status)
    monkeypatch.setattr(report_sync.ReportSyncService, "LOCAL_STATUS_FILE_PATH", dirs.status)
    return dirs


@pytest.fixture
def client(env):
    app = FastAPI()
    app.include_router(admin_report.router)
    return TestClient(app)


def _config(**overrides) -> dict:
    return {
        "name": "ready-report",
        "input": "ready-report",
        "question": "元の題名",
        "intro": "元の概要",
        "model": "gpt-4o-mini",
        "provider": "openai",
        "extraction": {"prompt": "ex", "workers": 1, "limit": 1},
        "hierarchical_clustering": {"cluster_nums": [5]},
        "hierarchical_initial_labelling": {"prompt": "il", "sampling_num": 30, "workers": 1},
        "hierarchical_merge_labelling": {"prompt": "ml", "sampling_num": 30, "workers": 1},
        "hierarchical_overview": {"prompt": "ov"},
        "hierarchical_aggregation": {"sampling_num": 1},
        **overrides,
    }


class TestUserApiKey:
    """画面で入力した LLM の API キーを、分析の起動に渡す（渡らないとサーバーのキーで課金される）"""

    @pytest.mark.parametrize(("headers", "expected"), [(USER_KEY, "user-test-key"), (ADMIN, None)])
    def test_create_passes_user_key(self, client, monkeypatch, headers, expected):
        launch = MagicMock()
        monkeypatch.setattr(admin_report, "launch_report_generation", launch)

        assert client.post("/admin/reports", json=REPORT_BODY, headers=headers).is_success

        report, user_api_key = launch.call_args.args
        assert (report.input, report.comments[0].comment) == ("new-report", "hello")
        assert user_api_key == expected

    @pytest.mark.parametrize(("headers", "expected"), [(USER_KEY, "user-test-key"), (ADMIN, None)])
    @pytest.mark.parametrize("source", ["ready-report", "failed-report"])
    def test_duplicate_passes_user_key(self, client, monkeypatch, headers, expected, source):
        duplicate = MagicMock(return_value="copied-report")
        monkeypatch.setattr(admin_report, "duplicate_report", duplicate)

        response = client.post(
            f"/admin/reports/{source}/duplicate", json={"overrides": {"question": "新しい題名"}}, headers=headers
        )

        assert response.is_success
        assert response.json() == {"success": True, "report": {"slug": "copied-report", "status": "processing"}}
        slug, payload, user_api_key = duplicate.call_args.args
        assert (slug, payload.overrides.question, user_api_key) == (source, "新しい題名", expected)


class TestPredefinedGroups:
    """指定カテゴリ分類の枠を、作成と複製の要求で受け取る"""

    @pytest.mark.parametrize(
        ("groups", "reason"),
        [
            ([{"description": "説明だけ"}], "Field required"),
            ([{"label": " "}], "label must not be empty"),
            ([{"id": "a", "label": "交通"}, {"id": " a ", "label": "福祉"}], "duplicate id 'a'"),
            ([{"id": "g2", "label": "交通"}, {"label": "福祉"}], "duplicate id 'g2'"),
            ([{"id": "0", "label": "交通"}], "id '0' is reserved"),
        ],
        ids=["no-label", "blank-label", "duplicate-id", "duplicate-with-automatic-id", "reserved-id"],
    )
    def test_invalid_groups_are_rejected(self, client, monkeypatch, groups, reason):
        launch = MagicMock()
        monkeypatch.setattr(admin_report, "launch_report_generation", launch)
        monkeypatch.setattr(admin_report, "duplicate_report", launch)
        options = {"predefined_groups": groups}

        responses = [
            client.post(
                "/admin/reports",
                json={**REPORT_BODY, "analysis_mode": "llm_grouping", "llm_grouping": options},
                headers=ADMIN,
            ),
            client.post(
                "/admin/reports/ready-report/duplicate",
                json={"overrides": {"llm_grouping": options}},
                headers=ADMIN,
            ),
        ]

        for response in responses:
            assert response.status_code == 422
            assert reason in response.json()["detail"][0]["msg"]
        launch.assert_not_called()


class TestLaunchFailures:
    """起動の失敗を成功扱いにせず、直せる理由（ValueError）だけを利用者に見せる"""

    @pytest.fixture(params=["launch_report_generation", "duplicate_report"])
    def request_failing_with(self, request, client, monkeypatch):
        def send(error):
            monkeypatch.setattr(admin_report, request.param, MagicMock(side_effect=error))
            if request.param == "duplicate_report":
                return client.post("/admin/reports/ready-report/duplicate", json={}, headers=ADMIN)
            return client.post("/admin/reports", json=REPORT_BODY, headers=ADMIN)

        return send

    def test_invalid_setting_returns_reason(self, request_failing_with):
        response = request_failing_with(ValueError("モデルの指定が不正です"))
        assert (response.status_code, response.json()["detail"]) == (400, "モデルの指定が不正です")

    def test_unexpected_failure_hides_details(self, request_failing_with):
        response = request_failing_with(RuntimeError(SECRET_DETAIL))
        assert response.status_code == 500
        assert SECRET_DETAIL not in response.text


@pytest.mark.parametrize(
    ("slug", "expected"),
    [("absent-report", 404), ("deleted-report", 409), ("running-report", 409), ("Bad_Slug!", 400)],
)
def test_duplicate_rejects_unusable_source(client, monkeypatch, slug, expected):
    duplicate = MagicMock()
    monkeypatch.setattr(admin_report, "duplicate_report", duplicate)

    response = client.post(f"/admin/reports/{slug}/duplicate", json={}, headers=ADMIN)

    assert response.status_code == expected
    duplicate.assert_not_called()


def test_duplicate_distinguishes_deleted_source_from_unknown(client):
    """削除済みの複製元は「見つからない」ではなく、理由の分かる 409 にする"""
    deleted = client.post("/admin/reports/deleted-report/duplicate", json={}, headers=ADMIN).json()["detail"]
    running = client.post("/admin/reports/running-report/duplicate", json={}, headers=ADMIN).json()["detail"]

    assert "deleted" in deleted
    assert deleted != running


class TestCommentsCsv:
    def test_downloads_the_requested_report(self, client, env):
        for slug in ("ready-report", "failed-report"):
            (env.outputs / slug).mkdir()
            (env.outputs / slug / "final_result_with_comments.csv").write_text(f"comment\n{slug}\n", encoding="utf-8")

        response = client.get("/admin/comments/ready-report/csv", headers=ADMIN)

        assert response.status_code == 200
        assert response.text == "comment\nready-report\n"
        assert response.headers["content-type"].startswith("text/csv")
        assert 'filename="kouchou_ready-report.csv"' in response.headers["content-disposition"]

    def test_missing_csv_is_404(self, client):
        assert client.get("/admin/comments/ready-report/csv", headers=ADMIN).status_code == 404

    @pytest.mark.parametrize("path", ["/admin/comments/linked/csv", "/admin/reports/linked/json"])
    def test_link_to_outside_is_not_served(self, client, env, tmp_path, path):
        """レポートの置き場の外を指すリンクの中身は返さない"""
        outside = tmp_path / "private"
        outside.mkdir()
        for name in ("final_result_with_comments.csv", "hierarchical_result.json"):
            (outside / name).write_text("PRIVATE", encoding="utf-8")
        (env.outputs / "linked").symlink_to(outside, target_is_directory=True)

        response = client.get(path, headers=ADMIN)

        assert response.status_code == 400
        assert "PRIVATE" not in response.text


class TestReportConfig:
    URL = "/admin/reports/ready-report/config"

    def test_update_saves_title_to_config_and_list(self, client, env, monkeypatch):
        """題名の変更を、再集計に使う設定と、レポート一覧の両方に保存する"""
        config_path = env.configs / "ready-report.json"
        config_path.write_text(json.dumps(_config()), encoding="utf-8")
        seen_at_aggregation = []

        def aggregate(slug):
            seen_at_aggregation.append((slug, json.loads(config_path.read_text(encoding="utf-8"))["question"]))
            return True

        monkeypatch.setattr(admin_report, "execute_aggregation", aggregate)

        response = client.patch(self.URL, json={"question": "新しい題名"}, headers=ADMIN)

        assert response.status_code == 200
        body = response.json()
        assert body["success"] is True
        assert (body["report"]["title"], body["report"]["description"]) == ("新しい題名", "元の概要")
        assert seen_at_aggregation == [("ready-report", "新しい題名")]
        saved = json.loads(env.status.read_text(encoding="utf-8"))
        assert saved["ready-report"]["title"] == "新しい題名"
        assert saved["failed-report"]["title"] == "元の題名"

    def test_aggregation_failure_does_not_change_the_list(self, client, env, monkeypatch):
        (env.configs / "ready-report.json").write_text(json.dumps(_config()), encoding="utf-8")
        monkeypatch.setattr(admin_report, "execute_aggregation", lambda slug: False)

        response = client.patch(self.URL, json={"question": "新しい題名"}, headers=ADMIN)

        assert response.status_code == 500
        assert json.loads(env.status.read_text(encoding="utf-8"))["ready-report"]["title"] == "元の題名"

    def test_update_of_unknown_report_is_404(self, client, env, monkeypatch):
        (env.configs / "absent-report.json").write_text(json.dumps(_config()), encoding="utf-8")
        monkeypatch.setattr(admin_report, "execute_aggregation", lambda slug: True)

        response = client.patch("/admin/reports/absent-report/config", json={"question": "x"}, headers=ADMIN)

        assert response.status_code == 404

    def test_get_returns_only_sections_of_the_analysis_mode(self, client, env):
        """再利用の画面が読む設定に、その分析方式で使わない項目を混ぜない"""
        (env.configs / "ready-report.json").write_text(json.dumps(_config()), encoding="utf-8")

        response = client.get(self.URL, headers=ADMIN)

        assert response.status_code == 200
        config = response.json()["config"]
        assert (config["question"], config["analysis_mode"]) == ("元の題名", "hierarchical")
        assert config["hierarchical_clustering"] == {"cluster_nums": [5]}
        assert "llm_grouping" not in config

    def test_get_fills_sample_size_used_by_old_llm_grouping_report(self, client, env):
        """サンプル数を記録していない古いレポートは、今の既定値（200）でなく作成当時の 80 を返す"""
        config = _config(analysis_mode="llm_grouping", llm_grouping={"group_count": 6})
        (env.configs / "ready-report.json").write_text(json.dumps(config), encoding="utf-8")

        returned = client.get(self.URL, headers=ADMIN).json()["config"]

        assert returned["llm_grouping"]["group_count"] == 6
        assert returned["llm_grouping"]["discovery_sample_size"] == 80
        assert "hierarchical_clustering" not in returned

    @pytest.mark.parametrize(
        "groups",
        [[{"id": "traffic", "label": "交通", "description": "道路と鉄道"}, {"label": "福祉"}], ["交通", "福祉"]],
    )
    def test_get_returns_predefined_groups(self, client, env, groups):
        """再利用の画面が、CLI で作ったものも含めて、指定したカテゴリを読める"""
        options = {"predefined_groups": groups, "other_group_label": "そのほか"}
        config = _config(analysis_mode="llm_grouping", llm_grouping=options)
        (env.configs / "ready-report.json").write_text(json.dumps(config), encoding="utf-8")

        returned = client.get(self.URL, headers=ADMIN).json()["config"]["llm_grouping"]

        assert {key: returned[key] for key in options} == options

    def test_get_distinguishes_missing_and_broken_config(self, client, env):
        assert client.get(self.URL, headers=ADMIN).status_code == 404
        (env.configs / "ready-report.json").write_text("{broken", encoding="utf-8")
        assert client.get(self.URL, headers=ADMIN).status_code == 400


def test_cluster_label_update_reaches_csv_and_cache(client, env, monkeypatch):
    """意見グループ名の変更を CSV に書き、そのレポートの公開ページのキャッシュを消す"""
    labels = env.outputs / "ready-report" / "hierarchical_merge_labels.csv"
    labels.parent.mkdir()
    labels.write_text("level,id,label,description,value,parent\n1,1_1,旧,旧説明,3,0\n1,1_2,他,他説明,2,0\n", "utf-8")
    invalidate = MagicMock()
    monkeypatch.setattr(admin_report, "execute_aggregation", lambda slug: True)
    monkeypatch.setattr(admin_report, "invalidate_report_cache", invalidate)

    body = {"id": "1_1", "label": "新", "description": "新説明"}
    response = client.patch("/admin/reports/ready-report/cluster-label", json=body, headers=ADMIN)

    assert response.status_code == 200
    clusters = client.get("/admin/reports/ready-report/cluster-labels", headers=ADMIN).json()["clusters"]
    assert [(c["id"], c["label"], c["description"]) for c in clusters] == [
        ("1_1", "新", "新説明"),
        ("1_2", "他", "他説明"),
    ]
    invalidate.assert_called_once_with("ready-report")


class TestModels:
    def test_address_of_local_llm_is_passed(self, client, monkeypatch):
        models = [{"value": "llama3", "label": "llama3"}]
        fetch = AsyncMock(return_value=models)
        monkeypatch.setattr(admin_report, "get_models_by_provider", fetch)

        response = client.get("/admin/models?provider=local&address=127.0.0.1:1234", headers=ADMIN)

        assert (response.status_code, response.json()) == (200, models)
        fetch.assert_awaited_once_with("local", "127.0.0.1:1234")

    def test_failures_are_not_an_empty_list(self, client, monkeypatch):
        monkeypatch.setattr(
            admin_report, "get_models_by_provider", AsyncMock(side_effect=ValueError("アドレスが不正です"))
        )
        response = client.get("/admin/models?provider=local", headers=ADMIN)
        assert (response.status_code, response.json()["detail"]) == (400, "アドレスが不正です")

        monkeypatch.setattr(admin_report, "get_models_by_provider", AsyncMock(side_effect=RuntimeError(SECRET_DETAIL)))
        response = client.get("/admin/models?provider=openai", headers=ADMIN)
        assert response.status_code == 500
        assert SECRET_DETAIL not in response.text


def test_verify_sends_a_minimal_chat_with_the_provider_model(client, monkeypatch):
    """モデル未指定の接続確認は、プロバイダーごとの呼び方のモデル名と、実際の会話の形で送る"""
    from analysis_core.services import llm

    request = MagicMock(return_value=("ok", 0, 0, 0))
    monkeypatch.setattr(llm, "request_to_chat_ai", request)

    assert client.get("/admin/environment/verify?provider=openrouter", headers=ADMIN).json()["success"] is True

    sent = request.call_args.kwargs
    # OpenRouter のモデル名は「提供元/モデル名」
    assert sent["model"].startswith("openai/")
    assert [set(m) for m in sent["messages"]] == [{"role", "content"}] * 2
    assert [m["role"] for m in sent["messages"]] == ["system", "user"]
    assert all(m["content"] for m in sent["messages"])


class TestProgress:
    """管理画面のポーリングに返す進捗（hierarchical_status.json を実際に読む）"""

    @pytest.fixture
    def progress(self, client, env):
        directory = env.outputs / "running-report"
        directory.mkdir()

        def read(status: dict, log: bytes | None = None) -> dict:
            (directory / "hierarchical_status.json").write_text(json.dumps(status), encoding="utf-8")
            if log is not None:
                (directory / "analysis.log").write_bytes(log)
            response = client.get("/admin/reports/running-report/status/step-json", headers=ADMIN)
            assert response.status_code == 200
            return response.json()

        return read

    def test_running_step_and_cost(self, progress):
        body = progress({"status": "running", "current_job": "embedding", "estimated_cost": 0.12})
        assert (body["status"], body["current_step"], body["estimated_cost"]) == ("running", "embedding", 0.12)

    def test_completed_is_reported_even_if_last_job_remains(self, progress):
        """完了を返さないと、管理画面がポーリングを続ける"""
        body = progress({"status": "completed", "current_job": "hierarchical_aggregation"})
        assert (body["status"], body["current_step"]) == ("completed", "completed")

    @pytest.mark.parametrize("status", [{}, {"current_job": ""}])
    def test_not_started_yet_is_loading(self, progress, status):
        body = progress(status)
        assert (body["status"], body["current_step"]) == ("running", "loading")

    def test_unreadable_status_stops_as_error(self, progress):
        body = progress(["not", "an", "object"])  # type: ignore[arg-type]
        assert (body["status"], body["current_step"]) == ("error", "error")

    def test_error_log_shows_the_end_even_with_broken_bytes(self, progress):
        """長いログは原因の出る末尾を返し、読めない文字があっても表示をあきらめない"""
        error = {"status": "error", "current_job": "embedding", "error_log_path": "/other/place/analysis.log"}
        log = "開始行\n".encode() + b"\xff\n" + b"x" * 10000 + "\n原因: 接続失敗".encode()

        excerpt = progress(error, log)["error_log_excerpt"]

        assert excerpt.endswith("原因: 接続失敗")
        assert "開始行" not in excerpt
        assert len(excerpt) == admin_report.MAX_ERROR_LOG_CHARS
        assert "開始行" in progress(error, "開始行\n".encode() + b"\xff\nend")["error_log_excerpt"]

    def test_recorded_excerpt_is_preferred(self, progress):
        error = {"status": "error", "error_log_path": "analysis.log", "error_log_excerpt": "記録済みの抜粋"}
        assert progress(error, b"other")["error_log_excerpt"] == "記録済みの抜粋"
