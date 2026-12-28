# -*- coding: utf-8 -*-
"""小红书短链 / 登录态复用 / 主页令牌补全回归测试。"""
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

import homepages
import server

PROFILE_URL = (
    "https://www.xiaohongshu.com/user/profile/66b329c0000000001d023ecc"
    "?xsec_token=YBqH_aZEaST9PmILsRau374Kc2gb8Owfl6c-l5o8iBygU%3D&xsec_source=app_share"
)
NOTE_URL = (
    "https://www.xiaohongshu.com/explore/6b31ca7d000000000401bdd8"
    "?xsec_token=ABSbC-QS8q35enRoeDiIF_rS8Qe5Q_84TLBoP4BjZrC5s%3D&xsec_source=pc_user"
)


class XhsParsingTests(unittest.TestCase):
    def test_unwrap_login_redirect_restores_target(self):
        target = "https://www.xiaohongshu.com/user/profile/abc?xsec_token=tok%3D&xsec_source=app_share"
        login = "https://www.xiaohongshu.com/login?redirectPath=" + homepages.urllib.parse.quote(target, safe="")
        self.assertEqual(homepages.unwrap_login_redirect(login), target)
        self.assertEqual(homepages.unwrap_login_redirect(PROFILE_URL), PROFILE_URL)
        self.assertEqual(
            homepages.unwrap_login_redirect("https://www.xiaohongshu.com/login?redirectPath=https%3A%2F%2Fevil.example%2F"),
            "https://www.xiaohongshu.com/login?redirectPath=https%3A%2F%2Fevil.example%2F",
        )

    def test_short_link_first_hop_is_not_followed_to_login(self):
        login = "https://www.xiaohongshu.com/login?redirectPath=" + homepages.urllib.parse.quote(PROFILE_URL, safe="")

        class FakeOpener:
            def open(self, req, timeout=0):
                raise urllib.error.HTTPError(req.full_url, 302, "Found", {"Location": login}, None)

        with mock.patch.object(homepages, "is_profile_short_url", return_value=True), \
                mock.patch.object(homepages.urllib.request, "build_opener", return_value=FakeOpener()):
            got = homepages.resolve_short_url("https://xhslink.com/o/abc")
        self.assertEqual(got, PROFILE_URL)
        self.assertEqual(homepages.detect_homepage(got)["platform"], "xiaohongshu")

    def test_xhs_note_id_supports_all_card_url_forms(self):
        nid = "6b31ca7d000000000401bdd8"
        for url in (
            f"https://www.xiaohongshu.com/explore/{nid}?xsec_token=x",
            f"https://www.xiaohongshu.com/discovery/item/{nid}",
            f"https://www.xiaohongshu.com/user/profile/66b329c0000000001d023ecc/{nid}?xsec_token=x&xsec_source=pc_user",
        ):
            self.assertEqual(homepages.xhs_note_id(url), nid, url)
        self.assertEqual(homepages.xhs_note_id("https://www.xiaohongshu.com/user/profile/66b329c0000000001d023ecc"), "")
        self.assertEqual(homepages.xhs_note_id("not a url"), "")

    def test_profile_entries_keep_xsec_token_over_hidden_plain_link(self):
        nid = "6b31ca7d000000000401bdd8"
        base = "https://www.xiaohongshu.com/user/profile/66b329c0000000001d023ecc"
        anchors = [
            {"href": f"/explore/{nid}", "title": "隐藏占位"},
            {"href": f"{base}/{nid}?xsec_token=TOKEN%3D&xsec_source=pc_user", "title": "12.28 午间"},
            {"href": f"/explore/{nid}", "title": "另一个占位"},
        ]
        entries = homepages.extract_profile_entries("xiaohongshu", anchors, 10)
        self.assertEqual(len(entries), 1)
        self.assertIn("xsec_token=", entries[0]["url"])
        self.assertIn("xsec_source=pc_user", entries[0]["url"])
        self.assertEqual(entries[0]["title"], "12.28 午间")
        self.assertEqual(homepages.xhs_note_id(entries[0]["url"]), nid)

    def test_apply_xhs_tokens_fills_missing_note_tokens(self):
        nid = "6b2cd5e8000000000f029244"
        entries = [{"index": 1, "title": "5", "url": f"https://www.xiaohongshu.com/explore/{nid}"}]
        homepages.apply_xhs_tokens(entries, {nid: "TOK+/="})
        self.assertIn("xsec_token=TOK%2B%2F%3D", entries[0]["url"])
        self.assertIn("xsec_source=pc_user", entries[0]["url"])
        self.assertEqual(homepages.xhs_note_id(entries[0]["url"]), nid)
        # 已有令牌的条目不被覆盖
        keep = "https://www.xiaohongshu.com/explore/abc?xsec_token=OLD&xsec_source=pc_user"
        entries2 = [{"index": 1, "title": "x", "url": keep}]
        homepages.apply_xhs_tokens(entries2, {nid: "NEW"})
        self.assertEqual(entries2[0]["url"], keep)


class XhsErrorTests(unittest.TestCase):
    def test_login_redirect_in_unsupported_url_is_not_cookie_error(self):
        msg = server.nice_error(
            "ERROR: Unsupported URL: https://www.xiaohongshu.com/login?redirectPath=https%3A%2F%2Fwww.xiaohongshu.com%2Fuser%2Fprofile%2Fabc"
        )
        self.assertIn("暂不支持这个链接", msg)
        self.assertNotIn("cookies.txt", msg)

    def test_invalid_note_token_message(self):
        msg = server.nice_error("ERROR: [XiaoHongShu] 6b31ca: Oops, current note is temporarily unavailable. error_code 300031")
        self.assertIn("暂时无法查看", msg)

    def test_image_only_note_message(self):
        msg = server.nice_error(
            "ERROR: [XiaoHongShu] 6b31ca7d000000000401bdd8: No video formats found!; please report this issue"
        )
        self.assertIn("没有可下载的图片或视频", msg)

    def test_login_required_message_mentions_app_login(self):
        msg = server.nice_error("ERROR: [XiaoHongShu] Please login to view")
        self.assertIn("设置 → 账号", msg)

    def test_profile_js_carries_initial_state_tokens(self):
        js = server._HOMEPAGE_COLLECT_JS
        self.assertIn("__INITIAL_STATE__", js)
        self.assertIn("xsecToken", js)
        self.assertIn("tokens: tokens", js)


class XhsLoginReuseTests(unittest.TestCase):
    def test_live_cookie_file_is_used_when_debug_browser_online(self):
        opts = {}
        with mock.patch.object(server, "_xhs_cookie_file_from_live_browser", return_value="/tmp/xhs_cookies.txt"):
            ok = server._xhs_use_app_login(opts, NOTE_URL)
        self.assertTrue(ok)
        self.assertEqual(opts.get("cookiefile"), "/tmp/xhs_cookies.txt")

    def test_closed_browser_uses_profile_cookie_db(self):
        with tempfile.TemporaryDirectory() as td:
            profile_dir = Path(td) / "xhs_profile"
            cookie_db = profile_dir / "Default" / "Network" / "Cookies"
            cookie_db.parent.mkdir(parents=True)
            cookie_db.write_bytes(b"SQLite format 3\x00")
            opts = {}
            with mock.patch.object(server, "_xhs_cookie_file_from_live_browser", return_value=""), \
                    mock.patch.object(server, "_read_homepage_debug_port", return_value=0), \
                    mock.patch.object(server, "_homepage_profile_dir", return_value=profile_dir):
                ok = server._xhs_use_app_login(opts, NOTE_URL)
        self.assertTrue(ok)
        self.assertEqual(opts.get("cookiesfrombrowser"), ("edge", str(profile_dir), None, None))

    def test_non_xhs_url_does_not_touch_opts(self):
        opts = {}
        with mock.patch.object(server, "_xhs_cookie_file_from_live_browser") as m:
            self.assertFalse(server._xhs_use_app_login(opts, "https://www.bilibili.com/video/BV1xx411c7mD"))
        m.assert_not_called()
        self.assertEqual(opts, {})

    def test_cookie_priority_user_file_then_browser_then_xhs_login(self):
        with tempfile.TemporaryDirectory() as td:
            uf = Path(td) / "cookies.txt"
            uf.write_text("# Netscape HTTP Cookie File\n", encoding="utf-8")
            with mock.patch.object(server, "get_settings", return_value={"cookies_file": str(uf)}), \
                    mock.patch.object(server, "_xhs_cookie_file_from_live_browser") as m:
                opts = server._apply_ytdlp_cookie_opts({}, NOTE_URL)
            m.assert_not_called()
            self.assertEqual(opts.get("cookiefile"), str(uf))

            with mock.patch.object(server, "get_settings", return_value={"cookies_from_browser": "chrome"}), \
                    mock.patch.object(server, "_xhs_cookie_file_from_live_browser") as m:
                opts = server._apply_ytdlp_cookie_opts({}, NOTE_URL)
            m.assert_not_called()
            self.assertEqual(opts.get("cookiesfrombrowser"), ("chrome", None, None, None))

            with mock.patch.object(server, "get_settings", return_value={}), \
                    mock.patch.object(server, "_xhs_cookie_file_from_live_browser", return_value="/tmp/live.txt"):
                opts = server._apply_ytdlp_cookie_opts({}, NOTE_URL)
            self.assertEqual(opts.get("cookiefile"), "/tmp/live.txt")


class ParseAnyRoutingTests(unittest.TestCase):
    def test_profile_short_link_routes_to_homepage_parser(self):
        fake_res = {"kind": "playlist", "playlist": {"title": "山霞H", "entries": [], "count": 0}}
        with mock.patch.object(homepages, "resolve_short_url", return_value=PROFILE_URL), \
                mock.patch.object(server, "parse_homepage", return_value=fake_res) as m_home, \
                mock.patch.object(server, "parse_ytdlp", side_effect=AssertionError("不应走 yt-dlp")), \
                mock.patch.object(server, "get_download_record", return_value=None):
            res = server.parse_any("https://xhslink.com/o/6Gp4RQQFihv")
        self.assertEqual(res.get("kind"), "playlist")
        self.assertEqual(m_home.call_args[0][0], PROFILE_URL)
        self.assertEqual(m_home.call_args[0][1]["platform"], "xiaohongshu")

    def test_note_short_link_routes_resolved_token_url_to_ytdlp(self):
        captured = {}

        def fake_ytdlp(url, bm=None):
            captured["url"] = url
            return {"kind": "video", "data": {}, "internal_options": {}}

        with mock.patch.object(homepages, "resolve_short_url", return_value=NOTE_URL), \
                mock.patch.object(server, "parse_ytdlp", side_effect=fake_ytdlp), \
                mock.patch.object(server, "finish_media_session", side_effect=lambda r: r):
            res = server.parse_any("https://xhslink.com/o/noteabc")
        self.assertEqual(res.get("kind"), "video")
        self.assertEqual(captured["url"], NOTE_URL)
        self.assertIn("xsec_token=", captured["url"])


if __name__ == "__main__":
    unittest.main()