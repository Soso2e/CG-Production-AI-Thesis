# -*- coding: utf-8 -*-
"""Maya UI for semantic intent mapping and hybrid LOD generation."""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from . import candidate_generator, report, scene_analyzer
from .ai.lm_studio_client import LMStudioClient, choose_models
from .semantic import presets as semantic_presets
from .semantic import workflow as semantic_workflow

WINDOW_NAME = "aiLodGeneratorWindow"
TOOL_VERSION = "0.4.0"


def _cmds():
    try:
        import maya.cmds as cmds
    except ImportError as exc:
        raise RuntimeError("AI LOD Generator UI must run inside Maya.") from exc
    return cmds


class LODGeneratorWindow(object):
    def __init__(self):
        self.cmds = _cmds()
        self.window: Optional[str] = None
        self.mesh_list: Optional[str] = None
        self.lod_fields: Dict[int, str] = {}
        self.preserve_fields: Dict[str, str] = {}
        self.spread_field: Optional[str] = None
        self.mode_field: Optional[str] = None
        self.endpoint_field: Optional[str] = None
        self.llm_field: Optional[str] = None
        self.vlm_field: Optional[str] = None
        self.use_vlm_field: Optional[str] = None
        self.retry_field: Optional[str] = None
        self.remote_field: Optional[str] = None
        self.semantic_preset_field: Optional[str] = None
        self.semantic_prompt_field: Optional[str] = None
        self.semantic_channel_field: Optional[str] = None
        self.semantic_value_field: Optional[str] = None
        self.log_field: Optional[str] = None
        self.last_report: Optional[Dict[str, Any]] = None
        self.semantic_reports: Dict[str, Dict[str, Any]] = {}
        self.semantic_overlays: Dict[str, str] = {}
        self._progress_open = False
        self._preset_labels = {label: key for key, label in semantic_presets.preset_items()}

    def build(self):
        c = self.cmds
        if c.window(WINDOW_NAME, exists=True):
            c.deleteUI(WINDOW_NAME, window=True)
        self.window = c.window(
            WINDOW_NAME,
            title="AI LOD Generator v{0}".format(TOOL_VERSION),
            sizeable=True,
            widthHeight=(650, 980),
        )
        c.scrollLayout(childResizable=True)
        c.columnLayout(adjustableColumn=True, rowSpacing=8)
        c.text(
            label="制作意図からSemantic Importance Mapを生成し、既存のpolyReduce候補評価と併用します。",
            align="left",
            wordWrap=True,
            height=38,
        )

        c.frameLayout(label="Target Meshes", marginWidth=8, marginHeight=8)
        c.columnLayout(adjustableColumn=True, rowSpacing=4)
        self.mesh_list = c.textScrollList(height=80)
        c.rowLayout(numberOfColumns=2, adjustableColumn=1, columnWidth2=(470, 150))
        c.button(label="選択を更新", command=self._refresh_selection)
        c.button(label="解析", command=self._analyze)
        c.setParent(".."); c.setParent(".."); c.setParent("..")

        c.frameLayout(label="Semantic LOD Phase 1 — Production Intent", marginWidth=8, marginHeight=8)
        c.columnLayout(adjustableColumn=True, rowSpacing=5)
        self.semantic_preset_field = c.optionMenuGrp(label="Use Case", changeCommand=self._on_preset_changed)
        for _key, label in semantic_presets.preset_items():
            c.menuItem(label=label)
        self.semantic_prompt_field = c.scrollField(
            editable=True,
            wordWrap=True,
            height=78,
            text=semantic_presets.get_preset("third_person_character")["prompt"],
        )
        c.text(
            label="AIは選択セット・マテリアル・ジョイント名など、Maya側で検出した候補IDだけを使用します。未特定部位は推測せず記録します。",
            align="left",
            wordWrap=True,
        )
        c.rowLayout(numberOfColumns=2, adjustableColumn=1, columnWidth2=(470, 150))
        c.button(label="重要度マップを生成", height=34, command=self._generate_semantic_map, backgroundColor=(0.36, 0.43, 0.64))
        c.button(label="マップを表示", height=34, command=self._visualize_semantic_map)
        c.setParent("..")
        self.semantic_channel_field = c.optionMenuGrp(label="Display Channel")
        for channel in semantic_presets.CHANNELS:
            c.menuItem(label=channel)
        self.semantic_value_field = c.floatSliderGrp(label="Manual Value", field=True, minValue=0.0, maxValue=1.0, value=1.0)
        c.button(label="選択Faceへ手動値を適用", command=self._apply_semantic_override)
        c.setParent(".."); c.setParent("..")

        c.frameLayout(label="LOD Targets / Preserve", marginWidth=8, marginHeight=8)
        c.columnLayout(adjustableColumn=True, rowSpacing=4)
        for level, default in ((1, 50.0), (2, 25.0), (3, 10.0)):
            self.lod_fields[level] = c.floatSliderGrp(label="LOD{0}".format(level), field=True, minValue=1, maxValue=99, value=default)
        self.spread_field = c.floatSliderGrp(label="候補幅", field=True, minValue=0, maxValue=20, value=8)
        for key, label in (
            ("border", "外周境界"), ("uv_border", "UV境界"), ("hard_edge", "ハードエッジ"),
            ("material_border", "マテリアル境界"), ("crease_edge", "クリース"), ("topology", "トポロジー維持"),
        ):
            self.preserve_fields[key] = c.checkBox(label=label, value=True)
        c.setParent(".."); c.setParent("..")

        c.frameLayout(label="AI / Evaluation", marginWidth=8, marginHeight=8)
        c.columnLayout(adjustableColumn=True, rowSpacing=5)
        self.mode_field = c.optionMenuGrp(label="Mode", changeCommand=self._toggle_ai)
        c.menuItem(label="Rule-based"); c.menuItem(label="AI-assisted")
        self.endpoint_field = c.textFieldGrp(label="OpenAI互換URL", text="http://127.0.0.1:1234/v1")
        self.llm_field = c.textFieldGrp(label="Planner Model", text="", annotation="例: qwen3-8b / deepseek-chat。空欄なら /v1/models から自動選択")
        self.vlm_field = c.textFieldGrp(label="Vision Model", text="", annotation="空欄ならVL/visionモデルを自動選択")
        self.use_vlm_field = c.checkBox(label="Viewport画像をVLMで比較", value=True)
        self.retry_field = c.intSliderGrp(label="AI再試行", field=True, minValue=0, maxValue=2, value=1)
        self.remote_field = c.checkBox(label="localhost以外への送信を許可", value=False)
        c.button(label="接続・モデル確認", command=self._test_connection)
        c.text(
            label="クラウドDeepSeek使用時はURL・Modelを指定し、DEEPSEEK_API_KEYまたはAI_LOD_API_TOKENをMaya起動前に設定します。生ジオメトリは送信しません。",
            align="left",
            wordWrap=True,
        )
        c.setParent(".."); c.setParent("..")

        c.rowLayout(numberOfColumns=2, adjustableColumn=1, columnWidth2=(470, 150))
        c.button(label="LOD1〜LOD3を生成", height=42, command=self._generate, backgroundColor=(0.32, 0.50, 0.34))
        c.button(label="JSONを書き出す", height=42, command=self._export)
        c.setParent("..")
        c.frameLayout(label="Log", collapsable=True, marginWidth=8, marginHeight=8)
        self.log_field = c.scrollField(editable=False, wordWrap=False, height=220, text="")
        c.setParent("..")
        self._refresh_selection(); self._toggle_ai()
        return self.window

    def show(self):
        self.cmds.showWindow(self.window)
        return self.window

    def _log(self, message: str) -> None:
        current = self.cmds.scrollField(self.log_field, query=True, text=True) or ""
        self.cmds.scrollField(self.log_field, edit=True, text=current + message.rstrip() + "\n")

    def _selected_meshes(self) -> List[str]:
        return scene_analyzer.resolve_mesh_transforms()

    def _refresh_selection(self, *_args):
        meshes = self._selected_meshes()
        self.cmds.textScrollList(self.mesh_list, edit=True, removeAll=True)
        for mesh in meshes:
            self.cmds.textScrollList(self.mesh_list, edit=True, append=mesh)
        self._log("選択: {0} mesh(es)".format(len(meshes)))

    def _analyze(self, *_args):
        try:
            for data in scene_analyzer.analyze_selection():
                self._log("{0}: V={1} F={2} Tri={3} UV={4} NM={5}".format(
                    data["short_name"], data["vertices"], data["faces"], data["triangles"],
                    data["uv_coordinates"], data["non_manifold_vertices"] + data["non_manifold_edges"],
                ))
        except Exception as exc:
            self.cmds.warning(str(exc)); self._log("ERROR: {0}".format(exc))

    def _mode(self) -> str:
        label = self.cmds.optionMenuGrp(self.mode_field, query=True, value=True)
        return "ai_assisted" if label == "AI-assisted" else "rule_based"

    def _toggle_ai(self, *_args):
        enabled = self._mode() == "ai_assisted"
        for control in (self.endpoint_field, self.llm_field, self.vlm_field, self.retry_field):
            self.cmds.control(control, edit=True, enable=enabled)
        self.cmds.checkBox(self.use_vlm_field, edit=True, enable=enabled)
        self.cmds.checkBox(self.remote_field, edit=True, enable=enabled)

    def _ai_settings(self) -> Dict[str, Any]:
        c = self.cmds
        return {
            "evaluation_mode": self._mode(),
            "base_url": c.textFieldGrp(self.endpoint_field, query=True, text=True),
            "planner_model": c.textFieldGrp(self.llm_field, query=True, text=True),
            "vision_model": c.textFieldGrp(self.vlm_field, query=True, text=True),
            "use_vlm": c.checkBox(self.use_vlm_field, query=True, value=True),
            "max_retry_rounds": c.intSliderGrp(self.retry_field, query=True, value=True),
            "allow_remote_endpoint": c.checkBox(self.remote_field, query=True, value=True),
            "timeout_seconds": 90.0,
            "temperature": 0.1,
        }

    def _settings(self) -> Dict[str, Any]:
        c = self.cmds
        return {
            "remaining_ratios": {level: c.floatSliderGrp(field, query=True, value=True) / 100.0 for level, field in self.lod_fields.items()},
            "candidate_spread": c.floatSliderGrp(self.spread_field, query=True, value=True) / 100.0,
            "preserve": {key: c.checkBox(field, query=True, value=True) for key, field in self.preserve_fields.items()},
            "ai": self._ai_settings(),
        }

    def _preset_key(self) -> str:
        label = self.cmds.optionMenuGrp(self.semantic_preset_field, query=True, value=True)
        return self._preset_labels.get(label, "custom")

    def _semantic_channel(self) -> str:
        return self.cmds.optionMenuGrp(self.semantic_channel_field, query=True, value=True)

    def _on_preset_changed(self, *_args):
        preset = semantic_presets.get_preset(self._preset_key())
        self.cmds.scrollField(self.semantic_prompt_field, edit=True, text=preset["prompt"])

    def _current_semantic_report(self) -> Optional[Dict[str, Any]]:
        meshes = self._selected_meshes()
        for mesh in meshes:
            if mesh in self.semantic_reports:
                return self.semantic_reports[mesh]
        return next(iter(self.semantic_reports.values()), None)

    def _generate_semantic_map(self, *_args):
        meshes = self._selected_meshes()
        if not meshes:
            self.cmds.warning("ポリゴンメッシュを1つ以上選択してください。")
            return
        prompt = self.cmds.scrollField(self.semantic_prompt_field, query=True, text=True) or ""
        preset_name = self._preset_key()
        try:
            for mesh in meshes:
                semantic = semantic_workflow.generate_semantic_map(
                    transform=mesh,
                    user_prompt=prompt,
                    preset_name=preset_name,
                    ai_settings=self._ai_settings(),
                    tool_version=TOOL_VERSION,
                )
                self.semantic_reports[mesh] = semantic
                planning = semantic["planning"]
                semantic_map = semantic["semantic_map"]
                self._log("Semantic Map: {0} / Mode={1} / Regions={2} / Unresolved={3}".format(
                    semantic["source_stats"]["short_name"],
                    planning["mode"],
                    len(semantic["regions"]),
                    len(semantic_map["unresolved_region_ids"]),
                ))
                if planning.get("fallback_used"):
                    self._log("  fallback: {0}".format(planning.get("fallback_reason")))
            self.cmds.confirmDialog(title="Semantic LOD Phase 1", message="重要度マップを生成しました。", button=["OK"])
        except Exception as exc:
            self.cmds.warning(str(exc)); self._log("Semantic ERROR: {0}".format(exc))

    def _visualize_semantic_map(self, *_args):
        semantic = self._current_semantic_report()
        if not semantic:
            self.cmds.warning("先に重要度マップを生成してください。")
            return
        source = semantic["source"]
        old = self.semantic_overlays.get(source)
        if old and self.cmds.objExists(old):
            self.cmds.delete(old)
        try:
            overlay = semantic_workflow.visualize(semantic, self._semantic_channel())
            self.semantic_overlays[source] = overlay
            self._log("Semantic表示: {0}".format(overlay))
        except Exception as exc:
            self.cmds.warning(str(exc)); self._log("Semantic表示 ERROR: {0}".format(exc))

    def _apply_semantic_override(self, *_args):
        semantic = self._current_semantic_report()
        if not semantic:
            self.cmds.warning("先に重要度マップを生成してください。")
            return
        faces = semantic_workflow.selected_faces(semantic)
        if not faces:
            self.cmds.warning("元メッシュのFaceコンポーネントを選択してください。")
            return
        channel = self._semantic_channel()
        value = self.cmds.floatSliderGrp(self.semantic_value_field, query=True, value=True)
        semantic_workflow.apply_manual_override(semantic, channel, faces, value)
        self.semantic_reports[semantic["source"]] = semantic
        self._log("Manual override: {0} / {1} face(s) / value={2:.3f}".format(channel, len(faces), value))
        self._visualize_semantic_map()

    def _test_connection(self, *_args):
        try:
            settings = self._ai_settings()
            client = LMStudioClient(settings["base_url"], timeout_seconds=10)
            explicit_llm = settings["planner_model"]
            explicit_vlm = settings["vision_model"]
            try:
                models = client.list_models()
            except Exception:
                if not explicit_llm:
                    raise
                models = [item for item in (explicit_llm, explicit_vlm) if item]
            chosen = choose_models(models, explicit_llm, explicit_vlm)
            self._log("AI接続確認: {0} model(s)".format(len(models)))
            self._log("Planner={0} / VLM={1}".format(chosen["planner_model"] or "未検出", chosen["vision_model"] or "未検出"))
            if not explicit_llm and chosen["planner_model"]:
                self.cmds.textFieldGrp(self.llm_field, edit=True, text=chosen["planner_model"])
            if not explicit_vlm and chosen["vision_model"]:
                self.cmds.textFieldGrp(self.vlm_field, edit=True, text=chosen["vision_model"])
        except Exception as exc:
            self.cmds.warning(str(exc)); self._log("AI Endpoint ERROR: {0}".format(exc))

    def _progress(self, current: int, total: int, message: str) -> None:
        if self._progress_open:
            percent = int((float(current) / float(max(total, 1))) * 100)
            self.cmds.progressWindow(edit=True, progress=min(percent, 100), status=message)

    def _generate(self, *_args):
        if not self._selected_meshes():
            self.cmds.warning("ポリゴンメッシュを1つ以上選択してください。")
            return
        try:
            self.cmds.progressWindow(title="AI LOD Generator", progress=0, maxValue=100, status="準備中...", isInterruptable=False)
            self._progress_open = True
            self.last_report = candidate_generator.generate_lods(self._settings(), progress=self._progress, tool_version=TOOL_VERSION)
            if self.semantic_reports:
                self.last_report["semantic_phase1"] = list(self.semantic_reports.values())
            for mesh in self.last_report["meshes"]:
                self._log("生成完了: {0}".format(mesh["output_group"]))
                for lod in mesh["lods"]:
                    selection = lod.get("selection") or {}
                    self._log("  LOD{0}: {1} Tri={2} Score={3} Mode={4}".format(
                        lod["level"], lod["selected_candidate"], lod["selected_metrics"]["candidate_triangles"],
                        lod["selected_metrics"]["score"], selection.get("mode", "rule_based"),
                    ))
                    if selection.get("fallback_used"):
                        self._log("    fallback: {0}".format(selection.get("fallback_reason")))
            self.cmds.confirmDialog(title="AI LOD Generator", message="LOD1〜LOD3を生成しました。", button=["OK"])
        except Exception as exc:
            self.cmds.warning(str(exc)); self._log("ERROR: {0}".format(exc))
            self.cmds.confirmDialog(title="AI LOD Generator Error", message=str(exc), button=["OK"], icon="critical")
        finally:
            if self._progress_open:
                self.cmds.progressWindow(endProgress=True); self._progress_open = False

    def _export(self, *_args):
        payload: Optional[Dict[str, Any]] = self.last_report
        if payload is None and self.semantic_reports:
            payload = {
                "tool": "AI LOD Generator",
                "version": TOOL_VERSION,
                "feature": "semantic_lod_phase1",
                "generated_at": report.timestamp(),
                "semantic_phase1": list(self.semantic_reports.values()),
            }
        elif payload is not None and self.semantic_reports and "semantic_phase1" not in payload:
            payload["semantic_phase1"] = list(self.semantic_reports.values())
        if not payload:
            self.cmds.warning("先に重要度マップまたはLODを生成してください。")
            return
        paths = self.cmds.fileDialog2(fileMode=0, caption="LOD評価レポートを保存", fileFilter="JSON Files (*.json)")
        if paths:
            path = paths[0] if paths[0].lower().endswith(".json") else paths[0] + ".json"
            self._log("レポート保存: {0}".format(report.save_report(payload, path)))


_WINDOW_INSTANCE: Optional[LODGeneratorWindow] = None


def show():
    global _WINDOW_INSTANCE
    _WINDOW_INSTANCE = LODGeneratorWindow()
    _WINDOW_INSTANCE.build()
    return _WINDOW_INSTANCE.show()
