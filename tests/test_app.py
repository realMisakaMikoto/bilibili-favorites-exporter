from __future__ import annotations

import csv
import json
import tempfile
import unittest
import urllib.request
import zipfile
from datetime import datetime
from pathlib import Path

from openpyxl import load_workbook

from app import (
    BilibiliClient,
    ExportError,
    VideoRow,
    _cookie_jar,
    export_summary,
    format_duration,
    normalize_media,
    parse_cookie_text,
    parse_media_id,
    write_csv,
    write_xlsx,
)


class ParseMediaIdTests(unittest.TestCase):
    def test_full_url(self) -> None:
        self.assertEqual(
            parse_media_id(
                "https://www.bilibili.com/medialist/detail/ml123456789"
            ),
            "123456789",
        )

    def test_plain_values(self) -> None:
        self.assertEqual(parse_media_id("ml123"), "123")
        self.assertEqual(parse_media_id("123"), "123")

    def test_rejects_video_url(self) -> None:
        with self.assertRaises(ExportError):
            parse_media_id("https://www.bilibili.com/video/BV123")


class FormattingTests(unittest.TestCase):
    def test_duration_supports_more_than_one_day(self) -> None:
        self.assertEqual(format_duration(90061), "25:01:01")

    def test_normalizes_regular_video(self) -> None:
        row = normalize_media(
            {
                "id": 1,
                "type": 2,
                "title": "Title",
                "upper": {"name": "Author"},
                "pubtime": 1700000000,
                "duration": 61,
                "cnt_info": {"play": 1234},
                "bvid": "BV_TEST",
                "link": "bilibili://video/1",
            }
        )
        self.assertEqual(row.url, "https://www.bilibili.com/video/BV_TEST")
        self.assertEqual(row.play_count, 1234)

    def test_special_content_prefers_https_link(self) -> None:
        row = normalize_media(
            {
                "id": 815492,
                "type": 24,
                "title": "Episode",
                "upper": None,
                "cnt_info": {"play": 0},
                "link": "https://www.bilibili.com/bangumi/play/ep815492",
            }
        )
        self.assertEqual(
            row.url, "https://www.bilibili.com/bangumi/play/ep815492"
        )
        self.assertEqual(row.author, "")
        self.assertEqual(row.play_count, 0)


class CookieTests(unittest.TestCase):
    def test_cookie_editor_json_filters_domain_and_unneeded_values(self) -> None:
        source = json.dumps(
            [
                {
                    "domain": ".bilibili.com",
                    "name": "SESSDATA",
                    "value": "session-value",
                },
                {
                    "domain": "api.bilibili.com",
                    "name": "buvid3",
                    "value": "device-value",
                },
                {
                    "domain": ".bilibili.com",
                    "name": "bili_jct",
                    "value": "not-retained",
                },
                {
                    "domain": ".example.com",
                    "name": "DedeUserID",
                    "value": "not-retained",
                },
            ]
        )

        cookies = parse_cookie_text(source)

        self.assertEqual(
            cookies,
            {"SESSDATA": "session-value", "buvid3": "device-value"},
        )

    def test_netscape_cookie_file_is_supported(self) -> None:
        source = (
            "# Netscape HTTP Cookie File\n"
            "#HttpOnly_.bilibili.com\tTRUE\t/\tTRUE\t0\tSESSDATA\tvalue==\n"
            ".bilibili.com\tTRUE\t/\tTRUE\t0\tDedeUserID\t12345\n"
        )
        self.assertEqual(
            parse_cookie_text(source),
            {"SESSDATA": "value==", "DedeUserID": "12345"},
        )

    def test_cookie_header_keeps_equals_and_filters_csrf_token(self) -> None:
        cookies = parse_cookie_text(
            "Cookie: SESSDATA=abc==; buvid4=device; bili_jct=drop-me"
        )
        self.assertEqual(cookies, {"SESSDATA": "abc==", "buvid4": "device"})

    def test_missing_session_cookie_is_rejected(self) -> None:
        with self.assertRaisesRegex(ExportError, "SESSDATA"):
            parse_cookie_text("buvid3=device")

    def test_conflicting_or_control_character_values_are_rejected(self) -> None:
        secret = "secret-sentinel-value"
        with self.assertRaisesRegex(ExportError, "\u51b2\u7a81") as context:
            parse_cookie_text(f"SESSDATA={secret}; SESSDATA=two")
        self.assertNotIn(secret, str(context.exception))
        with self.assertRaisesRegex(ExportError, "\u975e\u6cd5\u5b57\u7b26"):
            parse_cookie_text("SESSDATA=one\r\nInjected: value")

        for source in (
            json.dumps(
                [
                    {
                        "domain": ".bilibili.com",
                        "name": "SESSDATA",
                        "value": "ok; bili_jct=injected",
                    }
                ]
            ),
            ".bilibili.com\tTRUE\t/\tTRUE\t0\tSESSDATA\tok; bili_jct=injected",
        ):
            with self.subTest(source=source):
                with self.assertRaisesRegex(ExportError, "\u975e\u6cd5\u5b57\u7b26"):
                    parse_cookie_text(source)

    def test_cookie_jar_only_sends_credentials_to_bilibili_domains(self) -> None:
        jar = _cookie_jar({"SESSDATA": "secret"})
        allowed = urllib.request.Request("https://api.bilibili.com/x/test")
        jar.add_cookie_header(allowed)
        self.assertEqual(allowed.get_header("Cookie"), "SESSDATA=secret")

        for url in (
            "https://evilbilibili.com/",
            "https://bilibili.com.example.com/",
        ):
            blocked = urllib.request.Request(url)
            jar.add_cookie_header(blocked)
            self.assertIsNone(blocked.get_header("Cookie"))


class FakeClient(BilibiliClient):
    def __init__(self, responses: list[dict]) -> None:
        super().__init__(warm_up=False, page_delay=0, sleep=lambda _seconds: None)
        self.responses = responses
        self.calls: list[tuple[str, dict]] = []

    def _request_json(self, path: str, params: dict) -> dict:
        self.calls.append((path, params))
        return self.responses.pop(0)


class LoginValidationTests(unittest.TestCase):
    def test_valid_login_returns_account_summary(self) -> None:
        client = FakeClient(
            [{"code": 0, "data": {"isLogin": True, "mid": 123, "uname": "User"}}]
        )
        client.auth_cookies = {"SESSDATA": "test"}
        self.assertEqual(client.validate_login(), ("User", 123))

    def test_expired_login_is_rejected(self) -> None:
        client = FakeClient(
            [{"code": 0, "data": {"isLogin": False, "mid": 0}}]
        )
        client.auth_cookies = {"SESSDATA": "test"}
        with self.assertRaisesRegex(ExportError, "\u65e0\u6548"):
            client.validate_login()


class PaginationTests(unittest.TestCase):
    def test_short_page_does_not_stop_when_has_more_is_true(self) -> None:
        item_a = {
            "id": 1,
            "type": 2,
            "title": "A",
            "upper": {"name": "One"},
            "pubtime": 1,
            "duration": 2,
            "cnt_info": {"play": 3},
            "bvid": "BV_A",
        }
        item_b = {
            "id": 2,
            "type": 2,
            "title": "B",
            "upper": {"name": "Two"},
            "pubtime": 4,
            "duration": 5,
            "cnt_info": {"play": 6},
            "bvid": "BV_B",
        }
        hidden = {"id": 3, "type": 2, "bvid": "BV_HIDDEN"}
        client = FakeClient(
            [
                {
                    "code": 0,
                    "data": {
                        "info": {"title": "Folder", "media_count": 3},
                        "medias": [item_a],
                        "has_more": True,
                    },
                },
                {
                    "code": 0,
                    "data": {"medias": [item_a, item_b], "has_more": False},
                },
                {
                    "code": 0,
                    "data": [
                        {"id": 1, "type": 2, "bvid": "BV_A"},
                        hidden,
                        {"id": 2, "type": 2, "bvid": "BV_B"},
                    ],
                },
            ]
        )

        result = client.fetch_folder("123")

        self.assertEqual([row.url for row in result.rows], [
            "https://www.bilibili.com/video/BV_A",
            "https://www.bilibili.com/video/BV_HIDDEN",
            "https://www.bilibili.com/video/BV_B",
        ])
        self.assertEqual(result.readable_count, 2)
        self.assertEqual(result.unavailable_count, 1)
        list_calls = [call for call in client.calls if call[0].endswith("/list")]
        self.assertEqual(len(list_calls), 2)
        self.assertEqual(list_calls[0][1]["ps"], 40)

    def test_access_error_for_null_data(self) -> None:
        client = FakeClient([{"code": 0, "data": None}])
        with self.assertRaisesRegex(ExportError, "\\u6536\\u85cf\\u5939"):
            client.fetch_folder("123")

    def test_non_list_ids_marks_partial_export(self) -> None:
        item = {
            "id": 1,
            "type": 2,
            "title": "A",
            "upper": {"name": "One"},
            "pubtime": 1,
            "duration": 2,
            "cnt_info": {"play": 3},
            "bvid": "BV_A",
        }
        client = FakeClient(
            [
                {
                    "code": 0,
                    "data": {
                        "info": {"title": "Folder", "media_count": 3},
                        "medias": [item],
                        "has_more": False,
                    },
                },
                {"code": 0, "data": {"unexpected": True}},
            ]
        )
        result = client.fetch_folder("123")
        summary = export_summary(result)
        self.assertIn("\u90e8\u5206\u5bfc\u51fa", summary)
        self.assertIn("2 \u6761", summary)
        self.assertIn("\u5f02\u5e38\u6570\u636e", summary)


class CsvTests(unittest.TestCase):
    def test_writes_bom_six_columns_and_escapes_formulas(self) -> None:
        rows = [
            VideoRow(
                title="=FORMULA()",
                author="Author",
                published_at=1700000000,
                duration_seconds=61,
                play_count=123,
                url="https://www.bilibili.com/video/BV_TEST",
            )
        ]
        with tempfile.TemporaryDirectory() as directory:
            destination = Path(directory) / "output.csv"
            write_csv(rows, destination)
            raw = destination.read_bytes()
            self.assertTrue(raw.startswith(b"\xef\xbb\xbf"))
            with destination.open("r", encoding="utf-8-sig", newline="") as source:
                table = list(csv.reader(source))
        self.assertEqual(len(table[0]), 6)
        self.assertEqual(table[1][0], "'=FORMULA()")
        self.assertEqual(table[1][3], "00:01:01")
        self.assertEqual(table[1][4], "123")


class XlsxTests(unittest.TestCase):
    def test_preserves_beijing_time_and_neutralizes_formula_title(self) -> None:
        rows = [
            VideoRow(
                title="=1+1",
                author="Author",
                published_at=1700000000,
                duration_seconds=61,
                play_count=123,
                url="https://www.bilibili.com/video/BV_TEST",
            )
        ]
        with tempfile.TemporaryDirectory() as directory:
            destination = Path(directory) / "output.xlsx"
            write_xlsx(rows, destination)
            workbook = load_workbook(destination)
            worksheet = workbook.active
            with zipfile.ZipFile(destination) as archive:
                worksheet_xml = archive.read("xl/worksheets/sheet1.xml").decode(
                    "utf-8"
                )
                shared_strings = (
                    archive.read("xl/sharedStrings.xml").decode("utf-8")
                    if "xl/sharedStrings.xml" in archive.namelist()
                    else ""
                )
        self.assertNotIn("<f>1+1</f>", worksheet_xml)
        self.assertIn("=1+1", worksheet_xml + shared_strings)
        # 2023-11-15 06:13:20 in Excel's 1900 date system.
        self.assertRegex(worksheet_xml, r"45245\.25925[0-9]+")
        self.assertEqual(worksheet.freeze_panes, "A2")
        self.assertEqual(worksheet["A2"].value, "=1+1")
        self.assertEqual(worksheet["A2"].data_type, "s")
        self.assertEqual(worksheet["C2"].value, datetime(2023, 11, 15, 6, 13, 20))
        self.assertEqual(worksheet["D2"].number_format, "[h]:mm:ss")
        self.assertEqual(worksheet["E2"].value, 123)
        self.assertEqual(
            worksheet["F2"].hyperlink.target,
            "https://www.bilibili.com/video/BV_TEST",
        )


if __name__ == "__main__":
    unittest.main()
