"""Per-scene Flow video model: key scenes render with Veo 3 Quality, the rest with Omni 1.2 Flash. Covers the rules
(`video_models`), plan validation and DB sync, `vf scene-model`, the Web Studio API fields and the model picker of the
Flow settings popover."""
from __future__ import annotations

import json
import unittest

import vforge.core.database as db
import vforge.studio.server as srv
from vforge.flow import ui as flow_ui
from vforge.flow import video_models as vm
from tests.parity import fixtures as fx
from tests.parity import harness as H

ADMIN = {"id": 1, "role": "admin", "display_name": "Admin"}


def vf(*argv: str) -> tuple:
    code, out = H.run_vf(*argv, "--json")
    return code, H.extract_json(out)


def write_plan(sb, slug: str, mutate=None, durations=None) -> dict:
    fx.make_ref_png(sb.root / "reference" / "demo_ref.png")
    plan = fx.make_plan("reference/demo_ref.png", durations)
    if mutate:
        mutate(plan)
    (sb.projects / slug / "02_plan" / "plan.json").write_text(json.dumps(plan), encoding="utf-8")
    return plan


def scene_rows(pid: int):
    conn = db.get_db()
    try:
        return [dict(r) for r in conn.execute("SELECT * FROM scenes WHERE project_id = ? ORDER BY scene_order", (pid,)).fetchall()]
    finally:
        conn.close()


class RuleTests(unittest.TestCase):
    def test_resolution_order(self) -> None:
        self.assertEqual("omni-flash", vm.resolve({}))
        self.assertEqual("omni-flash", vm.resolve({"video_model": "auto", "key_scene": 0}))
        self.assertEqual("veo3-quality", vm.resolve({"key_scene": 1}))
        self.assertEqual("veo3-quality", vm.resolve({"video_model": "veo3-quality"}))
        self.assertEqual("omni-flash", vm.resolve({"video_model": "omni-flash", "key_scene": 1}))  # an explicit choice wins
        self.assertEqual("omni-flash", vm.resolve({"video_model": "nonsense"}))  # unknown never silently becomes premium

    def test_validity_and_catalog(self) -> None:
        self.assertTrue(all(vm.is_valid(v) for v in ("", None, "auto", "AUTO", "omni-flash", "veo3-quality")))
        self.assertFalse(vm.is_valid("veo2"))
        self.assertEqual(["auto", "omni-flash", "veo3-quality"], [m["key"] for m in vm.catalog()])

    def test_groups_put_the_cheap_model_first_and_keep_scene_order(self) -> None:
        scenes = [{"scene_order": i, "key_scene": 1 if i in (1, 4) else 0} for i in range(1, 7)]
        groups = vm.group_scenes(scenes)
        self.assertEqual(["omni-flash", "veo3-quality"], [k for k, _ in groups])
        self.assertEqual([2, 3, 5, 6], [s["scene_order"] for s in groups[0][1]])
        self.assertEqual([1, 4], [s["scene_order"] for s in groups[1][1]])

    def test_budget_is_a_quarter_of_the_video_and_at_least_two(self) -> None:
        self.assertEqual([2, 2, 3, 4, 8], [vm.premium_budget(n) for n in (3, 8, 9, 15, 30)])

    def test_model_option_text_matching(self) -> None:
        self.assertTrue(vm.text_matches("veo3-quality", "Veo 3.1 - Quality"))
        self.assertTrue(vm.text_matches("veo3-quality", "quality · VEO 3"))
        self.assertFalse(vm.text_matches("veo3-quality", "Veo 3.1 - Fast"))
        self.assertTrue(vm.text_matches("omni-flash", "Omni 1.2 Flash"))
        self.assertFalse(vm.text_matches("omni-flash", "Veo 3.1 - Quality"))

    def test_plan_checks(self) -> None:
        plain = [{"scene_order": i} for i in range(1, 9)]
        errors, warnings = vm.check_plan_scenes(plain)
        self.assertEqual([], errors)
        self.assertTrue(any("Chưa có cảnh quan trọng" in w for w in warnings))
        bad = [dict(s) for s in plain]
        bad[2]["video_model"] = "veo9"
        self.assertTrue(any("không hợp lệ" in e for e in vm.check_plan_scenes(bad)[0]))
        good = [dict(s) for s in plain]
        good[0].update(key_scene=True, key_reason="hook")
        good[5].update(key_scene=True, key_reason="bằng chứng")
        errors, warnings = vm.check_plan_scenes(good)
        self.assertEqual(([], []), (errors, warnings))
        no_reason = [dict(s) for s in plain]
        no_reason[0]["key_scene"] = True
        self.assertTrue(any("key_reason" in w for w in vm.check_plan_scenes(no_reason)[1]))
        too_many = [dict(s, key_scene=True, key_reason="x") for s in plain[:5]] + plain[5:]
        self.assertTrue(any("vượt mức khuyến nghị" in w for w in vm.check_plan_scenes(too_many)[1]))
        hook_missing = [dict(s) for s in plain]
        hook_missing[3].update(key_scene=True, key_reason="x")
        self.assertTrue(any("Cảnh #01" in w for w in vm.check_plan_scenes(hook_missing)[1]))


class PlanAndCliTests(unittest.TestCase):
    def test_plan_validate_rejects_a_bad_model_and_syncs_good_fields(self) -> None:
        with H.sandbox() as sb:
            vf("new", "v1")
            write_plan(sb, "v1", lambda p: p["scenes"][1].update(video_model="veo9"))
            code, res = vf("plan-validate", "v1")
            self.assertEqual(1, code)
            self.assertTrue(any("video_model" in e for e in res["errors"]))

            def good(p):
                p["scenes"][0].update(key_scene=True, key_reason="Hook 3 giây đầu")
                p["scenes"][2].update(video_model="veo3-quality")

            write_plan(sb, "v1", good)
            code, res = vf("plan-validate", "v1")
            self.assertEqual(0, code, res)
            pid = int(json.loads((sb.projects / "v1" / "project.json").read_text(encoding="utf-8"))["db_project_id"])
            rows = scene_rows(pid)
            self.assertEqual((1, "Hook 3 giây đầu", ""), (rows[0]["key_scene"], rows[0]["key_reason"], rows[0]["video_model"]))
            self.assertEqual("veo3-quality", rows[2]["video_model"])
            self.assertEqual(0, rows[1]["key_scene"])

            # a plan that never mentions the fields must not wipe a choice made later in the Web Studio
            plan = json.loads((sb.projects / "v1" / "02_plan" / "plan.json").read_text(encoding="utf-8"))
            for sc in plan["scenes"]:
                for k in ("key_scene", "key_reason", "video_model"):
                    sc.pop(k, None)
            (sb.projects / "v1" / "02_plan" / "plan.json").write_text(json.dumps(plan), encoding="utf-8")
            self.assertEqual(0, vf("plan-validate", "v1")[0])
            self.assertEqual(1, scene_rows(pid)[0]["key_scene"])

    def test_scene_model_command_updates_plan_and_db(self) -> None:
        with H.sandbox() as sb:
            vf("new", "v1")
            write_plan(sb, "v1")
            self.assertEqual(0, vf("plan-validate", "v1")[0])
            pid = int(json.loads((sb.projects / "v1" / "project.json").read_text(encoding="utf-8"))["db_project_id"])
            code, res = vf("scene-model", "v1")  # no flags: just show
            self.assertEqual(0, code)
            self.assertEqual(["omni-flash"] * 3, [r["model"] for r in res["scenes"]])
            code, res = vf("scene-model", "v1", "--scenes", "1,3", "--key", "--reason", "Hook và cảnh chứng minh")
            self.assertEqual(0, code, res)
            self.assertEqual(["veo3-quality", "omni-flash", "veo3-quality"], [r["model"] for r in res["scenes"]])
            self.assertEqual([1, 0, 1], [r["key_scene"] for r in scene_rows(pid)])
            plan = json.loads((sb.projects / "v1" / "02_plan" / "plan.json").read_text(encoding="utf-8"))
            self.assertEqual(("Hook và cảnh chứng minh", True), (plan["scenes"][0]["key_reason"], plan["scenes"][0]["key_scene"]))
            code, res = vf("scene-model", "v1", "--scenes", "3", "--model", "omni-flash")
            self.assertEqual("omni-flash", res["scenes"][2]["model"])  # forced back to the default
            self.assertEqual("omni-flash", scene_rows(pid)[2]["video_model"])
            code, res = vf("scene-model", "v1", "--scenes", "1", "--no-key")
            self.assertEqual("omni-flash", res["scenes"][0]["model"])
            self.assertEqual(1, vf("scene-model", "v1", "--scenes", "9", "--key")[0])  # scene out of range
            self.assertEqual(1, vf("scene-model", "v1", "--scenes", "1", "--model", "veo2")[0])
            self.assertEqual(1, vf("scene-model", "v1", "--scenes", "1", "--key", "--no-key")[0])
            self.assertEqual(1, vf("scene-model", "v1", "--key")[0])  # a change needs --scenes


class StudioApiTests(unittest.TestCase):
    def test_detail_exposes_models_and_update_saves_them(self) -> None:
        with H.sandbox() as sb:
            vf("new", "v1")
            write_plan(sb, "v1")
            self.assertEqual(0, vf("plan-validate", "v1")[0])
            pid = int(json.loads((sb.projects / "v1" / "project.json").read_text(encoding="utf-8"))["db_project_id"])
            detail = srv.api_get_project_detail(pid, user=ADMIN)["project"]
            self.assertEqual(["auto", "omni-flash", "veo3-quality"], [m["key"] for m in detail["video_models"]])
            self.assertEqual(2, detail["premium_budget"])
            first = detail["scenes"][0]
            self.assertEqual(("auto", False, "omni-flash"), (first["video_model"], first["key_scene"], first["video_model_effective"]))

            sid = first["id"]
            srv.api_update_scene(sid, srv.UpdateSceneReq(key_scene=True, key_reason="Hook"), user=ADMIN)
            detail = srv.api_get_project_detail(pid, user=ADMIN)["project"]
            self.assertEqual(("veo3-quality", "Veo 3 Quality", True), (detail["scenes"][0]["video_model_effective"], detail["scenes"][0]["video_model_effective_label"], detail["scenes"][0]["key_scene"]))

            srv.api_update_scene(sid, srv.UpdateSceneReq(video_model="omni-flash"), user=ADMIN)  # combobox forces the default
            self.assertEqual("omni-flash", srv.api_get_project_detail(pid, user=ADMIN)["project"]["scenes"][0]["video_model_effective"])
            srv.api_update_scene(sid, srv.UpdateSceneReq(video_model="auto"), user=ADMIN)
            self.assertEqual("veo3-quality", srv.api_get_project_detail(pid, user=ADMIN)["project"]["scenes"][0]["video_model_effective"])
            with self.assertRaises(Exception) as ctx:
                srv.api_update_scene(sid, srv.UpdateSceneReq(video_model="veo2"), user=ADMIN)
            self.assertEqual(400, getattr(ctx.exception, "status_code", None))
            # an update that does not mention the model fields keeps them
            srv.api_update_scene(sid, srv.UpdateSceneReq(phase_label="HOOK"), user=ADMIN)
            self.assertEqual(1, scene_rows(pid)[0]["key_scene"])

            srv.api_duplicate_scene(sid, user=ADMIN)  # the copy keeps the choice
            copy = srv.api_get_project_detail(pid, user=ADMIN)["project"]["scenes"][1]
            self.assertTrue(copy["key_scene"])


class Clickable:
    """A locator that matches nothing / one thing; `on_click` runs when the match is clicked."""

    def __init__(self, count=0, text="", on_click=None, children=None):
        self._count, self.text, self.on_click, self.children = count, text, on_click, children or {}

    @property
    def first(self):
        return self

    def count(self):
        return self._count

    def click(self, **_kw):
        if self.on_click:
            self.on_click()

    def inner_text(self):
        return self.text

    def locator(self, selector):
        return self.children.get(selector, Clickable())

    def filter(self, **_kw):
        return self


class FakeKeyboard:
    def press(self, _k):
        pass


def _matches(has_text, text):
    return bool(has_text.search(text)) if hasattr(has_text, "search") else has_text.lower() in text.lower()


class FakeSettingsPage:
    """Enough of a Playwright page for `_configure_flow_settings_dynamic`.

    mode `menu`  = current Flow: menu button `aria-label="Chọn nhóm mô hình"` + `flow-menu-item`s.
    mode `legacy` = older Flow: `mat-select` + `mat-option`s."""

    def __init__(self, current, options, mode="menu", has_control=True):
        self.current, self.options, self.mode, self.has_control = current, options, mode, has_control
        self.keyboard = FakeKeyboard()
        self.menu_open = False

    def wait_for_timeout(self, _ms):
        pass

    def _set(self, text):
        self.current = text

    def _open(self):
        self.menu_open = True

    def locator(self, selector):
        if selector == "button.settings-trigger-button":
            return Clickable(1)
        if selector == ".cdk-overlay-container":
            return self._overlay()
        if selector == flow_ui.MODEL_MENU_ITEM:
            return self._items(menu=True)
        if selector == "mat-option, [role='option']":
            return self._items(menu=False)
        return Clickable()

    def _items(self, menu):
        page = self

        class Items:
            def filter(self, has_text):
                found = [o for o in page.options if _matches(has_text, o)]
                if not found:
                    return Clickable()
                return Clickable(1, found[0], on_click=lambda: page._set(found[0]), children={"button[role='menuitem']": Clickable(1, found[0], on_click=lambda: page._set(found[0]))})

        return Items()

    def _overlay(self):
        page = self

        class Overlay:
            def locator(self, selector):
                if selector == flow_ui.MODEL_MENU_TRIGGER:
                    if page.mode == "menu" and page.has_control:
                        return _Live(page, "keyboard_arrow")
                    return Clickable()
                if "mat-select" in selector and page.mode == "legacy" and page.has_control:
                    return _Live(page, "")
                return Clickable()

        return Overlay()


class _Live(Clickable):
    def __init__(self, page, suffix):
        super().__init__(1)
        self.page, self.suffix = page, suffix

    def inner_text(self):
        return f"{self.page.current}\narrow_drop_down" if self.suffix else self.page.current

    def click(self, **_kw):
        self.page._open()


class ModelPickerTests(unittest.TestCase):
    OPTIONS = ["Omni 1.2 Flash", "Omni 1.1 Flash", "Veo 3.1 - Lite", "Veo 3.1 - Fast", "Veo 3.1 - Quality"]

    def run_cfg(self, mode, current, options, key):
        page = FakeSettingsPage(current, options, mode=mode)
        return flow_ui._configure_flow_settings_dynamic(page, media_type="video", fixed_model_name=vm.label(key), model_pattern=vm.option_pattern(key))

    def test_current_flow_menu_selects_veo_quality_not_the_cheaper_veo_options(self) -> None:
        self.assertEqual("Veo 3.1 - Quality", self.run_cfg("menu", "Omni 1.2 Flash", self.OPTIONS, "veo3-quality"))

    def test_omni_flash_is_not_confused_with_omni_1_1_flash(self) -> None:
        self.assertEqual("Omni 1.2 Flash", self.run_cfg("menu", "Veo 3.1 - Quality", ["Omni 1.1 Flash", "Omni 1.2 Flash"], "omni-flash"))
        self.assertFalse(vm.text_matches("omni-flash", "Omni 1.1 Flash"))

    def test_already_selected_model_is_left_alone(self) -> None:
        page = FakeSettingsPage("Omni 1.2 Flash", self.OPTIONS)
        shown = flow_ui._configure_flow_settings_dynamic(page, media_type="video", fixed_model_name="Omni 1.2 Flash", model_pattern=vm.option_pattern("omni-flash"))
        self.assertEqual(("Omni 1.2 Flash", False), (shown, page.menu_open))  # the menu was never opened

    def test_missing_model_option_keeps_the_current_model_and_the_caller_can_tell(self) -> None:
        shown = self.run_cfg("menu", "Omni 1.2 Flash", ["Omni 1.2 Flash"], "veo3-quality")
        self.assertEqual("Omni 1.2 Flash", shown)
        self.assertFalse(vm.text_matches("veo3-quality", shown))

    def test_older_flow_with_a_select_still_works(self) -> None:
        self.assertEqual("Veo 3.1 - Quality", self.run_cfg("legacy", "Omni 1.2 Flash", self.OPTIONS, "veo3-quality"))

    def test_no_model_control_at_all_returns_the_requested_name_unchanged(self) -> None:
        page = FakeSettingsPage("x", self.OPTIONS, has_control=False)
        shown = flow_ui._configure_flow_settings_dynamic(page, media_type="video", fixed_model_name="Veo 3 Quality", model_pattern=vm.option_pattern("veo3-quality"))
        self.assertEqual("Veo 3 Quality", shown)

    def test_old_call_style_with_only_a_name_still_works(self) -> None:
        page = FakeSettingsPage("Veo 3.1 - Quality", self.OPTIONS)
        self.assertEqual("Omni 1.2 Flash", flow_ui._configure_flow_settings_dynamic(page, media_type="video", fixed_model_name="Omni 1.2 Flash"))


if __name__ == "__main__":
    unittest.main()
