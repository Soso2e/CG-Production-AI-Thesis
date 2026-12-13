# -*- coding: utf-8 -*-
"""v0.5 UI combining Semantic LOD with persistent AI endpoint controls."""
from __future__ import annotations

from typing import Any, Dict, Iterable, List, Optional

from . import diagnostics, settings_store
from . import ui as base_ui
from .ai.lm_studio_client import LMStudioClient, choose_models
from .semantic import presets as semantic_presets

TOOL_VERSION = "0.5.0"
AUTO_LLM = "<Auto: Qwen text>"
AUTO_VLM = "<Auto: Qwen vision>"
base_ui.TOOL_VERSION = TOOL_VERSION


class LODGeneratorWindow(base_ui.LODGeneratorWindow):
    """Extend the Semantic LOD window without removing Phase 1 features."""

    def __init__(self):
        super(LODGeneratorWindow, self).__init__()
        self.protocol_field: Optional[str] = None
        self.host_field: Optional[str] = None
        self.port_field: Optional[str] = None
        self.path_field: Optional[str] = None
        self.llm_custom_field: Optional[str] = None
        self.vlm_custom_field: Optional[str] = None
        self.status_field: Optional[str] = None
        self.refresh_button: Optional[str] = None
        self.diagnostic_button: Optional[str] = None
        self._loading = False
        self._models: List[str] = []

    def build(self):
        c = self.cmds
        if c.window(base_ui.WINDOW_NAME, exists=True):
            c.deleteUI(base_ui.WINDOW_NAME, window=True)
        self.window = c.window(
            base_ui.WINDOW_NAME,
            title="AI LOD Generator v{0}".format(TOOL_VERSION),
            sizeable=True,
            widthHeight=(680, 1080),
        )
        c.scrollLayout(childResizable=True)
        c.columnLayout(adjustableColumn=True, rowSpacing=8)
        c.text(
            label=(
                "制作意図からSemantic Importance Mapを生成し、polyReduce候補の"
                "数値評価とローカルLLM/VLM判断を併用します。"
            ),
            align="left",
            wordWrap=True,
            height=40,
        )
        self._build_targets()
        self._build_semantic()
        self._build_lod()
        self._build_ai()

        c.rowLayout(numberOfColumns=2, adjustableColumn=1, columnWidth2=(505, 145))
        c.button(
            label="LOD1〜LOD3を生成",
            height=42,
            command=self._generate,
            backgroundColor=(0.32, 0.50, 0.34),
        )
        c.button(label="JSONを書き出す", height=42, command=self._export)
        c.setParent("..")
        c.frameLayout(label="Log", collapsable=True, marginWidth=8, marginHeight=8)
        self.log_field = c.scrollField(
            editable=False, wordWrap=False, height=230, text=""
        )
        c.setParent("..")

        self._refresh_selection()
        self._apply_saved(settings_store.load_settings(c))
        self._toggle_ai()
        return self.window

    def _build_targets(self):
        c = self.cmds
        c.frameLayout(label="Target Meshes", marginWidth=8, marginHeight=8)
        c.columnLayout(adjustableColumn=True, rowSpacing=4)
        self.mesh_list = c.textScrollList(height=80)
        c.rowLayout(numberOfColumns=2, adjustableColumn=1, columnWidth2=(500, 145))
        c.button(label="選択を更新", command=self._refresh_selection)
        c.button(label="解析", command=self._analyze)
        c.setParent(".."); c.setParent(".."); c.setParent("..")

    def _build_semantic(self):
        c = self.cmds
        c.frameLayout(
            label="Semantic LOD Phase 1 — Production Intent",
            marginWidth=8,
            marginHeight=8,
        )
        c.columnLayout(adjustableColumn=True, rowSpacing=5)
        self.semantic_preset_field = c.optionMenuGrp(
            label="Use Case", changeCommand=self._on_preset_changed
        )
        for _key, label in semantic_presets.preset_items():
            c.menuItem(label=label)
        self.semantic_prompt_field = c.scrollField(
            editable=True,
            wordWrap=True,
            height=78,
            text=semantic_presets.get_preset("third_person_character")["prompt"],
        )
        c.text(
            label=(
                "AIはMaya側で検出した選択セット・マテリアル・ジョイント等の"
                "候補IDだけを使用し、未特定部位は推測せず記録します。"
            ),
            align="left",
            wordWrap=True,
        )
        c.rowLayout(numberOfColumns=2, adjustableColumn=1, columnWidth2=(500, 145))
        c.button(
            label="重要度マップを生成",
            height=34,
            command=self._generate_semantic_map,
            backgroundColor=(0.36, 0.43, 0.64),
        )
        c.button(label="マップを表示", height=34, command=self._visualize_semantic_map)
        c.setParent("..")
        self.semantic_channel_field = c.optionMenuGrp(label="Display Channel")
        for channel in semantic_presets.CHANNELS:
            c.menuItem(label=channel)
        self.semantic_value_field = c.floatSliderGrp(
            label="Manual Value", field=True, minValue=0.0, maxValue=1.0, value=1.0
        )
        c.button(label="選択Faceへ手動値を適用", command=self._apply_semantic_override)
        c.setParent(".."); c.setParent("..")

    def _build_lod(self):
        c = self.cmds
        c.frameLayout(label="LOD Targets / Preserve", marginWidth=8, marginHeight=8)
        c.columnLayout(adjustableColumn=True, rowSpacing=4)
        for level, value in ((1, 50.0), (2, 25.0), (3, 10.0)):
            self.lod_fields[level] = c.floatSliderGrp(
                label="LOD{0}".format(level),
                field=True,
                minValue=1,
                maxValue=99,
                value=value,
            )
        self.spread_field = c.floatSliderGrp(
            label="候補幅", field=True, minValue=0, maxValue=20, value=8
        )
        for key, label in (
            ("border", "外周境界"),
            ("uv_border", "UV境界"),
            ("hard_edge", "ハードエッジ"),
            ("material_border", "マテリアル境界"),
            ("crease_edge", "クリース"),
            ("topology", "トポロジー維持"),
        ):
            self.preserve_fields[key] = c.checkBox(label=label, value=True)
        c.setParent(".."); c.setParent("..")

    def _build_ai(self):
        c = self.cmds
        c.frameLayout(label="AI Endpoint / Evaluation", marginWidth=8, marginHeight=8)
        c.columnLayout(adjustableColumn=True, rowSpacing=6)
        self.mode_field = c.optionMenuGrp(label="Mode", changeCommand=self._changed)
        c.menuItem(label="Rule-based"); c.menuItem(label="AI-assisted")
        c.separator(style="in", height=8)
        self.protocol_field = c.optionMenuGrp(label="Protocol", changeCommand=self._changed)
        c.menuItem(label="http"); c.menuItem(label="https")
        self.host_field = c.textFieldGrp(
            label="Host", text="127.0.0.1", changeCommand=self._changed
        )
        self.port_field = c.intFieldGrp(
            label="Port", numberOfFields=1, value1=1234, changeCommand=self._changed
        )
        self.path_field = c.textFieldGrp(
            label="API Path", text="/v1", changeCommand=self._changed
        )
        c.separator(style="in", height=8)
        self.llm_field = self._model_row("Planner Model", AUTO_LLM)
        self.llm_custom_field = c.textFieldGrp(
            label="Planner Override",
            text="",
            annotation="/modelsが使えないDeepSeek等ではモデルIDを直接入力",
            changeCommand=self._changed,
        )
        self.vlm_field = self._model_row("Vision Model", AUTO_VLM)
        self.vlm_custom_field = c.textFieldGrp(
            label="Vision Override",
            text="",
            changeCommand=self._changed,
        )
        self.use_vlm_field = c.checkBox(
            label="Viewport画像をVLMで比較", value=True, changeCommand=self._changed
        )
        self.retry_field = c.intSliderGrp(
            label="AI再試行", field=True, minValue=0, maxValue=2, value=1,
            changeCommand=self._changed,
        )
        self.remote_field = c.checkBox(
            label="localhost以外への送信を許可", value=False,
            changeCommand=self._changed,
        )
        c.rowLayout(numberOfColumns=3, adjustableColumn=1, columnWidth3=(280, 205, 160))
        self.refresh_button = c.button(
            label="接続・モデル一覧を更新", command=self._refresh_models
        )
        self.diagnostic_button = c.button(
            label="Maya + LLM/VLM診断", command=self._run_diagnostics
        )
        c.button(label="設定を保存", command=self._save_settings)
        c.setParent("..")
        c.rowLayout(numberOfColumns=2, adjustableColumn=1, columnWidth2=(500, 145))
        self.status_field = c.text(
            label="未接続", align="left", wordWrap=True, height=38
        )
        c.button(label="設定を初期化", command=self._reset_settings)
        c.setParent("..")
        c.text(
            label=(
                "LM StudioはAuto選択できます。DeepSeek等ではOverrideへモデルIDを"
                "入力し、環境変数へAPIキーを設定してください。"
            ),
            align="left",
            wordWrap=True,
        )
        c.setParent(".."); c.setParent("..")

    def _model_row(self, label: str, default: str) -> str:
        c = self.cmds
        c.rowLayout(numberOfColumns=2, adjustableColumn=2, columnWidth2=(155, 480))
        c.text(label=label, align="right")
        menu = c.optionMenu(changeCommand=self._changed)
        c.menuItem(label=default)
        c.setParent("..")
        return menu

    def _status(self, message: str):
        if self.status_field:
            self.cmds.text(self.status_field, edit=True, label=message)

    def _model(self, control: str, custom_control: str, auto_label: str) -> str:
        custom = self.cmds.textFieldGrp(custom_control, query=True, text=True).strip()
        if custom:
            return custom
        value = self.cmds.optionMenu(control, query=True, value=True)
        return "" if value == auto_label else str(value)

    def _set_models(
        self,
        control: str,
        custom_control: str,
        auto_label: str,
        models: Iterable[str],
        selected: str = "",
    ):
        c = self.cmds
        c.optionMenu(control, edit=True, deleteAllItems=True)
        labels = [auto_label] + sorted(set(str(x) for x in models if str(x).strip()))
        for label in labels:
            c.menuItem(parent=control, label=label)
        if selected and selected in labels:
            c.optionMenu(control, edit=True, value=selected)
            c.textFieldGrp(custom_control, edit=True, text="")
        else:
            c.optionMenu(control, edit=True, value=auto_label)
            c.textFieldGrp(custom_control, edit=True, text=selected or "")

    def _endpoint_fields(self) -> Dict[str, Any]:
        c = self.cmds
        return {
            "protocol": c.optionMenuGrp(self.protocol_field, query=True, value=True),
            "host": c.textFieldGrp(self.host_field, query=True, text=True),
            "port": c.intFieldGrp(self.port_field, query=True, value1=True),
            "api_path": c.textFieldGrp(self.path_field, query=True, text=True),
        }

    def _base_url(self) -> str:
        values = self._endpoint_fields()
        return settings_store.build_base_url(
            values["protocol"], values["host"], values["port"], values["api_path"]
        )

    def _persistent(self) -> Dict[str, Any]:
        c = self.cmds
        values = self._endpoint_fields()
        values.update({
            "evaluation_mode": self._mode(),
            "planner_model": self._model(
                self.llm_field, self.llm_custom_field, AUTO_LLM
            ),
            "vision_model": self._model(
                self.vlm_field, self.vlm_custom_field, AUTO_VLM
            ),
            "use_vlm": c.checkBox(self.use_vlm_field, query=True, value=True),
            "max_retry_rounds": c.intSliderGrp(
                self.retry_field, query=True, value=True
            ),
            "allow_remote_endpoint": c.checkBox(
                self.remote_field, query=True, value=True
            ),
        })
        return values

    def _apply_saved(self, values: Dict[str, Any]):
        c = self.cmds
        values = settings_store.normalize_persistent_settings(values)
        self._loading = True
        try:
            c.optionMenuGrp(
                self.mode_field,
                edit=True,
                value=(
                    "AI-assisted"
                    if values["evaluation_mode"] == "ai_assisted"
                    else "Rule-based"
                ),
            )
            c.optionMenuGrp(self.protocol_field, edit=True, value=values["protocol"])
            c.textFieldGrp(self.host_field, edit=True, text=values["host"])
            c.intFieldGrp(self.port_field, edit=True, value1=int(values["port"]))
            c.textFieldGrp(self.path_field, edit=True, text=values["api_path"])
            self._set_models(
                self.llm_field, self.llm_custom_field, AUTO_LLM,
                self._models, values["planner_model"],
            )
            self._set_models(
                self.vlm_field, self.vlm_custom_field, AUTO_VLM,
                self._models, values["vision_model"],
            )
            c.checkBox(self.use_vlm_field, edit=True, value=values["use_vlm"])
            c.intSliderGrp(
                self.retry_field, edit=True, value=values["max_retry_rounds"]
            )
            c.checkBox(
                self.remote_field, edit=True,
                value=values["allow_remote_endpoint"],
            )
        finally:
            self._loading = False

    def _changed(self, *_):
        self._toggle_ai()
        if not self._loading:
            self._save_silent()

    def _save_silent(self):
        try:
            settings_store.save_settings(self.cmds, self._persistent())
        except Exception:
            pass

    def _save_settings(self, *_):
        try:
            saved = settings_store.save_settings(self.cmds, self._persistent())
            url = settings_store.build_base_url(
                saved["protocol"], saved["host"], saved["port"], saved["api_path"]
            )
            self._status("設定保存済み: {0}".format(url))
            self._log("AI Endpoint設定を保存しました。")
        except Exception as exc:
            self.cmds.warning(str(exc)); self._log("設定保存 ERROR: {0}".format(exc))

    def _reset_settings(self, *_):
        self._models = []
        self._apply_saved(settings_store.reset_settings(self.cmds))
        self._toggle_ai()
        self._status("設定を初期化しました。")
        self._log("AI Endpoint設定を初期値へ戻しました。")

    def _toggle_ai(self, *_):
        enabled = self._mode() == "ai_assisted"
        for control in (
            self.protocol_field, self.host_field, self.port_field,
            self.path_field, self.retry_field,
        ):
            if control:
                self.cmds.control(control, edit=True, enable=enabled)
        for control in (self.llm_field, self.vlm_field):
            if control:
                self.cmds.optionMenu(control, edit=True, enable=enabled)
        for control in (self.llm_custom_field, self.vlm_custom_field):
            if control:
                self.cmds.textFieldGrp(control, edit=True, enable=enabled)
        if self.use_vlm_field:
            self.cmds.checkBox(self.use_vlm_field, edit=True, enable=enabled)
        if self.remote_field:
            self.cmds.checkBox(self.remote_field, edit=True, enable=enabled)
        for button in (self.refresh_button, self.diagnostic_button):
            if button:
                self.cmds.button(button, edit=True, enable=enabled)

    def _ai_settings(self) -> Dict[str, Any]:
        c = self.cmds
        return {
            "evaluation_mode": self._mode(),
            "base_url": self._base_url(),
            "planner_model": self._model(
                self.llm_field, self.llm_custom_field, AUTO_LLM
            ),
            "vision_model": self._model(
                self.vlm_field, self.vlm_custom_field, AUTO_VLM
            ),
            "use_vlm": c.checkBox(self.use_vlm_field, query=True, value=True),
            "max_retry_rounds": c.intSliderGrp(
                self.retry_field, query=True, value=True
            ),
            "allow_remote_endpoint": c.checkBox(
                self.remote_field, query=True, value=True
            ),
            "timeout_seconds": 90.0,
            "temperature": 0.1,
        }

    def _refresh_models(self, *_):
        try:
            self._save_silent()
            settings = self._ai_settings()
            models = LMStudioClient(
                settings["base_url"], timeout_seconds=10
            ).list_models()
            if not models:
                raise RuntimeError("Endpointに利用可能なモデルがありません。")
            self._models = list(models)
            explicit_llm = settings["planner_model"]
            explicit_vlm = settings["vision_model"]
            self._loading = True
            try:
                self._set_models(
                    self.llm_field, self.llm_custom_field, AUTO_LLM,
                    models, explicit_llm,
                )
                self._set_models(
                    self.vlm_field, self.vlm_custom_field, AUTO_VLM,
                    models, explicit_vlm,
                )
            finally:
                self._loading = False
            chosen = choose_models(models, explicit_llm, explicit_vlm)
            self._status(
                "接続成功: {0} models / Auto Planner={1} / Auto VLM={2}".format(
                    len(models),
                    chosen["planner_model"] or "未検出",
                    chosen["vision_model"] or "未検出",
                )
            )
            self._log("AI Endpoint接続成功: {0} model(s)".format(len(models)))
            self._save_silent()
        except Exception as exc:
            settings = self._ai_settings()
            if settings.get("planner_model"):
                self._status(
                    "モデル一覧取得失敗。Planner Overrideを使用: {0}".format(
                        settings["planner_model"]
                    )
                )
                self._log("モデル一覧 WARNING: {0}".format(exc))
                return
            self._status("接続失敗: {0}".format(exc))
            self.cmds.warning(str(exc)); self._log("AI Endpoint ERROR: {0}".format(exc))

    def _run_diagnostics(self, *_):
        try:
            self._save_silent()
            self._status("診断中...")
            result = diagnostics.run_maya_diagnostics(self._ai_settings())
            for line in diagnostics.format_report_lines(result):
                self._log(line)
            self._status(
                "実機診断: {0}".format("PASS" if result.get("ok") else "FAIL")
            )
        except Exception as exc:
            self._status("診断失敗: {0}".format(exc))
            self.cmds.warning(str(exc)); self._log("診断 ERROR: {0}".format(exc))


_WINDOW_INSTANCE: Optional[LODGeneratorWindow] = None


def show():
    global _WINDOW_INSTANCE
    _WINDOW_INSTANCE = LODGeneratorWindow()
    _WINDOW_INSTANCE.build()
    return _WINDOW_INSTANCE.show()
