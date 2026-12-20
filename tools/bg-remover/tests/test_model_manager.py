"""Pruebas offline para el gestor de modelos, sin descargas reales."""
import hashlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import model_manager as mm


class FakeResponse(io.BytesIO):
    def __init__(self, data):
        super().__init__(data)
        self.headers = {"Content-Length": str(len(data))}


class ModelManagerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="mr-kimbo-models-")
        root = Path(self.tmp.name)
        self.patch_user = patch.object(mm, "user_model_home", return_value=root / "user-cache")
        self.patch_packaged = patch.object(mm, "packaged_home", return_value=root / "portable-cache")
        self.patch_user.start()
        self.patch_packaged.start()
        self.addCleanup(self.patch_user.stop)
        self.addCleanup(self.patch_packaged.stop)
        self.addCleanup(self.tmp.cleanup)

    def test_curated_models_only(self):
        self.assertIn("isnet-anime", mm.MODELS)
        self.assertIn("birefnet-general-lite", mm.MODELS)
        self.assertIn("u2net_human_seg", mm.MODELS)
        self.assertIn("birefnet-general", mm.MODELS)
        self.assertEqual(set(mm.MODELS), {"isnet-anime", "birefnet-general-lite",
                                         "birefnet-general", "u2net_human_seg",
                                         "isnet-general-use"})
        self.assertFalse(mm.is_ready("u2net_human_seg"))
        self.assertEqual(mm.status("u2net_human_seg"), "No descargado")

    def test_offline_packaged_anime(self):
        p = mm.file_in_home(mm.packaged_home(), "isnet-anime")
        p.parent.mkdir(parents=True)
        p.write_bytes(b"A" * 1_000_001)
        self.assertEqual(mm.ready_path("isnet-anime"), p)
        self.assertIn("Incluido", mm.status("isnet-anime"))

    def test_automatic_selection_only_picks_installed_models(self):
        self.assertIsNone(mm.preferred_local_model())
        anime = mm.file_in_home(mm.packaged_home(), "isnet-anime")
        anime.parent.mkdir(parents=True)
        anime.write_bytes(b"A" * 1_000_001)
        self.assertEqual(mm.preferred_local_model(), "isnet-anime")
        for name in ("birefnet-general-lite", "birefnet-general"):
            path = mm.file_in_home(mm.user_model_home(), name)
            path.parent.mkdir(parents=True)
            path.write_bytes(b"A" * 1_000_001)
            self.assertEqual(mm.preferred_local_model(), name)
        self.assertEqual(mm.preferred_local_model(exclude="birefnet-general"), "birefnet-general-lite")

    def test_select_home_rejects_modified_model(self):
        name = "birefnet-general"
        payload = b"K" * 1_100_000
        p = mm.file_in_home(mm.user_model_home(), name)
        p.parent.mkdir(parents=True)
        p.write_bytes(payload)
        with patch.dict(mm.MODELS, {name: dict(mm.MODELS[name], checksum=hashlib.md5(payload).hexdigest())}):
            with patch.dict(mm.os.environ, {}, clear=False):
                self.assertEqual(mm.select_home(name), p)
                p.write_bytes(b"L" * len(payload))
                with self.assertRaisesRegex(RuntimeError, "suma MD5"):
                    mm.select_home(name)

    def test_install_and_reuse_verified_download(self):
        name = "u2net_human_seg"
        payload = b"K" * 1_100_000
        checksum = hashlib.md5(payload).hexdigest()
        options = dict(mm.MODELS[name], checksum=checksum)
        reports = []
        with patch.dict(mm.MODELS, {name: options}), patch.object(mm, "urlopen", side_effect=lambda request, timeout: FakeResponse(payload)) as get:
            actual = mm.download_model(name, reports.append)
            self.assertTrue(actual.is_file())
            self.assertEqual(actual.read_bytes(), payload)
            self.assertTrue(any("100%" in line for line in reports))
            mm.download_model(name)
            self.assertEqual(get.call_count, 1)

    def test_reject_bad_hash_and_remove_partial(self):
        name = "isnet-general-use"
        payload = b"L" * 1_100_000
        with patch.object(mm, "urlopen", side_effect=lambda request, timeout: FakeResponse(payload)):
            with self.assertRaisesRegex(RuntimeError, "integridad"):
                mm.download_model(name)
        self.assertFalse(mm.file_in_home(mm.user_model_home(), name).exists())
        self.assertFalse(mm.file_in_home(mm.user_model_home(), name).with_suffix(".onnx.descarga_parcial").exists())

    def test_import_good_file_and_reject_wrong_file(self):
        name = "birefnet-general-lite"
        data = b"O" * 1_100_000
        src = Path(self.tmp.name) / "download.onnx"
        src.write_bytes(data)
        expected = hashlib.md5(data).hexdigest()
        with patch.dict(mm.MODELS, {name: dict(mm.MODELS[name], checksum=expected)}):
            dst = mm.import_model(name, src)
            self.assertEqual(dst.read_bytes(), data)
            self.assertEqual(mm.status(name), "Instalado (1 MB)")
        with self.assertRaisesRegex(RuntimeError, "suma MD5"):
            mm.import_model("u2net_human_seg", src)


if __name__ == "__main__":
    unittest.main()
