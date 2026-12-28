# -*- coding: utf-8 -*-
"""主页登录 / 抓取浏览器残留进程清理与调试端口就绪测试。"""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import server


class StaleBrowserCleanupTests(unittest.TestCase):
    def test_no_lockfile_skips_process_scan(self):
        with tempfile.TemporaryDirectory() as td, \
                mock.patch.object(server.subprocess, "run") as run:
            self.assertEqual(server._kill_stale_headless_browsers(Path(td)), 0)
        run.assert_not_called()

    def test_kills_only_headless_pids_using_profile(self):
        with tempfile.TemporaryDirectory() as td:
            profile = Path(td)
            (profile / "lockfile").write_text("", encoding="utf-8")
            cp = mock.Mock(stdout=b"123\r\n456\r\nnot-a-pid\r\n")
            with mock.patch.object(server.subprocess, "run", return_value=cp) as run, \
                    mock.patch.object(server, "_kill_process_tree") as kill, \
                    mock.patch.object(server.time, "sleep"):
                n = server._kill_stale_headless_browsers(profile)
        self.assertEqual(n, 2)
        self.assertEqual([c.args[0] for c in kill.call_args_list], [123, 456])
        cmd = " ".join(run.call_args.args[0])
        self.assertIn("--headless", cmd)
        self.assertIn(str(profile).replace("/", "\\").lower().replace("'", "''"), cmd.lower())

    def test_cleanup_skips_live_login_browser_and_removes_dead_state(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            xhs_profile = root / "xhs"
            dy_profile = root / "dy"
            xhs_profile.mkdir()
            dy_profile.mkdir()
            xhs_state = xhs_profile / "xiaohongshu_debug.json"
            dy_state = dy_profile / "douyin_debug.json"
            xhs_state.write_text("{}", encoding="utf-8")
            dy_state.write_text("{}", encoding="utf-8")

            def fake_profile(platform):
                return xhs_profile if platform == "xiaohongshu" else dy_profile

            with mock.patch.object(server, "_homepage_profile_dir", side_effect=fake_profile), \
                    mock.patch.object(server, "_read_homepage_debug_port", side_effect=lambda p: 9999 if p == "xiaohongshu" else 0), \
                    mock.patch.object(server, "_kill_stale_headless_browsers", return_value=1) as kill:
                n = server.cleanup_stale_homepage_browsers()
        self.assertEqual(n, 1)
        kill.assert_called_once_with(dy_profile)

    def test_open_login_cleans_stale_and_writes_state_only_after_ready(self):
        proc = mock.Mock(pid=4321)
        with tempfile.TemporaryDirectory() as td:
            profile = Path(td) / "xiaohongshu"
            profile.mkdir()
            state_file = Path(td) / "xiaohongshu_debug.json"
            state_file.write_text('{"port": 1}', encoding="utf-8")
            with mock.patch.object(server, "_find_edge_exe", return_value="msedge.exe"), \
                    mock.patch.object(server, "_homepage_profile_dir", return_value=profile), \
                    mock.patch.object(server, "_read_homepage_debug_port", return_value=0), \
                    mock.patch.object(server, "_kill_stale_headless_browsers", return_value=1) as kill, \
                    mock.patch.object(server, "_pick_local_port", return_value=5555), \
                    mock.patch.object(server, "_wait_cdp_endpoint", return_value=True) as wait, \
                    mock.patch.object(server.subprocess, "Popen", return_value=proc) as popen, \
                    mock.patch.object(server, "atomic_write_json") as write:
                res = server.open_homepage_login("xiaohongshu")
        self.assertEqual(res, {"started": True, "platform": "xiaohongshu"})
        kill.assert_called_once_with(profile)
        wait.assert_called_once_with(5555, timeout=8.0)
        popen.assert_called_once()
        write.assert_called_once()
        args = write.call_args.args
        self.assertEqual(args[0], state_file)
        self.assertEqual(args[1]["port"], 5555)
        self.assertEqual(args[1]["pid"], 4321)

    def test_open_login_failure_does_not_claim_success(self):
        proc = mock.Mock(pid=4321)
        with tempfile.TemporaryDirectory() as td:
            profile = Path(td) / "xiaohongshu"
            profile.mkdir()
            with mock.patch.object(server, "_find_edge_exe", return_value="msedge.exe"), \
                    mock.patch.object(server, "_homepage_profile_dir", return_value=profile), \
                    mock.patch.object(server, "_read_homepage_debug_port", return_value=0), \
                    mock.patch.object(server, "_kill_stale_headless_browsers", return_value=0), \
                    mock.patch.object(server, "_pick_local_port", return_value=5555), \
                    mock.patch.object(server, "_wait_cdp_endpoint", return_value=False), \
                    mock.patch.object(server.subprocess, "Popen", return_value=proc), \
                    mock.patch.object(server, "_kill_process_tree") as kill, \
                    mock.patch.object(server, "atomic_write_json") as write:
                with self.assertRaises(server.UserError) as ctx:
                    server.open_homepage_login("xiaohongshu")
        self.assertIn("登录窗口失败", str(ctx.exception))
        kill.assert_called_once_with(4321)
        write.assert_not_called()


if __name__ == "__main__":
    unittest.main()