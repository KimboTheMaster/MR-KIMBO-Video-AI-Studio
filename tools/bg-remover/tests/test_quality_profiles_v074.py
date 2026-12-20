import unittest
import studio_presets as presets
import model_manager as mm


class QualityProfileTests(unittest.TestCase):
    def test_profiles_are_valid_and_use_registered_models(self):
        for name in ("Performance · Anime / MMD", "Balanced · BiRefNet Lite",
                     "Ultra Precision · BiRefNet"):
            with self.subTest(name=name):
                self.assertEqual(presets.validate(presets.PRESETS[name], mm.MODELS),
                                 presets.PRESETS[name])

    def test_profiles_preserve_output_dimensions_and_rate(self):
        names = ("Performance · Anime / MMD", "Balanced · BiRefNet Lite",
                 "Ultra Precision · BiRefNet")
        profiles = [presets.PRESETS[n] for n in names]
        self.assertEqual([p["crf"] for p in profiles], [26, 22, 18])
        self.assertTrue(all(p["resolution"] == "1080" and p["fps"] == "30"
                            and p["spill"] == 0 for p in profiles))

    def test_legacy_preset_preserved(self):
        p = presets.PRESETS["Legado v0.3 · original"]
        self.assertEqual((p["model"], p["feather"], p["dehalo"], p["crf"]),
                         ("isnet-anime", 0, 0, 26))
