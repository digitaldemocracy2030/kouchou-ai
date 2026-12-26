"""レポート作成者のメタデータ・画像（/meta/*）のテスト"""

import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.routers import meta

DEFAULT_METADATA = {
    "reporter": "未設定ユーザー",
    "message": "未設定です",
    "webLink": "https://default.example.com/",
    "privacyLink": "https://default.example.com/privacy",
    "termsLink": "https://default.example.com/terms",
    "brandColor": "#111111",
}
CUSTOM_METADATA = {
    "reporter": "ある市の広聴課",
    "message": "ご意見をまとめました",
    "webLink": "https://city.example.com/",
    "privacyLink": "https://city.example.com/privacy",
    "termsLink": "https://city.example.com/terms",
    "brandColor": "#2577B1",
}
METADATA_URLS = ["/meta", "/meta/metadata.json"]
IMAGES = ["reporter.png", "icon.png", "ogp.png"]


@pytest.fixture
def meta_dirs(tmp_path, monkeypatch):
    custom, default = tmp_path / "custom", tmp_path / "default"
    custom.mkdir()
    default.mkdir()
    (default / "metadata.json").write_text(json.dumps(DEFAULT_METADATA), encoding="utf-8")
    for name in IMAGES:
        (default / name).write_bytes(f"default {name}".encode())
    monkeypatch.setattr(meta, "CUSTOM_META_DIR", custom)
    monkeypatch.setattr(meta, "DEFAULT_META_DIR", default)
    return custom, default


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(meta.router)
    return TestClient(app)


@pytest.mark.parametrize("url", METADATA_URLS)
def test_custom_metadata_is_returned_in_full(client, meta_dirs, url):
    """運営者が置いたメタデータは、リンクを含めてすべて返す"""
    custom, _ = meta_dirs
    (custom / "metadata.json").write_text(json.dumps(CUSTOM_METADATA, ensure_ascii=False), encoding="utf-8")

    response = client.get(url)

    assert response.status_code == 200
    assert response.json() == {**CUSTOM_METADATA, "isDefault": False}


@pytest.mark.parametrize("url", METADATA_URLS)
def test_custom_metadata_is_recognized_wherever_it_is_deployed(client, meta_dirs, monkeypatch, tmp_path, url):
    """配置先のパスに default という語が入っていても、運営者のリンクを消さない"""
    custom = tmp_path / "default-site" / "custom"
    custom.mkdir(parents=True)
    (custom / "metadata.json").write_text(json.dumps(CUSTOM_METADATA, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(meta, "CUSTOM_META_DIR", custom)

    assert client.get(url).json() == {**CUSTOM_METADATA, "isDefault": False}


@pytest.mark.parametrize("url", METADATA_URLS)
def test_unset_metadata_hides_links(client, meta_dirs, url):
    """未設定の環境では、見本のリンク（プライバシーポリシーなど）を本物のように返さない"""
    response = client.get(url)

    assert response.status_code == 200
    assert response.json() == {
        "reporter": DEFAULT_METADATA["reporter"],
        "message": DEFAULT_METADATA["message"],
        "brandColor": DEFAULT_METADATA["brandColor"],
        "webLink": None,
        "privacyLink": None,
        "termsLink": None,
        "isDefault": True,
    }


@pytest.mark.parametrize("url", METADATA_URLS)
def test_missing_metadata_files_return_empty_metadata(client, meta_dirs, url):
    """運営者のファイルも見本も無いときは、エラーにせず未設定として返す"""
    _, default = meta_dirs
    (default / "metadata.json").unlink()

    response = client.get(url)

    assert response.status_code == 200
    assert response.json() == {**dict.fromkeys(CUSTOM_METADATA), "isDefault": True}


@pytest.mark.parametrize("url", METADATA_URLS)
def test_broken_metadata_is_an_error(client, meta_dirs, url):
    """運営者のメタデータが壊れているとき、見本の内容で黙って代用しない"""
    custom, _ = meta_dirs
    (custom / "metadata.json").write_text("{broken", encoding="utf-8")

    response = client.get(url)

    assert response.status_code == 500
    assert response.json()["detail"]


@pytest.mark.parametrize("name", IMAGES)
def test_custom_image_takes_precedence(client, meta_dirs, name):
    custom, _ = meta_dirs
    (custom / name).write_bytes(f"custom {name}".encode())

    response = client.get(f"/meta/{name}")

    assert response.status_code == 200
    assert response.content == f"custom {name}".encode()


@pytest.mark.parametrize("name", ["icon.png", "ogp.png"])
def test_unset_icon_and_ogp_fall_back_to_bundled_image(client, meta_dirs, name):
    response = client.get(f"/meta/{name}")

    assert response.status_code == 200
    assert response.content == f"default {name}".encode()


def test_unset_reporter_image_is_not_replaced_by_bundled_image(client, meta_dirs):
    """作成者の画像は、未設定なら見本を出さずに 204 を返す"""
    response = client.get("/meta/reporter.png")

    assert response.status_code == 204
    assert response.content == b""
