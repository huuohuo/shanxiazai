# -*- coding: utf-8 -*-
"""小红书图文笔记解析与原图直接保存、主页抓取上限测试。"""
import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import homepages
import server

NID = "6b31ca7d000000000401bdd8"
NOTE_URL = (
    f"https://www.xiaohongshu.com/explore/{NID}"
    "?xsec_token=ABSbC-QS8q35enRoeDiIF_rS8Qe5Q_84TLBoP4BjZrC5s%3D&xsec_source=pc_user"
)


def _state(note: dict) -> str:
    raw = json.dumps({"note": {"noteDetailMap": {NID: {"note": note}}}}, ensure_ascii=False)
    # 模拟小红书脚本里的 JS undefined 和空值
    raw = raw.replace('"tagList": []', '"tagList": undefined')
    return "<!doctype html><html><script>window.__INITIAL_STATE__ = " + raw + "</script></html>"


def _image_note(**over):
    ts = int(time.mktime((2026, 12, 28, 12, 0, 0, 0, 0, -1)) * 1000)
    note = {
        "type": "normal",
        "title": "测试图文",
        "desc": "正文内容\n第二行",
        "time": ts,
        "xsecToken": "TOK=",
        "user": {"nickname": "作者A"},
        "tagList": [],
        "imageList": [
            {
                "infoList": [
                    {"imageScene": "WB_PRV", "url": "http://img.example/prv1.jpg"},
                    {"imageScene": "WB_DFT", "url": "http://img.example/dft1.jpg"},
                ],
                "urlDefault": "http://img.example/default1.jpg",
            },
            {"urlDefault": "https://img.example/default2.jpg"},
            {"url": "http://img.example/only3.jpg"},
        ],
    }
    note.update(over)
    return note


class XhsGalleryParsingTests(unittest.TestCase):
    def test_pick_image_url_prefers_dft_and_upgrades_https(self):
        img = {
            "infoList": [
                {"imageScene": "WB_PRV", "url": "http://cdn/prv.jpg"},
                {"imageScene": "WB_DFT", "url": "http://cdn/dft.jpg"},
            ],
            "urlDefault": "http://cdn/default.jpg",
        }
        self.assertEqual(server._xhs_pick_image_url(img), "https://cdn/dft.jpg")
        self.assertEqual(
            server._xhs_pick_image_url({"infoList": [], "urlDefault": "http://cdn/default.jpg"}),
            "https://cdn/default.jpg",
        )
        self.assertEqual(
            server._xhs_pick_image_url({"infoList": [{"imageScene": "WB_PRV", "url": "http://cdn/prv.jpg"}]}),
            "https://cdn/prv.jpg",
        )
        self.assertEqual(server._xhs_pick_image_url({"infoList": []}), "")

    def test_state_parser_handles_js_undefined(self):
        html = _state(_image_note())
        state = server._xhs_state_from_html(html)
        self.assertIsInstance(state, dict)
        note = server._xhs_note_from_html(html, NID)
        self.assertEqual(note["title"], "测试图文")
        self.assertEqual(len(note["imageList"]), 3)
        self.assertIsNone(server._xhs_note_from_html("<html>no state</html>", NID))

    def test_parse_gallery_result_shape(self):
        html = _state(_image_note())
        with mock.patch.object(server, "_fetch_xhs_note_html", return_value=html), \
                mock.patch.object(server, "fetch_bytes", return_value=(b"THUMB", "image/jpeg")) as fb:
            res = server.parse_xhs_gallery(NOTE_URL)
        self.assertIsNotNone(res)
        data = res["data"]
        self.assertEqual(data["kind"], "gallery")
        self.assertEqual(data["gallery_count"], 3)
        self.assertEqual(data["url"], f"https://www.xiaohongshu.com/explore/{NID}?xsec_token=TOK%3D&xsec_source=pc_user")
        self.assertEqual(data["info"]["title"], "测试图文")
        self.assertEqual(data["info"]["uploader"], "作者A")
        self.assertEqual(data["info"]["upload_date"], "2026-12-28")
        self.assertEqual(data["info"]["extractor"], "小红书")
        opt = data["options"][0]
        self.assertEqual((opt["id"], opt["kind"], opt["ext"], opt["count"]), ("g0", "gallery", "jpg", 3))
        self.assertEqual(opt["label"], "图文 · 3 张")
        self.assertIn("不打包", opt["note"])
        self.assertTrue(opt["recommended"])
        internal = res["internal_options"]["g0"]
        self.assertEqual(internal["urls"], [
            "https://img.example/dft1.jpg",
            "https://img.example/default2.jpg",
            "https://img.example/only3.jpg",
        ])
        self.assertEqual(internal["headers"]["Referer"], "https://www.xiaohongshu.com/")
        self.assertEqual(res["engine"], "direct")
        self.assertEqual(res["gallery_headers"]["Referer"], "https://www.xiaohongshu.com/")
        self.assertEqual(res["gallery_urls"], internal["urls"])
        self.assertEqual(res["thumb"], (b"THUMB", "image/jpeg"))
        fb.assert_called_once()
        self.assertEqual(fb.call_args.kwargs["referer"], "https://www.xiaohongshu.com/")
        # 图文笔记同时提供「笔记文字」TXT 选项，正文可直接保存
        self.assertEqual(len(data["options"]), 2)
        text_opt = data["options"][1]
        self.assertEqual((text_opt["id"], text_opt["kind"], text_opt["ext"]), ("t0", "text", "txt"))
        self.assertEqual(text_opt["label"], "笔记文字 · TXT")
        self.assertFalse(text_opt["recommended"])
        text_body = res["internal_options"]["t0"]["text"]
        self.assertEqual(internal["note_text"], text_body)
        self.assertEqual(internal["note_filename"], "测试图文")
        self.assertIn("测试图文", text_body)
        self.assertIn("作者：作者A", text_body)
        self.assertIn("日期：2026-12-28", text_body)
        self.assertIn("正文内容\n第二行", text_body)
        self.assertIn("原文：https://www.xiaohongshu.com/explore/" + NID, text_body)

    def test_parse_gallery_falls_back_for_video_note(self):
        html = _state(_image_note(type="video", video={"media": {"stream": {}}}))
        with mock.patch.object(server, "_fetch_xhs_note_html", return_value=html):
            self.assertIsNone(server.parse_xhs_gallery(NOTE_URL))

    def test_parse_gallery_returns_text_for_no_image_note_and_none_when_empty(self):
        with mock.patch.object(server, "_fetch_xhs_note_html", return_value=_state(_image_note(imageList=[]))):
            res = server.parse_xhs_gallery(NOTE_URL)
            self.assertIsNotNone(res)
            self.assertEqual(res["data"]["kind"], "text")
        with mock.patch.object(server, "_fetch_xhs_note_html", return_value=_state({"type": "normal", "imageList": []})):
            self.assertIsNone(server.parse_xhs_gallery(NOTE_URL))
        with mock.patch.object(server, "_fetch_xhs_note_html", side_effect=RuntimeError("network")):
            self.assertIsNone(server.parse_xhs_gallery(NOTE_URL))
        self.assertIsNone(server.parse_xhs_gallery("https://www.bilibili.com/video/BV1xx411c7mD"))

    def test_finish_session_keeps_gallery_headers(self):
        raw = {
            "engine": "direct", "source_url": NOTE_URL, "internal_options": {"g0": {"id": "g0"}},
            "data": {"kind": "gallery", "url": NOTE_URL, "info": {"title": "测试"}, "options": []},
            "thumb": None, "gallery_urls": ["https://img.example/1.jpg"],
            "gallery_headers": {"Referer": "https://www.xiaohongshu.com/"},
        }
        with mock.patch.object(server, "get_download_record", return_value=None):
            out = server.finish_media_session(raw)
        sess = server.get_session(out["sid"])
        self.assertEqual(sess["gallery_headers"]["Referer"], "https://www.xiaohongshu.com/")
        self.assertEqual(sess["gallery_urls"], ["https://img.example/1.jpg"])


class XhsGalleryDownloadTests(unittest.TestCase):
    def test_batch_option_picker_accepts_gallery(self):
        opts = [{"id": "g0", "kind": "gallery", "recommended": True, "label": "图文 · 2 张"}]
        self.assertEqual(server.pick_batch_video_option(opts, "best")["id"], "g0")
        self.assertIsNone(server.pick_batch_video_option([{"id": "a0", "kind": "audio"}], "best"))

    def test_add_playlist_jobs_uses_gallery_option(self):
        parsed = {
            "sid": "sid1", "kind": "gallery",
            "options": [{"id": "g0", "kind": "gallery", "recommended": True, "label": "图文 · 2 张"}],
            "info": {"title": "测试图文"},
        }
        with mock.patch.object(server, "parse_any", return_value=parsed), \
                mock.patch.object(server, "add_job", return_value={"id": "j1", "title": "测试图文"}) as aj, \
                mock.patch.object(server, "get_settings", return_value={"playlist_jobs": 30}), \
                mock.patch.object(server, "get_download_record", return_value=None), \
                mock.patch.object(server, "media_archive_key", return_value=""):
            out = server.add_playlist_jobs([{"url": "https://www.xiaohongshu.com/explore/abc", "title": "测试图文", "index": 1}])
        self.assertEqual(len(out["added"]), 1)
        self.assertEqual(aj.call_args[0][0], "sid1")
        self.assertEqual(aj.call_args[0][1], "g0")

    def test_run_direct_job_saves_gallery_images_without_zip(self):
        calls = []

        def fake_fetch(url, ua=None, referer=None, timeout=0, max_bytes=0):
            calls.append((url, ua, referer))
            return (f"IMG-{len(calls)}".encode(), "image/jpeg")

        payload = {
            "opt": {
                "id": "g0", "kind": "gallery", "label": "图文 · 2 张", "ext": "jpg",
                "urls": ["https://img.example/1.jpg", "https://img.example/2.jpg"],
                "headers": {"User-Agent": server.DESKTOP_UA, "Referer": "https://www.xiaohongshu.com/"},
            },
            "title": "测试图文",
        }
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            out_dir = root / "out"
            out_dir.mkdir()
            with mock.patch.object(server, "TEMP_DIR", root / "temp"), \
                    mock.patch.object(server, "fetch_bytes", side_effect=fake_fetch), \
                    mock.patch.object(server, "get_settings", return_value={
                        "download_dir": str(out_dir), "organize_folders": False,
                        "filename_template": "", "speed_limit_kb": 0,
                    }), \
                    mock.patch.object(server, "update_job"), \
                    mock.patch.object(server, "_record_download_from_job"):
                server.run_direct_job("job1", payload, threading.Event())
            self.assertEqual(list(out_dir.glob("*.zip")), [])
            files = sorted(out_dir.iterdir(), key=lambda p: p.name)
            self.assertEqual([p.name for p in files], ["测试图文_01.jpg", "测试图文_02.jpg"])
            self.assertEqual(files[0].read_bytes(), b"IMG-1")
            self.assertEqual(files[1].read_bytes(), b"IMG-2")
            self.assertEqual(len(calls), 2)
            self.assertEqual(calls[0][1], server.DESKTOP_UA)
            self.assertEqual(calls[0][2], "https://www.xiaohongshu.com/")

    def test_run_direct_job_gallery_saves_companion_text(self):
        payload = {
            "opt": {
                "id": "g0", "kind": "gallery", "label": "图文 · 2 张", "ext": "jpg",
                "urls": ["https://img.example/1.jpg", "https://img.example/2.jpg"],
                "headers": {"User-Agent": server.DESKTOP_UA, "Referer": "https://www.xiaohongshu.com/"},
                "note_text": "自动保存的笔记标题\n\n作者：作者A\n正文内容",
                "note_filename": "自动保存的笔记标题",
            },
            "title": "自动保存的笔记标题",
            "note_folder": "2026-12-28 自动保存的笔记标题",
        }
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            out_dir = root / "out"
            out_dir.mkdir()
            with mock.patch.object(server, "TEMP_DIR", root / "temp"), \
                    mock.patch.object(server, "fetch_bytes", return_value=(b"IMG" * 20, "image/jpeg")), \
                    mock.patch.object(server, "get_settings", return_value={
                        "download_dir": str(out_dir), "organize_folders": False,
                        "filename_template": "", "speed_limit_kb": 0,
                    }), \
                    mock.patch.object(server, "update_job") as uj, \
                    mock.patch.object(server, "_record_download_from_job"):
                server.run_direct_job("jobtext", payload, threading.Event())
            note_dir = out_dir / "2026-12-28 自动保存的笔记标题"
            names = sorted(p.name for p in note_dir.iterdir())
            self.assertEqual(names, [
                "自动保存的笔记标题.txt", "自动保存的笔记标题_01.jpg", "自动保存的笔记标题_02.jpg",
            ])
            txt = (note_dir / "自动保存的笔记标题.txt").read_text(encoding="utf-8")
            self.assertIn("正文内容", txt)
            # 主文件仍是图片，不会被 txt 抢占
            done_call = uj.call_args_list[-1]
            self.assertEqual(done_call.kwargs["filename"], "自动保存的笔记标题_01.jpg")
            self.assertEqual(done_call.kwargs["filepath"], str(note_dir / "自动保存的笔记标题_01.jpg"))

    def test_note_folder_name(self):
        self.assertEqual(
            server._note_folder_name({
                "extractor": "小红书", "title": "12.28 午间", "upload_date": "2026-12-28",
            }, "gallery"),
            "2026-12-28 12.28 午间",
        )
        self.assertEqual(
            server._note_folder_name({
                "extractor": "抖音", "title": "抖音图文", "upload_date": "2026-12-27",
            }, "gallery"),
            "2026-12-27 抖音图文",
        )
        self.assertEqual(
            server._note_folder_name({
                "extractor": "BiliBili", "title": "普通视频", "upload_date": "2026-12-27",
            }, "video"),
            "",
        )
        self.assertEqual(
            server._note_folder_name({"extractor": "小红书", "title": "笔记"}, "cover"),
            "",
        )
        payload = {
            "opt": {
                "id": "g0", "kind": "gallery", "label": "图文 · 1 张", "ext": "jpg",
                "urls": ["https://img.example/only.jpg"],
                "headers": {"User-Agent": server.DESKTOP_UA, "Referer": "https://www.xiaohongshu.com/"},
            },
            "title": "单张图文",
        }
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            out_dir = root / "out"
            out_dir.mkdir()
            with mock.patch.object(server, "TEMP_DIR", root / "temp"), \
                    mock.patch.object(server, "fetch_bytes", return_value=(b"ONLY", "image/png")), \
                    mock.patch.object(server, "get_settings", return_value={
                        "download_dir": str(out_dir), "organize_folders": False,
                        "filename_template": "", "speed_limit_kb": 0,
                    }), \
                    mock.patch.object(server, "update_job"), \
                    mock.patch.object(server, "_record_download_from_job"):
                server.run_direct_job("job2", payload, threading.Event())
            self.assertEqual([p.name for p in out_dir.iterdir()], ["单张图文.png"])
            self.assertEqual((out_dir / "单张图文.png").read_bytes(), b"ONLY")

    def test_xhs_fetch_error_messages(self):
        self.assertIn(
            "300011",
            server._xhs_fetch_error_message(
                "https://www.xiaohongshu.com/website-login/error?error_code=300011"
                "&error_msg=%E8%B4%A6%E5%8F%B7%E5%BC%82%E5%B8%B8%EF%BC%8C%E8%AF%B7%E7%A8%8D%E5%90%8E%E9%87%8D%E8%AF%95"
            ),
        )
        self.assertIn(
            "暂时无法查看",
            server._xhs_fetch_error_message(
                "https://www.xiaohongshu.com/website-login/error?error_code=300031"
            ),
        )
        self.assertIn(
            "需要登录",
            server._xhs_fetch_error_message("https://www.xiaohongshu.com/login?redirectPath=x"),
        )
        self.assertEqual(
            server._xhs_fetch_error_message(f"https://www.xiaohongshu.com/explore/{NID}?xsec_token=TOK"),
            "",
        )

    def test_parse_xhs_gallery_propagates_security_error(self):
        with mock.patch.object(
            server, "_fetch_xhs_note_html",
            side_effect=server.UserError("小红书暂时限制访问这篇笔记（安全限制 300011）"),
        ):
            with self.assertRaises(server.UserError) as ctx:
                server.parse_xhs_gallery(NOTE_URL)
        self.assertIn("300011", str(ctx.exception))


class HomepageLimitTests(unittest.TestCase):
    def test_setting_accepts_up_to_500(self):
        with mock.patch.object(server, "get_settings", return_value={"homepage_items": 500}):
            self.assertEqual(server._homepage_limit(), 500)
        with mock.patch.object(server, "get_settings", return_value={"homepage_items": 9999}):
            self.assertEqual(server._homepage_limit(), 500)
        self.assertEqual(homepages.MAX_HOMEPAGE_ITEMS, 500)

    def test_parse_homepage_passes_full_limit_to_browser(self):
        hp = {"platform": "xiaohongshu", "label": "小红书主页"}
        with mock.patch.object(server, "_homepage_limit", return_value=500), \
                mock.patch.object(server, "parse_profile_with_browser", return_value={"ok": True}) as m:
            server.parse_homepage("https://www.xiaohongshu.com/user/profile/abc123456789", hp)
        self.assertEqual(m.call_args[0][2], 500)

    def test_extract_profile_entries_limit_not_capped_at_100(self):
        anchors = [
            {"href": f"/explore/{i:024x}", "title": f"笔记 {i}"}
            for i in range(1, 151)
        ]
        entries = homepages.extract_profile_entries("xiaohongshu", anchors, 500)
        self.assertEqual(len(entries), 150)

    def test_ui_input_max_and_copy_updated(self):
        html = (Path(__file__).resolve().parents[1] / "static" / "index.html").read_text(encoding="utf-8")
        self.assertIn('id="setHomepageItems" class="text-input" type="number" min="1" max="500"', html)
        self.assertNotIn("最多抓取 50 条", html)
        self.assertIn("最高 500 条", html)


if __name__ == "__main__":
    unittest.main()