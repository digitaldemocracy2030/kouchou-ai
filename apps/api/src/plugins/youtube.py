"""
YouTube input plugin for fetching video comments.

This plugin requires a YouTube Data API v3 key to function.
The API key must be set in the YOUTUBE_API_KEY environment variable.

Usage:
    1. Enable the YouTube Data API v3 in Google Cloud Console
    2. Create an API key
    3. Set YOUTUBE_API_KEY environment variable
    4. The plugin will become available in the admin UI
"""

import json
import logging
import re
from typing import Any
from urllib.parse import parse_qs, urlparse

import httpx
import polars as pl

from src.plugins.base import InputPlugin, PluginManifest, PluginSetting, SettingType
from src.plugins.registry import PluginRegistry

logger = logging.getLogger("uvicorn")

YOUTUBE_API_BASE_URL = "https://www.googleapis.com/youtube/v3"
YOUTUBE_API_TIMEOUT_SECONDS = 30.0


class YouTubeAPIError(Exception):
    """YouTube Data API がエラーを返した（HTTP status と応答本文を持つ）。"""

    def __init__(self, status: int, content: bytes):
        self.status = status
        self.content = content
        try:
            self.reason = str(json.loads(content.decode("utf-8"))["error"]["message"])
        except (ValueError, KeyError, TypeError):
            self.reason = ""
        super().__init__(f"YouTube API error (HTTP {status}): {self.reason}")


def _new_http_client(api_key: str, **kwargs: Any) -> httpx.Client:
    # キーは URL の key= ではなくヘッダーで送り、エラー文やログに出る URL にキーを載せない
    return httpx.Client(
        base_url=YOUTUBE_API_BASE_URL,
        headers={"X-Goog-Api-Key": api_key},
        timeout=YOUTUBE_API_TIMEOUT_SECONDS,
        **kwargs,
    )


def _api_get(client: httpx.Client, resource: str, **params: Any) -> dict[str, Any]:
    """YouTube Data API の list 系を 1 ページ分呼ぶ。失敗は YouTubeAPIError で返す。"""
    try:
        response = client.get(f"/{resource}", params=params)
    except httpx.HTTPError:
        # 接続失敗・タイムアウトなど。httpx の例外は連鎖させない
        raise ValueError("YouTube APIに接続できませんでした。時間をおいて再実行してください。") from None
    if response.status_code >= 400:
        raise YouTubeAPIError(response.status_code, response.content)
    return response.json()


def _paginate(client: httpx.Client, resource: str, **params: Any):
    """nextPageToken をたどって、1 ページずつ応答を返す。"""
    page_token = None
    while True:
        page_params = {**params, "pageToken": page_token} if page_token else params
        response = _api_get(client, resource, **page_params)
        yield response
        page_token = response.get("nextPageToken")
        if not page_token:
            return


def _describe_http_error(e: YouTubeAPIError, api_key: str) -> str:
    """Build a user-facing message from a YouTubeAPIError.

    Use only the status and reason, and mask the key in case it appears.
    """
    status = e.status
    reason = e.reason
    message = f"YouTube APIエラー (HTTP {status})"
    if reason:
        message += f": {reason}"
    if api_key:
        message = message.replace(api_key, "***")
    return message


# YouTube URL patterns
VIDEO_PATTERNS = [
    r"(?:youtube\.com/watch\?v=|youtu\.be/)([a-zA-Z0-9_-]{11})",
    r"youtube\.com/embed/([a-zA-Z0-9_-]{11})",
    r"youtube\.com/v/([a-zA-Z0-9_-]{11})",
]
PLAYLIST_PATTERN = r"youtube\.com/playlist\?list=([a-zA-Z0-9_-]+)"

# クォータ・レート制限を表す YouTube Data API の reason
QUOTA_REASONS = {"quotaExceeded", "dailyLimitExceeded", "rateLimitExceeded", "userRateLimitExceeded"}
# その動画に固有の失敗を表す reason（プレイリスト取り込みでは、その動画だけを飛ばしてよい）
VIDEO_SPECIFIC_REASONS = {"commentsDisabled", "videoNotFound", "commentThreadNotFound"}


class YouTubeVideoSkippableError(ValueError):
    """その動画に固有の失敗（コメント無効・動画が無いなど）。プレイリストでは飛ばして続ける。"""


def _http_error_reasons(error: YouTubeAPIError) -> list[tuple[str, str]]:
    """エラー応答の本文から (reason, domain) の一覧を取り出す。"""
    try:
        data = json.loads(error.content.decode("utf-8"))
        errors = data["error"].get("errors", [])
    except (AttributeError, ValueError, KeyError, TypeError):
        return []
    if not isinstance(errors, list):
        return []
    return [(str(item.get("reason", "")), str(item.get("domain", ""))) for item in errors if isinstance(item, dict)]


def _error_from_http_error(error: YouTubeAPIError, video_id: str, api_key: str = "") -> ValueError:
    """YouTubeAPIError を、status と reason から決めた利用者向けの文言の例外に変える。"""
    status = error.status
    reasons = _http_error_reasons(error)
    reason_names = {reason for reason, _ in reasons}

    if status == 429 or reason_names & QUOTA_REASONS:
        return ValueError(
            "YouTube APIの利用上限（クォータまたはレート制限）に達したため、取り込みを中止しました。"
            "時間をおいて再実行してください。"
        )
    if isinstance(status, int) and status >= 500:
        return ValueError(
            f"YouTube APIが一時的にエラーを返したため（HTTP {status}）、取り込みを中止しました。"
            "時間をおいて再実行してください。"
        )
    if "commentsDisabled" in reason_names:
        return YouTubeVideoSkippableError(f"この動画はコメントが無効になっています: {video_id}")
    if status == 404 or reason_names & VIDEO_SPECIFIC_REASONS:
        return YouTubeVideoSkippableError(f"動画が見つかりません: {video_id}")
    # 非公開・メンバー限定などで、その動画のコメントだけを読めない場合
    if any(reason == "forbidden" and domain.startswith("youtube.") for reason, domain in reasons):
        return YouTubeVideoSkippableError(f"この動画のコメントを取得する権限がありません: {video_id}")
    if status == 403:
        return ValueError("YouTube APIへのアクセスが拒否されました。APIキーの設定を確認してください。")
    return ValueError(f"{_describe_http_error(error, api_key)}（動画 {video_id} のコメントを取得できませんでした）")


def parse_youtube_url(url: str) -> tuple[str | None, str | None]:
    """
    Extract video ID and/or playlist ID from a YouTube URL.

    Args:
        url: YouTube URL

    Returns:
        Tuple of (video_id, playlist_id), either may be None
    """
    video_id = None
    playlist_id = None

    # Try video patterns
    for pattern in VIDEO_PATTERNS:
        match = re.search(pattern, url)
        if match:
            video_id = match.group(1)
            break

    # Check for playlist in URL parameters
    parsed = urlparse(url)
    params = parse_qs(parsed.query)
    if "list" in params:
        playlist_id = params["list"][0]

    # Also try direct playlist URL pattern
    if not playlist_id:
        match = re.search(PLAYLIST_PATTERN, url)
        if match:
            playlist_id = match.group(1)

    return video_id, playlist_id


@PluginRegistry.register
class YouTubePlugin(InputPlugin):
    """
    Input plugin for YouTube video comments.

    Fetches comments from YouTube videos using the YouTube Data API v3.
    Supports both single videos and playlists.
    """

    manifest = PluginManifest(
        id="youtube",
        name="YouTube",
        description="YouTubeの動画コメントを取得します。",
        version="1.0.0",
        icon="youtube",
        placeholder="https://www.youtube.com/watch?v=... または https://www.youtube.com/playlist?list=...",
        enabled_by_default=False,  # Requires API key configuration
        settings=[
            PluginSetting(
                key="YOUTUBE_API_KEY",
                label="YouTube API Key",
                description="YouTube Data API v3のAPIキー。Google Cloud Consoleで取得できます。",
                setting_type=SettingType.SECRET,
                required=True,
            ),
        ],
    )

    def validate_source(self, source: str) -> tuple[bool, str | None]:
        """Validate YouTube URL."""
        video_id, playlist_id = parse_youtube_url(source)
        if not video_id and not playlist_id:
            return False, "無効なYouTube URLです。動画またはプレイリストのURLを入力してください。"
        return True, None

    def fetch_data(self, source: str, **options: Any) -> pl.DataFrame:
        """
        Fetch comments from a YouTube video or playlist.

        Args:
            source: YouTube URL
            max_results: Maximum number of comments to fetch (default: 1000)
            include_replies: Whether to include reply comments (default: False)

        Returns:
            DataFrame with columns: comment-id, comment-body, source, url,
            plus optional: author, published_at, like_count
        """
        # Validate configuration first
        self.ensure_configured()

        # Validate URL
        is_valid, error = self.validate_source(source)
        if not is_valid:
            raise ValueError(error)

        video_id, playlist_id = parse_youtube_url(source)
        max_results = options.get("max_results", 1000)
        include_replies = options.get("include_replies", False)

        # Get API key from settings
        api_key = self.manifest.settings[0].get_value()

        if video_id:
            return self._fetch_video_comments(video_id, api_key, max_results, include_replies)
        elif playlist_id:
            return self._fetch_playlist_comments(playlist_id, api_key, max_results, include_replies)
        else:
            raise ValueError("Could not extract video or playlist ID from URL")

    def _fetch_video_comments(
        self, video_id: str, api_key: str, max_results: int, include_replies: bool
    ) -> pl.DataFrame:
        """Fetch comments from a single video."""
        with _new_http_client(api_key) as client:
            return self._fetch_video_comments_with(client, video_id, api_key, max_results, include_replies)

    def _fetch_video_comments_with(
        self, client: httpx.Client, video_id: str, api_key: str, max_results: int, include_replies: bool
    ) -> pl.DataFrame:
        comments = []

        try:
            # First, get video info
            video_response = _api_get(client, "videos", part="snippet", id=video_id)

            if not video_response.get("items"):
                raise YouTubeVideoSkippableError(f"動画が見つかりません: {video_id}")

            video_title = video_response["items"][0]["snippet"]["title"]

            # Fetch comment threads
            pages = _paginate(
                client,
                "commentThreads",
                part="snippet,replies",
                videoId=video_id,
                maxResults=min(100, max_results),  # API max is 100 per request
                textFormat="plainText",
            )

            for response in pages:
                for item in response.get("items", []):
                    # Top-level comment
                    snippet = item["snippet"]["topLevelComment"]["snippet"]
                    comment_id = item["snippet"]["topLevelComment"]["id"]

                    comments.append(
                        {
                            "comment-id": comment_id,
                            "comment-body": snippet["textDisplay"],
                            "source": "YouTube",
                            "url": f"https://www.youtube.com/watch?v={video_id}&lc={comment_id}",
                            "attribute_author": snippet.get("authorDisplayName", ""),
                            "attribute_published_at": snippet.get("publishedAt", ""),
                            "attribute_like_count": snippet.get("likeCount", 0),
                            "attribute_video_title": video_title,
                        }
                    )

                    # Include replies if requested
                    if include_replies and "replies" in item:
                        for reply in item["replies"]["comments"]:
                            reply_snippet = reply["snippet"]
                            reply_id = reply["id"]
                            comments.append(
                                {
                                    "comment-id": reply_id,
                                    "comment-body": reply_snippet["textDisplay"],
                                    "source": "YouTube",
                                    "url": f"https://www.youtube.com/watch?v={video_id}&lc={reply_id}",
                                    "attribute_author": reply_snippet.get("authorDisplayName", ""),
                                    "attribute_published_at": reply_snippet.get("publishedAt", ""),
                                    "attribute_like_count": reply_snippet.get("likeCount", 0),
                                    "attribute_video_title": video_title,
                                    "attribute_is_reply": "true",
                                }
                            )

                    if len(comments) >= max_results:
                        break

                if len(comments) >= max_results:
                    break

        except YouTubeAPIError as e:
            # 応答には利用者向けの文言だけを返し、エラーの詳細は連鎖させない
            raise _error_from_http_error(e, video_id, api_key) from None

        # 上限の判定はスレッド単位なので、最後のスレッドの返信が上限を超えることがある
        comments = comments[:max_results]

        logger.info(f"Fetched {len(comments)} comments from YouTube video {video_id}")
        # 既定では先頭 100 行だけで列を決めるので、返信が後ろにしか無いと attribute_is_reply が落ちる
        return pl.DataFrame(comments, infer_schema_length=None)

    def _fetch_playlist_comments(
        self, playlist_id: str, api_key: str, max_results: int, include_replies: bool
    ) -> pl.DataFrame:
        """Fetch comments from all videos in a playlist."""
        with _new_http_client(api_key) as client:
            return self._fetch_playlist_comments_with(client, playlist_id, api_key, max_results, include_replies)

    def _fetch_playlist_comments_with(
        self, client: httpx.Client, playlist_id: str, api_key: str, max_results: int, include_replies: bool
    ) -> pl.DataFrame:
        all_comments = []

        try:
            # Get playlist items
            video_ids = []
            for response in _paginate(client, "playlistItems", part="snippet", playlistId=playlist_id, maxResults=50):
                for item in response.get("items", []):
                    video_ids.append(item["snippet"]["resourceId"]["videoId"])
                if len(video_ids) >= 50:  # Limit to 50 videos
                    break

            logger.info(f"Found {len(video_ids)} videos in playlist {playlist_id}")

            # Fetch comments from each video
            comments_per_video = max(max_results // len(video_ids), 10) if video_ids else max_results

            skipped_video_ids = []
            for video_id in video_ids:
                try:
                    video_comments = self._fetch_video_comments_with(
                        client, video_id, api_key, comments_per_video, include_replies
                    )
                    all_comments.append(video_comments)

                    if sum(len(df) for df in all_comments) >= max_results:
                        break
                except YouTubeVideoSkippableError as e:
                    # コメント無効・動画が無いなど、その動画に固有の失敗だけを飛ばす。
                    # クォータ超過や一時的なエラーは取り込み全体の失敗として上へ伝える。
                    logger.warning(f"Skipping video {video_id}: {e}")
                    skipped_video_ids.append(video_id)
                    continue

            if video_ids and len(skipped_video_ids) == len(video_ids):
                raise ValueError(
                    f"プレイリスト内の動画（{len(video_ids)}本）からコメントを取得できませんでした。"
                    "コメントが無効か、動画が非公開・削除済みの可能性があります。"
                )

        except YouTubeAPIError as e:
            # 応答には利用者向けの文言だけを返し、エラーの詳細は連鎖させない
            if e.status == 404:
                raise ValueError(f"プレイリストが見つかりません: {playlist_id}") from None
            else:
                raise ValueError(_describe_http_error(e, api_key)) from None

        expected_columns: list[tuple[str, pl.DataType, object]] = [
            ("comment-id", pl.Utf8, ""),
            ("comment-body", pl.Utf8, ""),
            ("source", pl.Utf8, ""),
            ("url", pl.Utf8, ""),
            ("attribute_author", pl.Utf8, ""),
            ("attribute_published_at", pl.Utf8, None),
            ("attribute_like_count", pl.Int64, 0),
            ("attribute_video_title", pl.Utf8, ""),
        ]
        if include_replies:
            expected_columns.append(("attribute_is_reply", pl.Boolean, False))

        def normalize_comment_frame(df: pl.DataFrame) -> pl.DataFrame:
            if df.is_empty() and df.width == 0:
                return pl.DataFrame({name: pl.Series(name, [], dtype=dtype) for name, dtype, _ in expected_columns})

            exprs: list[pl.Expr] = []
            for name, dtype, default in expected_columns:
                if name not in df.columns:
                    exprs.append(pl.lit(default, dtype=dtype).alias(name))
                    continue

                if name == "attribute_is_reply":
                    exprs.append(
                        pl.when(
                            pl.col(name)
                            .cast(pl.Utf8, strict=False)
                            .str.to_lowercase()
                            .is_in(["true", "1", "yes"])
                            .fill_null(False)
                        )
                        .then(True)
                        .otherwise(False)
                        .alias(name)
                    )
                    continue

                exprs.append(pl.col(name).cast(dtype, strict=False).alias(name))

            return df.with_columns(exprs).select([name for name, _, _ in expected_columns])

        if not all_comments:
            return normalize_comment_frame(pl.DataFrame())

        normalized_comments = [normalize_comment_frame(df) for df in all_comments]
        result = pl.concat(normalized_comments, how="vertical")
        logger.info(f"Fetched {len(result)} total comments from playlist {playlist_id}")
        return result.head(max_results)
