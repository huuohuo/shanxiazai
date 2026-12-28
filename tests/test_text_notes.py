# -*- coding: utf-8 -*-
"""小红书 / 抖音纯文字作品解析、TXT 下载与前端选项测试。"""
import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import server

XHS_NID = "6b31ca7d000000000401bdd8"
XHS_URL = f"https://www.xiaohongshu.com/explore/{XHS_NID}?xsec_token=TOK%3D&xsec_source=pc_user"
DY_URL = "https://www.douyin.com/note/7384081802173943076"
ROOT = Path(__file__).resolve().parents[1]


def _xhs_html(note: dict) -> str:
    raw = json.dumps({"note": {"noteDetailMap": {XHS_NID: {"note": note}}}}, ensure_ascii=False)
    return "<!doctype html><html><script>window.__INITIAL_STATE__ = " + raw + "</script></html>"


class XhsTextNoteTests(unittest.TestCase):
    def _note(self):
        ts = int(time.mktime((2026, 12, 28, 12, 0, 0, 0, 0, -1)) * 1000)
        return {
            "type": "normal",
            "title": "纯文字标题",
            "desc": "第一行正文\n第二行正文",
            "time": ts,
            "xsecToken": "TOK=",
            "user": {"nickname": "作者B"},
            "imageList": [],
        }

    def test_pure_text_note_returns_txt_option(self):
        html = _xhs_html(self._note())
        with mock.patch.object(server, "_fetch_xhs_note_html", return_value=html):
            res = server.parse_xhs_gallery(XHS_URL)
        self.assertIsNotNone(res)
        data = res["data"]
        self.assertEqual(data["kind"], "text")
        self.assertEqual(data["info"]["title"], "纯文字标题")
        self.assertEqual(data["info"]["uploader"], "作者B")
        self.assertEqual(data["info"]["upload_date"], "2026-12-28")
        self.assertEqual(data["url"], XHS_URL)
        opt = data["options"][0]
        self.assertEqual((opt["id"], opt["kind"], opt["ext"], opt["label"]), ("t0", "text", "txt", "纯文字 · TXT"))
        self.assertTrue(opt["recommended"])
        internal = res["internal_options"]["t0"]
        self.assertEqual(internal["kind"], "text")
        self.assertIn("纯文字标题", internal["text"])
        self.assertIn("作者：作者B", internal["text"])
        self.assertIn("日期：2026-12-28", internal["text"])
        self.assertIn("第一行正文\n第二行正文", internal["text"])
        self.assertIn("原文：" + XHS_URL, internal["text"])
        self.assertEqual(res["engine"], "direct")
        self.assertEqual(res["gallery_urls"], [])

    def test_pure_text_without_title_uses_first_line(self):
        note = self._note()
        note["title"] = ""
        note["desc"] = "只有正文的第一行\n第二行内容"
        with mock.patch.object(server, "_fetch_xhs_note_html", return_value=_xhs_html(note)):
            res = server.parse_xhs_gallery(XHS_URL)
        self.assertIsNotNone(res)
        self.assertEqual(res["data"]["kind"], "text")
        self.assertEqual(res["data"]["info"]["title"], "只有正文的第一行")
        self.assertIn("第二行内容", res["internal_options"]["t0"]["text"])

    def test_empty_note_still_returns_none(self):
        with mock.patch.object(server, "_fetch_xhs_note_html", return_value=_xhs_html({"imageList": []})):
            self.assertIsNone(server.parse_xhs_gallery(XHS_URL))

    def test_parse_ytdlp_prefers_xhs_text_note(self):
        with mock.patch.object(server, "_fetch_xhs_note_html", return_value=_xhs_html(self._note())):
            res = server.parse_ytdlp(XHS_URL)
        self.assertEqual(res["data"]["kind"], "text")

    def test_xhs_video_note_appends_text_option(self):
        note = self._note()
        note["desc"] = "视频笔记正文\n第二行"
        note["video"] = {"media": {"stream": {"h264": []}}}
        video_result = {
            "data": {
                "kind": "video", "url": XHS_URL,
                "info": {"title": "视频笔记", "uploader": "作者B", "upload_date": "2026-12-28"},
                "options": [{"id": "v0", "kind": "video", "label": "1080P", "ext": "mp4"}],
            },
            "internal_options": {"v0": {"id": "v0", "kind": "video"}},
            "engine": "ytdlp", "source_url": XHS_URL, "thumb": None, "gallery_urls": [],
        }
        fake_ydl = mock.MagicMock()
        fake_ydl.__enter__.return_value.extract_info.return_value = {"title": "视频笔记"}
        fake_ytdlp = mock.MagicMock()
        fake_ytdlp.YoutubeDL.return_value = fake_ydl
        with mock.patch.object(server, "parse_xhs_gallery", return_value=None), \
                mock.patch.object(server, "yt_dlp", fake_ytdlp), \
                mock.patch.object(server, "_base_ytdlp_opts", return_value={}), \
                mock.patch.object(server, "build_ytdlp_result", return_value=video_result), \
                mock.patch.object(server, "_fetch_xhs_note_html", return_value=_xhs_html(note)):
            res = server.parse_ytdlp(XHS_URL)
        self.assertEqual([o["kind"] for o in res["data"]["options"]], ["video", "text"])
        self.assertEqual(res["data"]["options"][1]["label"], "笔记文字 · TXT")
        self.assertIn("视频笔记正文\n第二行", res["internal_options"]["t0"]["text"])
        self.assertEqual(res["internal_options"]["v0"]["note_text"], res["internal_options"]["t0"]["text"])
        self.assertEqual(res["internal_options"]["v0"]["note_filename"], "纯文字标题")
        # 已有文字选项时不重复追加
        with mock.patch.object(server, "_fetch_xhs_note_html", return_value=_xhs_html(note)):
            again = server._append_xhs_text_option(res, XHS_URL)
        self.assertEqual(len(again["data"]["options"]), 2)


class DouyinTextGalleryTests(unittest.TestCase):
    def _item(self, **over):
        item = {
            "aweme_id": "7384081802173943076",
            "desc": "抖音纯文字内容\n第二行",
            "author": {"nickname": "作者D"},
            "create_time": int(time.mktime((2026, 12, 27, 12, 0, 0, 0, 0, -1))),
            "video": {},
            "images": [],
            "statistics": {"play_count": 12},
        }
        item.update(over)
        return item

    def test_douyin_text_fallback_returns_txt(self):
        item = self._item()
        with mock.patch.object(server, "fetch_raw", return_value=(DY_URL, {}, {}, b"<html></html>")), \
                mock.patch.object(server, "_douyin_router_item", return_value=item):
            res = server.parse_douyin(DY_URL)
        self.assertEqual(res["data"]["kind"], "text")
        self.assertEqual(res["data"]["info"]["title"], "抖音纯文字内容")
        self.assertEqual(res["data"]["info"]["uploader"], "作者D")
        self.assertEqual(res["data"]["info"]["extractor"], "抖音")
        self.assertEqual(res["data"]["url"], DY_URL)
        opt = res["data"]["options"][0]
        self.assertEqual((opt["id"], opt["kind"], opt["ext"]), ("t0", "text", "txt"))
        txt = res["internal_options"]["t0"]["text"]
        self.assertIn("抖音纯文字内容", txt)
        self.assertIn("第二行", txt)
        self.assertIn("原文：" + DY_URL, txt)
        self.assertEqual(res["engine"], "direct")

    def test_douyin_image_note_still_returns_gallery(self):
        item = self._item(images=[
            {"url_list": ["https://p.example/1.webp", "https://p.example/1b.webp"]},
            {"url_list": ["https://p.example/2.webp"]},
        ])
        with mock.patch.object(server, "fetch_raw", return_value=(DY_URL, {}, {}, b"<html></html>")), \
                mock.patch.object(server, "_douyin_router_item", return_value=item), \
                mock.patch.object(server, "fetch_bytes", return_value=(b"IMG", "image/webp")):
            res = server.parse_douyin(DY_URL)
        self.assertEqual(res["data"]["kind"], "gallery")
        self.assertEqual(res["data"]["gallery_count"], 2)
        self.assertEqual(res["data"]["url"], DY_URL)
        self.assertEqual(res["internal_options"]["g0"]["urls"], [
            "https://p.example/1.webp", "https://p.example/2.webp",
        ])
        text_opt = next(o for o in res["data"]["options"] if o["kind"] == "text")
        self.assertEqual(text_opt["label"], "笔记文字 · TXT")
        self.assertIn("抖音纯文字内容", res["internal_options"]["t0"]["text"])
        self.assertIn("第二行", res["internal_options"]["t0"]["text"])
        self.assertEqual(res["internal_options"]["g0"]["note_text"], res["internal_options"]["t0"]["text"])
        self.assertEqual(res["internal_options"]["g0"]["note_filename"], "抖音纯文字内容 第二行")


class TextDownloadTests(unittest.TestCase):
    def test_text_option_picker_and_record(self):
        opts = [{"id": "t0", "kind": "text", "recommended": True, "label": "纯文字 · TXT"}]
        self.assertEqual(server.pick_batch_video_option(opts, "best")["id"], "t0")
        opts2 = [
            {"id": "g0", "kind": "gallery", "label": "图集 · 1 张"},
            {"id": "t0", "kind": "text", "recommended": True, "label": "纯文字 · TXT"},
        ]
        self.assertEqual(server.pick_batch_video_option(opts2, "best")["id"], "g0")
        with mock.patch.object(server, "record_download") as rd:
            server._record_download_from_job(
                "j1",
                {"opt": {"kind": "text"}, "url": DY_URL, "archive_key": "dy:1", "title": "纯文字"},
                {"path": "E:/Download/纯文字.txt", "size": 10},
            )
        rd.assert_called_once()
        self.assertEqual(rd.call_args[0][0], "dy:1")

    def test_run_direct_job_writes_txt(self):
        res = server.build_text_note_result(
            platform="小红书", extractor="小红书", source_url=XHS_URL, webpage_url=XHS_URL,
            title="纯文字标题", desc="正文内容\n第二行", uploader="作者B", upload_date="2026-12-28",
        )
        payload = {
            "opt": res["internal_options"]["t0"],
            "title": res["data"]["info"]["title"],
            "engine": "direct",
            "url": XHS_URL,
        }
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            out_dir = root / "out"
            out_dir.mkdir()
            with mock.patch.object(server, "TEMP_DIR", root / "temp"), \
                    mock.patch.object(server, "get_settings", return_value={
                        "download_dir": str(out_dir), "organize_folders": False,
                        "filename_template": "", "speed_limit_kb": 0,
                    }), \
                    mock.patch.object(server, "update_job"), \
                    mock.patch.object(server, "_record_download_from_job"):
                server.run_direct_job("jobtxt", payload, threading.Event())
            txts = list(out_dir.glob("*.txt"))
            self.assertEqual(len(txts), 1)
            self.assertEqual(txts[0].name, "纯文字标题.txt")
            content = txts[0].read_text(encoding="utf-8")
            self.assertIn("纯文字标题", content)
            self.assertIn("作者：作者B", content)
            self.assertIn("正文内容\n第二行", content)
            self.assertIn("原文：" + XHS_URL, content)

    def test_frontend_has_text_kind(self):
        html = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
        self.assertIn("text:     { label: '文本'", html)
        self.assertIn("'video', 'gallery', 'text'", html)


if __name__ == "__main__":
    unittest.main()