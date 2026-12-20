"""Pruebas de presets y diseño Pro (sin GPU ni videos privados)."""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import studio_presets as presets
import model_manager as mm


class FakeSettings:
    def __init__(self):
        self.data = {}
        self.synced = False

    def value(self, key, default, type=str):
        return self.data.get(key, default)

    def setValue(self, key, value):
        self.data[key] = value

    def sync(self):
        self.synced = True


class PresetTests(unittest.TestCase):
    def test_builtin_presets_have_valid_parameters(self):
        for name, values in presets.PRESETS.items():
            self.assertEqual(presets.validate(values, ("auto", *mm.MODELS)), values)
            self.assertNotIn("backend", values)
            self.assertNotIn("source", values)

    def test_presets_persist_only_allowed_values_not_video_path(self):
        settings = FakeSettings()
        values = dict(presets.PRESETS["Anime / MMD · equilibrado"])
        saved = {"Mi preset de anime": values}
        presets.save_custom(settings, saved)
        self.assertTrue(settings.synced)
        self.assertEqual(presets.load_custom(settings), saved)
        content = json.loads(settings.data[presets.SETTINGS_KEY])
        self.assertNotIn("path", json.dumps(content))
        self.assertEqual(len(content["Mi preset de anime"]), 9)

    def test_corrupt_json_is_ignored_without_crashing(self):
        s = FakeSettings()
        s.data[presets.SETTINGS_KEY] = "[not valid JSON"
        self.assertEqual(presets.load_custom(s), {})
        s.data[presets.SETTINGS_KEY] = '{"Tóxico": {"runtime": "eval"}}'
        self.assertEqual(presets.load_custom(s), {})

    def test_invalid_values_and_names_are_rejected(self):
        data = dict(presets.PRESETS["Anime / MMD · equilibrado"])
        for field, value in (("dehalo", 5), ("border", True), ("fps", "240")):
            invalid = dict(data)
            invalid[field] = value
            with self.assertRaises(ValueError):
                presets.validate(invalid)
        for name in ("A", "Anime / MMD · equilibrado", "..\\evil", "name/dir", "x" * 41):
            with self.assertRaises(ValueError):
                presets.validate_name(name)

    def test_maximum_custom_preset_limit(self):
        s = FakeSettings()
        values = dict(presets.PRESETS["Anime / MMD · equilibrado"])
        with self.assertRaises(ValueError):
            presets.save_custom(s, {f"Preset {i:02d}": values for i in range(21)})

    def test_transitions_round_trip_without_rewriting_legacy_presets(self):
        settings = FakeSettings()
        legacy = dict(presets.PRESETS["Anime / MMD · equilibrado"])
        stored_v1 = json.dumps({"Anterior": legacy})
        settings.data[presets.LEGACY_SETTINGS_KEY] = stored_v1
        entries = presets.load_custom(settings)
        self.assertEqual(entries, {"Anterior": legacy})
        effects = dict(fade_in=True, fade_out=False, fade_audio=False, fade_duration=1.4,
                       transition_in="wipe_x", transition_out="iris")
        entries["Movimiento"] = {**legacy, "transitions": effects}
        presets.save_custom(settings, entries)
        self.assertEqual(presets.load_custom(settings), entries)
        self.assertEqual(settings.data[presets.LEGACY_SETTINGS_KEY], stored_v1)
        presets.save_custom(settings, {})
        self.assertEqual(presets.load_custom(settings), {})

    def test_invalid_transition_presets_are_rejected(self):
        values = dict(presets.PRESETS["Anime / MMD · equilibrado"])
        effects = dict(fade_in=True, fade_out=True, fade_audio=True, fade_duration=.6,
                       transition_in="fade", transition_out="iris")
        for invalid in (None, {}, {**effects, "fade_audio": 1}, {**effects, "fade_duration": 8},
                        {**effects, "transition_in": "unknown"}):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                presets.validate({**values, "transitions": invalid})


try:
    from PySide6.QtWidgets import QApplication, QScrollArea
    import studio_qt
except ImportError:
    QApplication = None


@unittest.skipUnless(QApplication is not None and os.environ.get("QT_QPA_PLATFORM") == "offscreen",
                     "La prueba gráfica requiere Qt6 offscreen en GitHub.")
class ProUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt_app = QApplication.instance() or QApplication([])

    def make_window(self):
        self.fake = FakeSettings()
        self.patcher = patch.object(studio_qt, "QSettings", return_value=self.fake)
        self.patcher.start()
        self.addCleanup(self.patcher.stop)
        window = studio_qt.StudioWindow()
        window.resize(1120, 780)
        window.show()
        self.qt_app.processEvents()
        self.addCleanup(window.close)
        return window

    def test_main_actions_remain_visible_when_controls_scroll(self):
        window = self.make_window()
        scroll = window.findChild(QScrollArea, "SettingsScroll")
        self.assertIsNotNone(scroll)
        scrollbar = scroll.verticalScrollBar()
        scrollbar.setValue(scrollbar.maximum())
        self.qt_app.processEvents()
        self.assertTrue(window.bg_preview.isVisible())
        self.assertTrue(window.bg_export.isVisible())
        self.assertTrue(window.probe.isVisible())
        self.assertGreater(window.bg_preview.width(), 40)
        self.assertGreater(window.bg_export.width(), 60)

    def test_gpu_chip_only_confirms_cuda_after_real_message(self):
        window = self.make_window()
        self.assertIn("SIN COMPROBAR", window.cuda_badge.text())
        window._on_log("CUDA ACTIVO")
        self.assertIn("CUDA ACTIVO", window.cuda_badge.text())
        window._on_log("CUDA NO DISPONIBLE: CPU")
        self.assertIn("CPU DISPONIBLE", window.cuda_badge.text())

    def test_builtin_selection_and_manual_edit_are_not_silent_saves(self):
        window = self.make_window()
        self.assertEqual(window.preset_choice.currentData(), "")
        idx = window.preset_choice.findData("built|Anime / MMD · equilibrado")
        self.assertGreater(idx, 0)
        window.preset_choice.setCurrentIndex(idx)
        self.assertEqual(window.bg_dehalo.currentData(), 1)
        self.assertEqual(window.bg_feather.currentData(), 0)
        window.bg_feather.setCurrentIndex(2)
        self.assertEqual(window.preset_choice.currentData(), "")
        self.assertEqual(self.fake.data, {}, "Nada se guarda sin pulsar Guardar.")

    def test_save_custom_and_reload_preset_without_overwriting_defaults(self):
        window = self.make_window()
        window.bg_dehalo.setCurrentIndex(1)
        window.fade_in_type.setCurrentIndex(window.fade_in_type.findData("wipe_y"))
        window.fade_out_type.setCurrentIndex(window.fade_out_type.findData("iris"))
        window.fade_duration.setValue(1.3)
        window.fade_audio.setChecked(False)
        window.fade_out.setChecked(False)
        expected_transitions = window._transition_values()
        with patch.object(studio_qt, "QInputDialog") as dialog:
            dialog.getText.return_value = ("Cabello fino personal", True)
            window._save_preset()
        self.assertIn("Cabello fino personal", window.custom_presets)
        self.assertTrue(self.fake.synced)
        self.assertEqual(window.preset_choice.currentData(),
                         "custom|Cabello fino personal")
        window.fade_out.setChecked(True)
        self.assertEqual(window.preset_choice.currentData(), "")
        window.bg_dehalo.setCurrentIndex(0)
        window.fade_in_type.setCurrentIndex(0)
        window.fade_out_type.setCurrentIndex(0)
        window.fade_duration.setValue(.6)
        window.fade_audio.setChecked(True)
        idx = window.preset_choice.findData("custom|Cabello fino personal")
        window.preset_choice.setCurrentIndex(idx)
        self.assertEqual(window.bg_dehalo.currentData(), 1)
        self.assertEqual(window._transition_values(), expected_transitions)
        self.assertFalse(window.fade_out_type.isEnabled())
        self.assertFalse(window.delete_preset.isHidden())
        self.assertEqual(set(presets.PRESETS), {
            "Anime / MMD · equilibrado", "Anime / MMD · cabello fino",
            "Anime / MMD · bordes suaves", "Anime / MMD · escena estática",
            "Legado v0.3 · original", "Performance · Anime / MMD",
            "Balanced · BiRefNet Lite", "Ultra Precision · BiRefNet",
            "Alerta OBS · Alta calidad",
        })

    def test_obs_preset_applies_export_and_transition_settings(self):
        window = self.make_window()
        name = "Alerta OBS · Alta calidad"
        window.preset_choice.setCurrentIndex(window.preset_choice.findData("built|" + name))
        self.assertEqual(window._preset_values(), presets.PRESETS[name])
        self.assertFalse(window.bg_experimental_matte.isChecked())
        self.assertFalse(window.delete_preset.isEnabled())

    def test_new_quality_profiles_apply_in_ui(self):
        window = self.make_window()
        window.fade_in_type.setCurrentIndex(window.fade_in_type.findData("iris"))
        effects = window._transition_values()
        for name in ("Performance · Anime / MMD", "Balanced · BiRefNet Lite",
                     "Ultra Precision · BiRefNet"):
            with self.subTest(name=name):
                idx = window.preset_choice.findData("built|" + name)
                self.assertGreater(idx, 0)
                window.preset_choice.setCurrentIndex(idx)
                self.assertEqual(window._preset_values(), {**presets.PRESETS[name], "transitions": effects})
        self.assertEqual(self.fake.data, {})

    def test_compact_log_toggle(self):
        window = self.make_window()
        self.assertFalse(window.logs.isVisible())
        window.log_toggle.click()
        self.qt_app.processEvents()
        self.assertTrue(window.logs.isVisible())
        window.log_toggle.click()
        self.qt_app.processEvents()
        self.assertFalse(window.logs.isVisible())


if __name__ == "__main__":
    unittest.main()
