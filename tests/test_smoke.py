"""Integration smoke tests for AstrBot 4.30.x; see README test setup."""
import asyncio
import importlib.util
import os
import pathlib
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
if home := os.environ.get("ASTRBOT_PORTABLE"):
    sys.path.insert(0, str(pathlib.Path(home) / "backend" / "app"))

from astrbot.core.star.star_tools import StarTools  # noqa: E402

_temp = tempfile.TemporaryDirectory(prefix="bazi-plugin-test-")
unittest.addModuleCleanup(_temp.cleanup)
TEMP_DATA = pathlib.Path(_temp.name)

_spec = importlib.util.spec_from_file_location("bazi_smoke_plugin", ROOT / "main.py")
plugin_module = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = plugin_module
_spec.loader.exec_module(plugin_module)


class Event:
    def __init__(self, group="group-a", sender="user-1"):
        self.group = group
        self.sender = sender

    def get_platform_id(self):
        return "qq"

    def get_group_id(self):
        return self.group

    def get_sender_id(self):
        return self.sender

    def get_sender_name(self):
        return "测试用户"


class BaziPluginSmokeTests(unittest.TestCase):
    def setUp(self):
        from unittest.mock import patch
        with patch.object(StarTools, "get_data_dir", return_value=TEMP_DATA):
            self.plugin = plugin_module.BaziPaipanPlugin(
                None, {"enable_archive": True, "solar_mode": "真太阳时", "sect_mode": 1})
        self.plugin.db_path = TEMP_DATA / f"new-{self._testMethodName}.json"
        self.event = Event(group=f"group-{self._testMethodName}")
        self.plugin._legacy_archive_path = TEMP_DATA / f"legacy-{self._testMethodName}.json"

    def run_async(self, awaitable):
        return asyncio.run(awaitable)

    def test_kangxi_verified_and_unknown(self):
        self.assertEqual(plugin_module.to_traditional("张泽涵"), "張澤涵")
        self.assertEqual(plugin_module.get_kangxi_strokes("張"), (11, True))
        self.assertIn("未核定", plugin_module.calc_wuge_sancai("𰻞明"))
        self.assertIn("不计算五格数理", plugin_module.calc_wuge_sancai("𰻞明"))

    def test_solar_correction_rolls_date(self):
        raw = plugin_module.Solar.fromYmdHms(2024, 1, 1, 0, 1, 0)
        corrected, note = plugin_module.apply_true_solar(raw, "乌鲁木齐", mode="平太阳时")
        self.assertEqual((corrected.getYear(), corrected.getMonth(), corrected.getDay()), (2023, 12, 31))
        self.assertIn("经度修正", note)
        self.assertIn("按北京时间", plugin_module.apply_true_solar(raw, "", mode="北京时间")[1])

    def test_archive_legacy_fallback_and_isolation(self):
        legacy = {"user-1": {"chart": "legacy chart", "updated_at": "2025-01-01"}}
        self.plugin._legacy_archive_path.write_text(__import__("json").dumps(legacy), encoding="utf-8")
        record = self.plugin._record_for(self.event)
        self.assertEqual(record["chart"], "legacy chart")
        self.assertTrue(record["legacy_scope_unknown"])
        self.assertTrue(self.plugin._record_for(Event(group="different"))["legacy_scope_unknown"])
        self.plugin._save_archive(self.event, "user-1", "测试用户", "測試用戶", "男",
                                  "1990-05-17", "14:30", "上海", "庚午 辛巳 甲子 辛未",
                                  "甲", "午", "子", {}, "scoped chart")
        self.assertEqual(self.plugin._record_for(self.event)["chart"], "scoped chart")
        self.assertEqual(self.plugin._record_for(Event(group="different"))["chart"], "legacy chart")

    def test_all_llm_tools_smoke(self):
        async def run_tools():
            p, e = self.plugin, self.event
            p._legacy_archive_path.write_text(
                __import__("json").dumps({e.get_sender_id(): {"chart": "old chart", "updated_at": "2025-01-01"}}),
                encoding="utf-8")
            results = [
                await p.calculate_bazi_chart(e, 1990, 5, 17, 14, 30, True, True, "上海", 0, "张泽涵"),
                await p.analyze_name_bazi(e, "张泽涵, 李娜"),
                await p.select_auspicious_days(e, "搬家入宅", 2027, 3, "木火"),
                await p.calibrate_birth_hour(e, 1990, 5, 17, 23, True, True, "上海", 0),
                await p.get_saved_bazi(e),
                await p.calculate_hepan(e, 1990, 5, 17, 14, True, True,
                                        1992, 8, 20, 9, True, False, "张泽涵", "李娜", "上海", "北京"),
                await p.calculate_family_pan(e, "1990-5-17-14-1-张三", "1992-8-20-9-1-李四",
                                             "2018-10-5-16-1-1-张五", "", "上海"),
                await p.cast_meihua_gua(e, "工作面试", 3, 8),
            ]
            for result in results:
                self.assertTrue(result)
                self.assertNotIn("异常：", result)
                self.assertNotIn("Traceback", result)
            self.assertIn("均时差", results[0])
            self.assertNotIn("异常：", results[4])
            legacy_event = Event(group="legacy-check", sender="legacy-user")
            p._legacy_archive_path.write_text(
                __import__("json").dumps({"legacy-user": {"chart": "old chart", "updated_at": "2025-01-01"}}),
                encoding="utf-8")
            self.assertIn("来源平台/群聊范围无法确认", await p.get_saved_bazi(legacy_event))
            self.assertIn("不能据脸型", results[3])
        self.run_async(run_tools())

    def test_midnight_and_lunar_date(self):
        p = self.plugin
        p.config["solar_mode"] = "北京时间"
        for hour, date in [(0, "2023-12-31 22:30"), (23, "2024-01-02 01:30")]:
            self.assertIn(date, self.run_async(p.calibrate_birth_hour(self.event, 2024, 1, 1, hour)))
        self.assertIn("2024-02-10", self.run_async(p.calculate_bazi_chart(self.event, 2024, 1, 1, 12, is_solar=False)))
        self.assertIn("异常", self.run_async(p.calculate_bazi_chart(self.event, 2023, 2, 29, 12)))

    def test_archive_delete_and_disabled(self):
        p, e = self.plugin, self.event
        other = Event(group=e.group)
        other.get_platform_id = lambda: "other"
        for who in (e, other):
            self.run_async(p.calculate_bazi_chart(who, 1991, 3, 2, 12))
        self.assertFalse(p._record_for(Event(group="")))
        self.assertFalse(p._record_for(Event(e.group, "other-user")))
        p._legacy_archive_path.write_text('{"user-1":{"chart":"legacy"}}', encoding="utf-8-sig")
        p._delete_archive(e)
        self.assertFalse(p._record_for(e))
        self.assertIn("chart", p._record_for(other))
        p.config["enable_archive"] = False
        self.assertFalse(p._record_for(other))
        self.run_async(p.calculate_bazi_chart(e, 1991, 3, 2, 12))
        p.config["enable_archive"] = True
        self.assertFalse(p._record_for(e))

    def test_bad_archive_preserved(self):
        p = self.plugin
        p.db_path.write_text("corrupt", encoding="utf8")
        with unittest.mock.patch.object(plugin_module.logger, "warning") as warning:
            self.assertIn("无法安全保存", self.run_async(p.calculate_bazi_chart(self.event, 1991, 3, 2, 12)))
            warning.assert_called_once()
        self.assertEqual(p.db_path.read_text(encoding="utf8"), "corrupt")

    def test_name_and_calendar_limits(self):
        self.assertEqual(plugin_module.to_traditional("沈明"), "沈明")
        self.assertIn("未核定", plugin_module.calc_wuge_sancai("李发"))
        self.assertIn("不计算五格", plugin_module.calc_wuge_sancai("张三李四"))
        self.assertIn("核对", self.run_async(self.plugin.select_auspicious_days(self.event, "搬家", 2027, 13)))
        self.assertIn("未筛出", self.run_async(self.plugin.select_auspicious_days(self.event, "无法识别事项", 2027, 3, "金木水火土")))

    def test_tool_guidance(self):
        from types import SimpleNamespace as NS
        result = NS(content=[NS(type="text", text="tool data")])
        for name in ["other_tool", "get_saved_bazi"]:
            self.run_async(self.plugin.guide_tool_result(self.event, NS(name=name), {}, result))
            self.assertEqual("玄枢" in result.content[0].text, name == "get_saved_bazi")

    def test_direct_command(self):
        async def invoke(message):
            self.event.message_str = message
            self.event.plain_result = str
            return await anext(self.plugin.direct_chart(self.event))
        self.assertIn("格式", self.run_async(invoke("/四柱")))
        report = self.run_async(invoke("/四柱 公历 1988-06-15 10:30 男 上海"))
        for expected in ("10:35:46", "戊辰", "戊午", "辛丑", "癸巳"):
            self.assertIn(expected, report)

    def test_persona_hook_is_scoped(self):
        class Request:
            prompt = "你好吗"
            system_prompt = "existing persona"
            tool_calls_result = None
        async def run():
            req = Request()
            await self.plugin.inject_xuanshu_guidance(self.event, req)
            self.assertEqual(req.system_prompt, "existing persona")
            req.prompt = "请看一下我的八字"
            await self.plugin.inject_xuanshu_guidance(self.event, req)
            self.assertIn("玄枢", req.system_prompt)
            self.assertIn("existing persona", req.system_prompt)
        self.run_async(run())


if __name__ == "__main__":
    unittest.main(verbosity=2)
