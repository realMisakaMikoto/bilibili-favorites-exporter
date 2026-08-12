from __future__ import annotations

import csv
import http.cookiejar
import json
import os
import re
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk


DEFAULT_URL = ""
APP_VERSION = "1.0.0"
CHINA_TIMEZONE = timezone(timedelta(hours=8))
MAX_COOKIE_FILE_BYTES = 2 * 1024 * 1024
MAX_COOKIE_HEADER_BYTES = 64 * 1024
COOKIE_NAME_PATTERN = re.compile(r"^[!#$%&'*+.^_`|~0-9A-Za-z-]+$")
COOKIE_VALUE_PATTERN = re.compile(r"^[\x21\x23-\x2B\x2D-\x3A\x3C-\x5B\x5D-\x7E]*$")
ALLOWED_COOKIE_NAMES = {
    "sessdata": "SESSDATA",
    "buvid3": "buvid3",
    "buvid4": "buvid4",
    "dedeuserid": "DedeUserID",
}
EXPORT_HEADERS = (
    "\u6807\u9898",
    "\u4f5c\u8005",
    "\u53d1\u5e03\u65f6\u95f4",
    "\u89c6\u9891\u65f6\u957f",
    "\u64ad\u653e\u91cf",
    "\u89c6\u9891\u94fe\u63a5",
)


class ExportError(RuntimeError):
    pass


@dataclass(frozen=True)
class VideoRow:
    title: str
    author: str
    published_at: int | None
    duration_seconds: int | None
    play_count: int | None
    url: str


@dataclass(frozen=True)
class FolderExport:
    folder_title: str
    rows: list[VideoRow]
    readable_count: int
    unavailable_count: int
    expected_count: int
    warning: str = ""


def _is_bilibili_domain(domain: str) -> bool:
    normalized = domain.strip().lower().lstrip(".")
    return normalized == "bilibili.com" or normalized.endswith(".bilibili.com")


def _add_cookie(cookies: dict[str, str], name: Any, value: Any) -> None:
    if not isinstance(name, str) or not isinstance(value, str):
        return
    name = name.strip()
    value = value.strip()
    if not name or not COOKIE_NAME_PATTERN.fullmatch(name):
        return
    canonical_name = ALLOWED_COOKIE_NAMES.get(name.lower())
    if canonical_name is None:
        return
    if not COOKIE_VALUE_PATTERN.fullmatch(value):
        raise ExportError("Cookie \u4e2d\u5305\u542b\u975e\u6cd5\u5b57\u7b26\u3002")
    previous = cookies.get(canonical_name)
    if previous is not None and previous != value:
        raise ExportError(f"Cookie \u4e2d\u5b58\u5728\u51b2\u7a81\u7684 {canonical_name} \u503c\u3002")
    cookies[canonical_name] = value


def _parse_cookie_json(data: Any) -> dict[str, str]:
    cookies: dict[str, str] = {}
    if isinstance(data, dict) and "cookies" in data:
        data = data["cookies"]

    if isinstance(data, list):
        for item in data:
            if not isinstance(item, dict):
                continue
            domain = item.get("domain", "")
            if domain and (not isinstance(domain, str) or not _is_bilibili_domain(domain)):
                continue
            _add_cookie(cookies, item.get("name"), item.get("value"))
        return cookies

    if isinstance(data, dict):
        for name, value in data.items():
            _add_cookie(cookies, name, value)
        return cookies

    return cookies


def _parse_netscape_cookies(text: str) -> dict[str, str]:
    cookies: dict[str, str] = {}
    for original_line in text.splitlines():
        line = original_line.strip()
        if line.startswith("#HttpOnly_"):
            line = line[len("#HttpOnly_") :]
        elif not line or line.startswith("#"):
            continue
        fields = line.split("\t")
        if len(fields) != 7:
            continue
        domain, include_subdomains, _path, secure, expires, name, value = fields
        if not _is_bilibili_domain(domain):
            continue
        if include_subdomains.upper() not in {"TRUE", "FALSE"}:
            continue
        if secure.upper() not in {"TRUE", "FALSE"}:
            continue
        if name == "SESSDATA" and expires not in {"", "0"}:
            try:
                if int(expires) < int(time.time()):
                    raise ExportError("SESSDATA \u5df2\u8fc7\u671f\uff0c\u8bf7\u91cd\u65b0\u5bfc\u51fa Cookie\u3002")
            except ValueError:
                continue
        _add_cookie(cookies, name, value)
    return cookies


def _parse_cookie_header(text: str) -> dict[str, str]:
    header = text.strip()
    if header.lower().startswith("cookie:"):
        header = header.split(":", 1)[1].strip()
    cookies: dict[str, str] = {}
    for part in header.split(";"):
        if "=" not in part:
            continue
        name, value = part.split("=", 1)
        _add_cookie(cookies, name, value)
    return cookies


def parse_cookie_text(text: str) -> dict[str, str]:
    cleaned = text.lstrip("\ufeff").strip()
    if not cleaned:
        raise ExportError("Cookie \u6587\u4ef6\u4e3a\u7a7a\u3002")

    cookies: dict[str, str] = {}
    if cleaned.startswith(("[", "{")):
        try:
            cookies = _parse_cookie_json(json.loads(cleaned))
        except json.JSONDecodeError as error:
            raise ExportError("Cookie JSON \u683c\u5f0f\u65e0\u6548\u3002") from error
    elif "\t" in cleaned:
        cookies = _parse_netscape_cookies(cleaned)
    else:
        cookies = _parse_cookie_header(cleaned)

    if not cookies.get("SESSDATA"):
        raise ExportError(
            "\u672a\u627e\u5230 SESSDATA\uff0c\u8bf7\u5bfc\u5165 bilibili.com \u7684\u672a\u52a0\u5bc6\u767b\u5f55 Cookie\u3002"
        )
    header_size = len(_cookie_header(cookies).encode("utf-8"))
    if header_size > MAX_COOKIE_HEADER_BYTES:
        raise ExportError("Cookie \u6570\u636e\u8fc7\u5927\uff0c\u8bf7\u4ec5\u5bfc\u51fa bilibili.com \u7684 Cookie\u3002")
    return cookies


def load_cookie_file(path: Path) -> dict[str, str]:
    try:
        if path.stat().st_size > MAX_COOKIE_FILE_BYTES:
            raise ExportError("Cookie \u6587\u4ef6\u8fc7\u5927\uff08\u4e0a\u9650 2 MB\uff09\u3002")
        text = path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError as error:
        raise ExportError("Cookie \u6587\u4ef6\u5fc5\u987b\u662f UTF-8 \u6587\u672c\u3002") from error
    except OSError as error:
        raise ExportError(f"\u65e0\u6cd5\u8bfb\u53d6 Cookie \u6587\u4ef6\uff1a{error}") from error
    return parse_cookie_text(text)


def _cookie_header(cookies: dict[str, str]) -> str:
    return "; ".join(f"{name}={value}" for name, value in sorted(cookies.items()))


def _cookie_jar(cookies: dict[str, str]) -> http.cookiejar.CookieJar:
    jar = http.cookiejar.CookieJar()
    for name, value in cookies.items():
        jar.set_cookie(
            http.cookiejar.Cookie(
                version=0,
                name=name,
                value=value,
                port=None,
                port_specified=False,
                domain=".bilibili.com",
                domain_specified=True,
                domain_initial_dot=True,
                path="/",
                path_specified=True,
                secure=True,
                expires=None,
                discard=True,
                comment=None,
                comment_url=None,
                rest={"HttpOnly": None},
                rfc2109=False,
            )
        )
    return jar


def parse_media_id(value: str) -> str:
    text = value.strip()
    patterns = (
        r"/medialist/detail/ml(\d+)",
        r"^ml(\d+)$",
        r"^(\d+)$",
    )
    for pattern in patterns:
        match = re.search(pattern, text, flags=re.IGNORECASE)
        if match:
            return match.group(1)
    raise ExportError(
        "\u8bf7\u7c98\u8d34\u5f62\u5982 "
        "https://www.bilibili.com/medialist/detail/ml123456 \u7684\u6536\u85cf\u5939\u94fe\u63a5\u3002"
    )


def format_duration(seconds: int | None) -> str:
    if seconds is None:
        return ""
    seconds = max(0, int(seconds))
    hours, remainder = divmod(seconds, 3600)
    minutes, seconds = divmod(remainder, 60)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}"


def format_published_at(timestamp: int | None) -> str:
    if timestamp is None:
        return ""
    return datetime.fromtimestamp(timestamp, tz=CHINA_TIMEZONE).strftime(
        "%Y-%m-%d %H:%M:%S"
    )


def _as_int(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _item_key(item: dict[str, Any]) -> tuple[int | None, int | None]:
    return _as_int(item.get("type")), _as_int(item.get("id"))


def _web_url(item: dict[str, Any]) -> str:
    link = item.get("link")
    if isinstance(link, str) and link.startswith(("https://", "http://")):
        return link
    bvid = item.get("bvid") or item.get("bv_id")
    if isinstance(bvid, str) and bvid:
        return f"https://www.bilibili.com/video/{bvid}"
    item_type, item_id = _item_key(item)
    if item_type == 24 and item_id is not None:
        return f"https://www.bilibili.com/bangumi/play/ep{item_id}"
    return ""


def normalize_media(item: dict[str, Any]) -> VideoRow:
    upper = item.get("upper")
    counter = item.get("cnt_info")
    title = item.get("title")
    return VideoRow(
        title=title if isinstance(title, str) and title else "\uff08\u65e0\u6807\u9898\uff09",
        author=(upper.get("name") or "") if isinstance(upper, dict) else "",
        published_at=_as_int(item.get("pubtime")),
        duration_seconds=_as_int(item.get("duration")),
        play_count=_as_int(counter.get("play")) if isinstance(counter, dict) else None,
        url=_web_url(item),
    )


def placeholder_media(item: dict[str, Any]) -> VideoRow:
    return VideoRow(
        title="\u8be6\u60c5\u4e0d\u53ef\u89c1\uff08\u4ec5 UP \u4e3b\u53ef\u89c1\u6216\u5df2\u5220\u9664\uff09",
        author="",
        published_at=None,
        duration_seconds=None,
        play_count=None,
        url=_web_url(item),
    )


class BilibiliClient:
    API_ROOT = "https://api.bilibili.com"
    HOME_URL = "https://www.bilibili.com/"
    USER_AGENT = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    )

    def __init__(
        self,
        timeout: float = 20,
        retries: int = 3,
        page_delay: float = 0.15,
        auth_cookies: dict[str, str] | None = None,
        opener: Any | None = None,
        sleep: Callable[[float], None] = time.sleep,
        warm_up: bool = True,
    ) -> None:
        self.timeout = timeout
        self.retries = retries
        self.page_delay = page_delay
        self.sleep = sleep
        self.warm_up = warm_up
        self.auth_cookies = dict(auth_cookies or {})
        if opener is None:
            cookie_jar = _cookie_jar(self.auth_cookies)
            opener = urllib.request.build_opener(
                urllib.request.HTTPCookieProcessor(cookie_jar)
            )
        self.opener = opener

    def _headers(self) -> dict[str, str]:
        return {
            "User-Agent": self.USER_AGENT,
            "Referer": self.HOME_URL,
            "Accept": "application/json, text/plain, */*",
        }

    def _warm_session(self) -> None:
        if not self.warm_up:
            return
        request = urllib.request.Request(self.HOME_URL, headers=self._headers())
        try:
            with self.opener.open(request, timeout=min(self.timeout, 10)) as response:
                response.read(1)
        except Exception:
            pass

    def _request_json(self, path: str, params: dict[str, Any]) -> dict[str, Any]:
        query = urllib.parse.urlencode(params)
        url = f"{self.API_ROOT}{path}?{query}"
        request = urllib.request.Request(url, headers=self._headers())
        retryable_statuses = {412, 429, 500, 502, 503, 504}

        for attempt in range(self.retries):
            try:
                with self.opener.open(request, timeout=self.timeout) as response:
                    body = response.read().decode("utf-8")
                payload = json.loads(body)
                if not isinstance(payload, dict):
                    raise ExportError("B \u7ad9\u8fd4\u56de\u4e86\u65e0\u6548\u6570\u636e\u3002")
                return payload
            except urllib.error.HTTPError as error:
                if error.code in retryable_statuses and attempt + 1 < self.retries:
                    self.sleep(2**attempt)
                    continue
                if error.code == 412:
                    raise ExportError(
                        "B \u7ad9\u6682\u65f6\u9650\u5236\u4e86\u8bf7\u6c42\uff0c\u8bf7\u7a0d\u540e\u518d\u8bd5\u3002"
                    ) from error
                if error.code == 403:
                    raise ExportError(
                        "\u65e0\u6743\u8bfb\u53d6\u8be5\u6536\u85cf\u5939\u3002\u5982\u679c\u5b83\u662f\u79c1\u5bc6\u6536\u85cf\u5939\uff0c\u8bf7\u5148\u5bfc\u5165\u6240\u5c5e\u8d26\u53f7\u7684 Cookie\u3002"
                    ) from error
                raise ExportError(f"\u8fde\u63a5 B \u7ad9\u5931\u8d25\uff08HTTP {error.code}\uff09\u3002") from error
            except (urllib.error.URLError, TimeoutError) as error:
                if attempt + 1 < self.retries:
                    self.sleep(2**attempt)
                    continue
                reason = getattr(error, "reason", error)
                raise ExportError(f"\u7f51\u7edc\u8fde\u63a5\u5931\u8d25\uff1a{reason}") from error
            except json.JSONDecodeError as error:
                raise ExportError("B \u7ad9\u8fd4\u56de\u4e86\u65e0\u6cd5\u89e3\u6790\u7684\u6570\u636e\u3002") from error

        raise ExportError("\u8fde\u63a5 B \u7ad9\u5931\u8d25\u3002")

    @staticmethod
    def _require_data(payload: dict[str, Any]) -> Any:
        code = payload.get("code")
        data = payload.get("data")
        if code == 0 and data is not None:
            return data
        message = payload.get("message") or payload.get("msg") or "Unknown error"
        if code == -101:
            raise ExportError("\u767b\u5f55 Cookie \u5df2\u5931\u6548\uff0c\u8bf7\u91cd\u65b0\u5bfc\u5165\u3002")
        if code in {-403, -404} or (code == 0 and data is None):
            raise ExportError(
                "\u6536\u85cf\u5939\u4e0d\u5b58\u5728\u3001\u672a\u516c\u5f00\uff0c\u6216\u5f53\u524d\u8d26\u53f7\u65e0\u6743\u8bbf\u95ee\u3002"
            )
        raise ExportError(f"B \u7ad9\u63a5\u53e3\u9519\u8bef\uff08{code}\uff09\uff1a{message}")

    def validate_login(self) -> tuple[str, int]:
        if not self.auth_cookies.get("SESSDATA"):
            raise ExportError("\u672a\u5bfc\u5165 SESSDATA\u3002")
        payload = self._request_json("/x/web-interface/nav", {})
        code = payload.get("code")
        data = payload.get("data")
        if code != 0 or not isinstance(data, dict) or data.get("isLogin") is not True:
            raise ExportError("Cookie \u65e0\u6548\u6216\u5df2\u8fc7\u671f\uff0c\u8bf7\u91cd\u65b0\u5bfc\u51fa\u540e\u5bfc\u5165\u3002")
        user_id = _as_int(data.get("mid")) or 0
        if user_id <= 0:
            raise ExportError("Cookie \u672a\u80fd\u9a8c\u8bc1\u5230 B \u7ad9\u8d26\u53f7\u3002")
        username = data.get("uname")
        if not isinstance(username, str) or not username:
            username = "B \u7ad9\u7528\u6237"
        return username, user_id

    def fetch_folder(
        self, media_id: str, progress: Callable[[str], None] | None = None
    ) -> FolderExport:
        def emit(message: str) -> None:
            if progress is not None:
                progress(message)

        emit("\u6b63\u5728\u8fde\u63a5 B \u7ad9\u2026")
        self._warm_session()

        page = 1
        visible_items: list[dict[str, Any]] = []
        visible_keys: set[tuple[int | None, int | None]] = set()
        folder_info: dict[str, Any] = {}

        while True:
            emit(
                f"\u6b63\u5728\u8bfb\u53d6\u7b2c {page} \u9875\uff0c\u5df2\u83b7\u53d6 {len(visible_items)} \u6761\u2026"
            )
            payload = self._request_json(
                "/x/v3/fav/resource/list",
                {
                    "media_id": media_id,
                    "pn": page,
                    "ps": 40,
                    "keyword": "",
                    "order": "mtime",
                    "type": 0,
                    "tid": 0,
                    "platform": "web",
                },
            )
            data = self._require_data(payload)
            if not isinstance(data, dict):
                raise ExportError("B \u7ad9\u6536\u85cf\u5939\u6570\u636e\u683c\u5f0f\u5f02\u5e38\u3002")
            if page == 1 and isinstance(data.get("info"), dict):
                folder_info = data["info"]

            medias = data.get("medias") or []
            if not isinstance(medias, list):
                raise ExportError("B \u7ad9\u6536\u85cf\u5939\u5217\u8868\u683c\u5f0f\u5f02\u5e38\u3002")
            added_this_page = 0
            for item in medias:
                if not isinstance(item, dict):
                    continue
                key = _item_key(item)
                if key in visible_keys:
                    continue
                visible_keys.add(key)
                visible_items.append(item)
                added_this_page += 1

            if not bool(data.get("has_more")):
                break
            if not medias or added_this_page == 0:
                raise ExportError(
                    "B \u7ad9\u5206\u9875\u7ed3\u679c\u91cd\u590d\uff0c\u4e3a\u907f\u514d\u65e0\u9650\u8bf7\u6c42\u5df2\u505c\u6b62\u3002"
                )
            page += 1
            if page > 1000:
                raise ExportError("\u6536\u85cf\u5939\u9875\u6570\u5f02\u5e38\uff0c\u5df2\u505c\u6b62\u3002")
            self.sleep(self.page_delay)

        emit("\u6b63\u5728\u6838\u5bf9\u6536\u85cf\u5939\u5b8c\u6574\u6027\u2026")
        references: list[dict[str, Any]] | None = None
        warning = ""
        try:
            ids_payload = self._request_json(
                "/x/v3/fav/resource/ids",
                {"media_id": media_id, "platform": "web"},
            )
            ids_data = self._require_data(ids_payload)
            if isinstance(ids_data, list):
                references = [item for item in ids_data if isinstance(item, dict)]
            else:
                warning = "\u5b8c\u6574\u6027\u6838\u5bf9\u63a5\u53e3\u8fd4\u56de\u4e86\u5f02\u5e38\u6570\u636e\u3002"
        except ExportError as error:
            warning = (
                "\u672a\u80fd\u6838\u5bf9\u4e0d\u53ef\u89c1\u6761\u76ee\uff1a" + str(error)
            )

        item_lookup = {_item_key(item): item for item in visible_items}
        rows: list[VideoRow] = []
        unavailable_count = 0

        if references is not None:
            used_keys: set[tuple[int | None, int | None]] = set()
            for reference in references:
                key = _item_key(reference)
                item = item_lookup.get(key)
                if item is None:
                    rows.append(placeholder_media(reference))
                    unavailable_count += 1
                else:
                    rows.append(normalize_media(item))
                    used_keys.add(key)
            for item in visible_items:
                if _item_key(item) not in used_keys:
                    rows.append(normalize_media(item))
            expected_count = len(references)
        else:
            rows = [normalize_media(item) for item in visible_items]
            expected_count = _as_int(folder_info.get("media_count")) or len(rows)

        if not rows:
            raise ExportError("\u8be5\u6536\u85cf\u5939\u4e2d\u6ca1\u6709\u53ef\u5bfc\u51fa\u7684\u5185\u5bb9\u3002")

        folder_title = folder_info.get("title")
        if not isinstance(folder_title, str) or not folder_title:
            folder_title = "B \u7ad9\u6536\u85cf\u5939"

        return FolderExport(
            folder_title=folder_title,
            rows=rows,
            readable_count=len(visible_items),
            unavailable_count=unavailable_count,
            expected_count=expected_count,
            warning=warning,
        )


def _safe_csv_text(value: str) -> str:
    if value.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


def write_csv(rows: list[VideoRow], destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    file_descriptor, temp_name = tempfile.mkstemp(
        prefix=".bili_export_", suffix=".csv", dir=destination.parent
    )
    os.close(file_descriptor)
    temp_path = Path(temp_name)
    try:
        with temp_path.open("w", encoding="utf-8-sig", newline="") as output:
            writer = csv.writer(output)
            writer.writerow(EXPORT_HEADERS)
            for row in rows:
                writer.writerow(
                    (
                        _safe_csv_text(row.title),
                        _safe_csv_text(row.author),
                        format_published_at(row.published_at),
                        format_duration(row.duration_seconds),
                        row.play_count if row.play_count is not None else "",
                        row.url,
                    )
                )
        os.replace(temp_path, destination)
    finally:
        temp_path.unlink(missing_ok=True)


def write_xlsx(rows: list[VideoRow], destination: Path) -> None:
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
        from openpyxl.worksheet.table import Table, TableStyleInfo
    except ImportError as error:
        raise ExportError(
            "\u7f3a\u5c11 openpyxl\uff0c\u8bf7\u8fd0\u884c pip install -r requirements.txt\u3002"
        ) from error

    workbook = Workbook()
    worksheet = workbook.active
    worksheet.title = "\u6536\u85cf\u5939\u89c6\u9891"
    worksheet.sheet_view.showGridLines = False
    worksheet.freeze_panes = "A2"
    worksheet.append(EXPORT_HEADERS)

    header_fill = PatternFill("solid", fgColor="FB7299")
    header_font = Font(name="Microsoft YaHei UI", bold=True, color="FFFFFF")
    header_border = Border(bottom=Side(style="medium", color="E55D87"))
    body_font = Font(name="Microsoft YaHei UI", color="303036")
    row_border = Border(bottom=Side(style="thin", color="E9EAEC"))

    for cell in worksheet[1]:
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center")
        cell.border = header_border
    worksheet.row_dimensions[1].height = 24

    for row_index, row in enumerate(rows, start=2):
        title_cell = worksheet.cell(row=row_index, column=1, value=row.title)
        author_cell = worksheet.cell(row=row_index, column=2, value=row.author)
        for cell in (title_cell, author_cell):
            cell.data_type = "s"

        if row.published_at is not None:
            published = datetime.fromtimestamp(
                row.published_at, tz=CHINA_TIMEZONE
            ).replace(tzinfo=None)
            published_cell = worksheet.cell(row=row_index, column=3, value=published)
            published_cell.number_format = "yyyy-mm-dd hh:mm:ss"

        if row.duration_seconds is not None:
            duration_cell = worksheet.cell(
                row=row_index,
                column=4,
                value=max(0, row.duration_seconds) / 86400,
            )
            duration_cell.number_format = "[h]:mm:ss"

        if row.play_count is not None:
            play_cell = worksheet.cell(row=row_index, column=5, value=row.play_count)
            play_cell.number_format = "#,##0"

        link_cell = worksheet.cell(row=row_index, column=6, value=row.url)
        link_cell.data_type = "s"
        if row.url:
            link_cell.hyperlink = row.url
            link_cell.style = "Hyperlink"

        for cell in worksheet[row_index]:
            if cell.column != 6 or not row.url:
                cell.font = body_font
            cell.alignment = Alignment(vertical="center")
            cell.border = row_border
        title_cell.alignment = Alignment(vertical="center", wrap_text=True)
        worksheet.cell(row=row_index, column=3).alignment = Alignment(
            horizontal="center", vertical="center"
        )
        worksheet.cell(row=row_index, column=4).alignment = Alignment(
            horizontal="center", vertical="center"
        )
        worksheet.cell(row=row_index, column=5).alignment = Alignment(
            horizontal="right", vertical="center"
        )
        worksheet.row_dimensions[row_index].height = 36

    last_row = len(rows) + 1
    if rows:
        table = Table(displayName="FavoriteVideos", ref=f"A1:F{last_row}")
        table.tableStyleInfo = TableStyleInfo(
            name="TableStyleMedium2",
            showFirstColumn=False,
            showLastColumn=False,
            showRowStripes=True,
            showColumnStripes=False,
        )
        worksheet.add_table(table)

    widths = {"A": 68, "B": 22, "C": 21, "D": 13, "E": 13, "F": 50}
    for column, width in widths.items():
        worksheet.column_dimensions[column].width = width

    workbook.properties.title = "B \u7ad9\u6536\u85cf\u5939\u89c6\u9891"
    workbook.properties.creator = "Bilibili Favorites Exporter"

    destination.parent.mkdir(parents=True, exist_ok=True)
    output_fd, output_name = tempfile.mkstemp(
        prefix=".bili_export_", suffix=".xlsx", dir=destination.parent
    )
    os.close(output_fd)
    temp_output = Path(output_name)
    try:
        workbook.save(temp_output)
        if not temp_output.exists() or temp_output.stat().st_size < 1000:
            raise ExportError("Excel \u6587\u4ef6\u751f\u6210\u5931\u8d25\uff1a\u8f93\u51fa\u4e3a\u7a7a\u3002")
        os.replace(temp_output, destination)
    finally:
        temp_output.unlink(missing_ok=True)


def _safe_filename(value: str) -> str:
    cleaned = re.sub(r"[<>:\"/\\|?*]+", "_", value).strip(" .")
    return (cleaned or "bilibili_favorites")[:80]


def export_summary(result: FolderExport) -> str:
    summary = (
        f"\u5df2\u5bfc\u51fa {len(result.rows)} \u6761\uff1a"
        f"{result.readable_count} \u6761\u8be6\u60c5\u5b8c\u6574"
    )
    if result.unavailable_count:
        summary += f"\uff0c{result.unavailable_count} \u6761\u8be6\u60c5\u4e0d\u53ef\u89c1"

    missing_count = max(0, result.expected_count - len(result.rows))
    if missing_count:
        summary += (
            f"\uff1b\u8fd9\u662f\u90e8\u5206\u5bfc\u51fa\uff0c\u53e6\u6709 {missing_count} \u6761\u672a\u80fd\u8bfb\u53d6\u6216\u6838\u5bf9"
        )
    if result.warning:
        summary += "\u3002" + result.warning
    return summary


class ExporterApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title(f"B \u7ad9\u6536\u85cf\u5939\u5bfc\u51fa\u5de5\u5177 v{APP_VERSION}")
        self.root.geometry("720x490")
        self.root.minsize(660, 460)
        self.root.configure(bg="#FFF7FA")
        self.root.option_add("*Font", ("Microsoft YaHei UI", 10))

        self.url_var = tk.StringVar(value=DEFAULT_URL)
        self.format_var = tk.StringVar(value="xlsx")
        self.cookie_status_var = tk.StringVar(
            value="\u672a\u5bfc\u5165\uff1a\u53ea\u80fd\u8bfb\u53d6\u516c\u5f00\u6536\u85cf\u5939"
        )
        self.status_var = tk.StringVar(
            value="\u8bf7\u7c98\u8d34\u6536\u85cf\u5939\u94fe\u63a5\uff0c\u7136\u540e\u70b9\u51fb\u5bfc\u51fa\u3002"
        )
        self.auth_cookies: dict[str, str] = {}
        self.busy = False

        style = ttk.Style()
        if "vista" in style.theme_names():
            style.theme_use("vista")
        style.configure("Export.TButton", font=("Microsoft YaHei UI", 11, "bold"), padding=9)
        style.configure("Export.Horizontal.TProgressbar", troughcolor="#F4DDE5", background="#FB7299")

        container = tk.Frame(root, bg="#FFF7FA", padx=34, pady=26)
        container.pack(fill="both", expand=True)

        tk.Label(
            container,
            text="B \u7ad9\u6536\u85cf\u5939\u5bfc\u51fa\u5de5\u5177",
            font=("Microsoft YaHei UI", 19, "bold"),
            fg="#202124",
            bg="#FFF7FA",
        ).pack(anchor="w")
        tk.Label(
            container,
            text="\u5bfc\u51fa\u6807\u9898\u3001\u4f5c\u8005\u3001\u53d1\u5e03\u65f6\u95f4\u3001\u65f6\u957f\u3001\u64ad\u653e\u91cf\u548c\u89c6\u9891\u94fe\u63a5",
            fg="#666666",
            bg="#FFF7FA",
            pady=4,
        ).pack(anchor="w")

        tk.Label(
            container,
            text="\u6536\u85cf\u5939\u94fe\u63a5",
            font=("Microsoft YaHei UI", 10, "bold"),
            fg="#333333",
            bg="#FFF7FA",
            pady=10,
        ).pack(anchor="w")
        self.url_entry = ttk.Entry(container, textvariable=self.url_var, font=("Segoe UI", 10))
        self.url_entry.pack(fill="x", ipady=5)

        tk.Label(
            container,
            text="\u767b\u5f55 Cookie\uff08\u53ef\u9009\uff0c\u4ec5\u79c1\u5bc6\u6536\u85cf\u5939\u9700\u8981\uff09",
            font=("Microsoft YaHei UI", 10, "bold"),
            fg="#333333",
            bg="#FFF7FA",
            pady=8,
        ).pack(anchor="w")
        cookie_row = tk.Frame(container, bg="#FFF7FA")
        cookie_row.pack(fill="x")
        self.cookie_file_button = ttk.Button(
            cookie_row,
            text="\u4ece\u6587\u4ef6\u5bfc\u5165\u2026",
            command=self.import_cookie_file,
        )
        self.cookie_file_button.pack(side="left")
        self.cookie_paste_button = ttk.Button(
            cookie_row,
            text="\u7c98\u8d34 Cookie Header\u2026",
            command=self.paste_cookie_header,
        )
        self.cookie_paste_button.pack(side="left", padx=(8, 0))
        self.cookie_clear_button = ttk.Button(
            cookie_row,
            text="\u79fb\u9664 Cookie",
            command=self.clear_cookie,
            state="disabled",
        )
        self.cookie_clear_button.pack(side="left", padx=(8, 0))
        tk.Label(
            container,
            textvariable=self.cookie_status_var,
            fg="#8A6D78",
            bg="#FFF7FA",
            pady=5,
        ).pack(anchor="w")

        options = tk.Frame(container, bg="#FFF7FA", pady=13)
        options.pack(fill="x")
        tk.Label(options, text="\u5bfc\u51fa\u683c\u5f0f\uff1a", fg="#333333", bg="#FFF7FA").pack(side="left")
        ttk.Radiobutton(
            options,
            text="Excel (.xlsx)",
            variable=self.format_var,
            value="xlsx",
        ).pack(side="left", padx=(4, 18))
        ttk.Radiobutton(
            options,
            text="CSV (.csv)",
            variable=self.format_var,
            value="csv",
        ).pack(side="left")

        action_row = tk.Frame(container, bg="#FFF7FA")
        action_row.pack(fill="x")
        self.export_button = ttk.Button(
            action_row,
            text="\u5bfc\u51fa\u6536\u85cf\u5939",
            command=self.start_export,
            style="Export.TButton",
        )
        self.export_button.pack(side="left")
        self.progress = ttk.Progressbar(
            action_row,
            mode="indeterminate",
            length=190,
            style="Export.Horizontal.TProgressbar",
        )
        self.progress.pack(side="left", padx=18)

        tk.Label(
            container,
            textvariable=self.status_var,
            fg="#555555",
            bg="#FFF7FA",
            justify="left",
            wraplength=610,
            pady=12,
        ).pack(anchor="w")
        tk.Label(
            container,
            text="Cookie \u4ec5\u4fdd\u5b58\u5728\u5f53\u524d\u7a0b\u5e8f\u5185\u5b58\u4e2d\uff1b\u5de5\u5177\u53ea\u8bfb\u53d6\u8d44\u6599\uff0c\u4e0d\u4f1a\u4fee\u6539\u6536\u85cf\u5939\u3002",
            fg="#8A6D78",
            bg="#FFF7FA",
            font=("Microsoft YaHei UI", 9),
        ).pack(anchor="w", side="bottom")

        self.root.bind("<Return>", lambda _event: self.start_export())
        self.url_entry.focus_set()

    def _set_busy(self, busy: bool) -> None:
        self.busy = busy
        self.export_button.configure(state="disabled" if busy else "normal")
        self.url_entry.configure(state="disabled" if busy else "normal")
        self.cookie_file_button.configure(state="disabled" if busy else "normal")
        self.cookie_paste_button.configure(state="disabled" if busy else "normal")
        self.cookie_clear_button.configure(
            state="disabled" if busy or not self.auth_cookies else "normal"
        )
        if busy:
            self.progress.start(12)
        else:
            self.progress.stop()

    def _thread_status(self, message: str) -> None:
        self.root.after(0, self.status_var.set, message)

    def _cookie_notice(self) -> bool:
        return messagebox.askokcancel(
            "Cookie \u5b89\u5168\u63d0\u793a",
            "Cookie \u76f8\u5f53\u4e8e\u8d26\u53f7\u767b\u5f55\u51ed\u8bc1\uff0c\u8bf7\u52ff\u5206\u4eab\u3002\n\n"
            "\u672c\u5de5\u5177\u53ea\u4fdd\u5b58\u5728\u5f53\u524d\u7a0b\u5e8f\u5185\u5b58\u4e2d\uff0c\u4ec5\u5411 B \u7ad9\u5b98\u65b9 HTTPS \u63a5\u53e3\u53d1\u9001\u53ea\u8bfb GET \u8bf7\u6c42\uff0c\u4e0d\u4f1a\u4fee\u6539\u6536\u85cf\u5939\u3002",
            parent=self.root,
        )

    def import_cookie_file(self) -> None:
        if self.busy or not self._cookie_notice():
            return
        filename = filedialog.askopenfilename(
            parent=self.root,
            title="\u9009\u62e9 B \u7ad9 Cookie \u6587\u4ef6",
            filetypes=[
                ("Cookie \u6587\u4ef6", "*.json *.txt"),
                ("JSON", "*.json"),
                ("\u6587\u672c", "*.txt"),
                ("\u6240\u6709\u6587\u4ef6", "*.*"),
            ],
        )
        if not filename:
            return
        try:
            cookies = load_cookie_file(Path(filename))
        except ExportError as error:
            messagebox.showerror("Cookie \u5bfc\u5165\u5931\u8d25", str(error), parent=self.root)
            return
        self._begin_cookie_validation(cookies)

    def paste_cookie_header(self) -> None:
        if self.busy or not self._cookie_notice():
            return
        header = simpledialog.askstring(
            "\u7c98\u8d34 Cookie Header",
            "\u8bf7\u7c98\u8d34 bilibili.com \u7684 Cookie Header\uff1a",
            parent=self.root,
            show="*",
        )
        if header is None:
            return
        try:
            cookies = parse_cookie_text(header)
        except ExportError as error:
            messagebox.showerror("Cookie \u5bfc\u5165\u5931\u8d25", str(error), parent=self.root)
            return
        finally:
            header = ""
        self._begin_cookie_validation(cookies)

    def _begin_cookie_validation(self, cookies: dict[str, str]) -> None:
        self._set_busy(True)
        self.status_var.set("\u6b63\u5728\u9a8c\u8bc1 B \u7ad9\u767b\u5f55 Cookie\u2026")
        worker = threading.Thread(
            target=self._cookie_validation_worker,
            args=(dict(cookies),),
            daemon=True,
        )
        worker.start()

    def _cookie_validation_worker(self, cookies: dict[str, str]) -> None:
        try:
            username, user_id = BilibiliClient(auth_cookies=cookies).validate_login()
        except Exception as error:
            self.root.after(0, self._finish_cookie_error, str(error))
            return
        self.root.after(
            0, self._finish_cookie_success, cookies, username, user_id
        )

    def _finish_cookie_success(
        self, cookies: dict[str, str], username: str, user_id: int
    ) -> None:
        self.auth_cookies = dict(cookies)
        self.cookie_status_var.set(
            f"\u5df2\u9a8c\u8bc1\uff1a{username}\uff08UID {user_id}\uff09\u00b7 \u4ec5\u672c\u6b21\u8fd0\u884c"
        )
        self.status_var.set("Cookie \u5bfc\u5165\u6210\u529f\uff0c\u73b0\u5728\u53ef\u4ee5\u8bfb\u53d6\u8be5\u8d26\u53f7\u7684\u79c1\u5bc6\u6536\u85cf\u5939\u3002")
        self._set_busy(False)

    def _finish_cookie_error(self, message: str) -> None:
        self._set_busy(False)
        self.status_var.set("Cookie \u9a8c\u8bc1\u5931\u8d25\uff0c\u539f\u6709\u767b\u5f55\u72b6\u6001\u672a\u6539\u53d8\u3002")
        messagebox.showerror("Cookie \u5bfc\u5165\u5931\u8d25", message, parent=self.root)

    def clear_cookie(self) -> None:
        if self.busy:
            return
        self.auth_cookies = {}
        self.cookie_status_var.set("\u672a\u5bfc\u5165\uff1a\u53ea\u80fd\u8bfb\u53d6\u516c\u5f00\u6536\u85cf\u5939")
        self.status_var.set("\u5df2\u4ece\u5f53\u524d\u7a0b\u5e8f\u4e2d\u79fb\u9664 Cookie\u3002")
        self._set_busy(False)

    def start_export(self) -> None:
        if str(self.export_button.cget("state")) == "disabled":
            return
        try:
            media_id = parse_media_id(self.url_var.get())
        except ExportError as error:
            messagebox.showerror("\u94fe\u63a5\u65e0\u6548", str(error), parent=self.root)
            return

        self._set_busy(True)
        self.status_var.set("\u6b63\u5728\u51c6\u5907\u8bfb\u53d6\u6536\u85cf\u5939\u2026")
        worker = threading.Thread(
            target=self._fetch_worker, args=(media_id,), daemon=True
        )
        worker.start()

    def _fetch_worker(self, media_id: str) -> None:
        try:
            result = BilibiliClient(
                auth_cookies=dict(self.auth_cookies)
            ).fetch_folder(media_id, self._thread_status)
        except Exception as error:
            self.root.after(0, self._finish_error, str(error))
            return
        self.root.after(0, self._choose_destination, result)

    def _choose_destination(self, result: FolderExport) -> None:
        self.progress.stop()
        extension = self.format_var.get()
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        initial_name = f"{_safe_filename(result.folder_title)}_{timestamp}.{extension}"
        filetypes = (
            [("Excel Workbook", "*.xlsx")]
            if extension == "xlsx"
            else [("CSV", "*.csv")]
        )
        destination = filedialog.asksaveasfilename(
            parent=self.root,
            title="\u9009\u62e9\u4fdd\u5b58\u4f4d\u7f6e",
            defaultextension=f".{extension}",
            initialfile=initial_name,
            filetypes=filetypes,
        )
        if not destination:
            self._set_busy(False)
            self.status_var.set("\u5df2\u53d6\u6d88\u5bfc\u51fa\u3002")
            return

        self.progress.start(12)
        self.status_var.set(f"\u6b63\u5728\u751f\u6210 {extension.upper()} \u6587\u4ef6\u2026")
        worker = threading.Thread(
            target=self._write_worker,
            args=(result, Path(destination), extension),
            daemon=True,
        )
        worker.start()

    def _write_worker(
        self, result: FolderExport, destination: Path, extension: str
    ) -> None:
        try:
            if extension == "xlsx":
                write_xlsx(result.rows, destination)
            else:
                write_csv(result.rows, destination)
        except Exception as error:
            self.root.after(0, self._finish_error, str(error))
            return
        self.root.after(0, self._finish_success, result, destination)

    def _finish_error(self, message: str) -> None:
        self._set_busy(False)
        self.status_var.set("\u5bfc\u51fa\u5931\u8d25\u3002")
        messagebox.showerror("\u5bfc\u51fa\u5931\u8d25", message, parent=self.root)

    def _finish_success(self, result: FolderExport, destination: Path) -> None:
        self._set_busy(False)
        summary = export_summary(result)
        self.status_var.set(summary + f"\u3002\u5df2\u4fdd\u5b58\u5230\uff1a{destination}")
        messagebox.showinfo(
            "\u5bfc\u51fa\u5b8c\u6210",
            summary + f"\n\n\u4fdd\u5b58\u4f4d\u7f6e\uff1a\n{destination}",
            parent=self.root,
        )


def run_self_test() -> None:
    rows = [
        VideoRow(
            title="Self test",
            author="Exporter",
            published_at=1700000000,
            duration_seconds=61,
            play_count=123,
            url="https://www.bilibili.com/video/BV_TEST",
        )
    ]
    with tempfile.TemporaryDirectory() as directory:
        output_dir = Path(directory)
        csv_path = output_dir / "self-test.csv"
        xlsx_path = output_dir / "self-test.xlsx"
        write_csv(rows, csv_path)
        write_xlsx(rows, xlsx_path)
        if not csv_path.read_bytes().startswith(b"\xef\xbb\xbf"):
            raise ExportError("CSV self-test failed.")
        if not xlsx_path.read_bytes().startswith(b"PK"):
            raise ExportError("XLSX self-test failed.")


def main() -> None:
    root = tk.Tk()
    ExporterApp(root)
    root.mainloop()


if __name__ == "__main__":
    if "--self-test" in sys.argv:
        run_self_test()
    else:
        try:
            main()
        except Exception as error:
            messagebox.showerror(
                "\u542f\u52a8\u5931\u8d25",
                "\u7a0b\u5e8f\u65e0\u6cd5\u542f\u52a8\uff1a\n" + str(error),
            )
