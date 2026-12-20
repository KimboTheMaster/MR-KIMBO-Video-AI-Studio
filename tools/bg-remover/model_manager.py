# -*- coding: utf-8 -*-
"""Gestor de modelos seleccionados y verificados para MR. KIMBO BG Remover.

La descarga siempre requiere un clic explícito. Archivos opcionales residen en
%LOCALAPPDATA% y no se pierden al actualizar el ejecutable portable.
"""
from __future__ import annotations

import hashlib
import os
import shutil
import sys
import threading
from pathlib import Path
from urllib.request import Request, urlopen

LOCK = threading.RLock()
RELEASE = "https://github.com/danielgatis/rembg/releases/download/v0.0.0/"

# Checksums oficiales publicados en las sesiones de rembg.
MODELS = {
    "isnet-anime": {
        "label": "Anime / MMD",
        "description": "Recomendado para personajes 2D, 3D estilizados y MMD. Incluido offline.",
        "filename": "isnet-anime.onnx",
        "checksum": "6f184e756bb3bd901c8849220a83e38e",
        "url": None,
    },
    "birefnet-general-lite": {
        "label": "Detalles y objetos",
        "description": "Alternativa general: objetos, cabello, mascotas, videos de cualquier tipo.",
        "filename": "birefnet-general-lite.onnx",
        "checksum": "4fab47adc4ff364be1713e97b7e66334",
        "url": RELEASE + "BiRefNet-general-bb_swin_v1_tiny-epoch_232.onnx",
    },
    "birefnet-general": {
        "label": "Alta precisión (BiRefNet)",
        "description": "Modelo general completo de 1024x1024; opcional, mayor demanda de memoria.",
        "filename": "birefnet-general.onnx",
        "checksum": "7a35a0141cbbc80de11d9c9a28f52697",
        "url": RELEASE + "BiRefNet-general-epoch_244.onnx",
    },
    "u2net_human_seg": {
        "label": "Personas reales",
        "description": "Especializado en siluetas humanas, retratos y videos con personas.",
        "filename": "u2net_human_seg.onnx",
        "checksum": "c09ddc2e0104f800e3e1bb4652583d1f",
        "url": RELEASE + "u2net_human_seg.onnx",
    },
    "isnet-general-use": {
        "label": "Uso general",
        "description": "Segunda alternativa general para escenas donde otro modelo falle.",
        "filename": "isnet-general-use.onnx",
        "checksum": "fc16ebd8b0c10d971d3513d564d01e29",
        "url": RELEASE + "isnet-general-use.onnx",
    },
}

MAX_DOWNLOAD_BYTES = 2 * 1024**3
CHUNK_BYTES = 1024 * 1024


def app_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def user_model_home() -> Path:
    local = os.getenv("LOCALAPPDATA")
    if not local:
        local = str(Path.home() / "AppData" / "Local") if os.name == "nt" else str(Path.home() / ".local" / "share")
    return Path(local) / "MR_KIMBO_BG_Remover" / "model-cache"


def packaged_home() -> Path:
    return app_dir() / "model-cache"


def model_filename(name: str) -> str:
    if name not in MODELS:
        raise ValueError("Modelo no permitido: " + str(name))
    return MODELS[name]["filename"]


def file_in_home(home: Path, name: str) -> Path:
    return home / "models" / name / model_filename(name)


def ready_path(name: str) -> Path | None:
    if name not in MODELS:
        raise ValueError("Modelo no reconocido: " + str(name))
    roots = [packaged_home(), user_model_home()] if name == "isnet-anime" else [user_model_home(), packaged_home()]
    for root in roots:
        p = file_in_home(root, name)
        if p.is_file() and p.stat().st_size > 1_000_000:
            return p
    return None


def is_ready(name: str) -> bool:
    return ready_path(name) is not None


def preferred_local_model(*, exclude=None) -> str | None:
    """Pick one installed model for the entire job. Avoid downloads and per-frame switches."""
    order = ("birefnet-general", "birefnet-general-lite", "isnet-general-use",
             "isnet-anime", "u2net_human_seg")
    return next((name for name in order if name != exclude and is_ready(name)), None)


def status(name: str) -> str:
    path = ready_path(name)
    if path is None:
        return "No descargado"
    if name == "isnet-anime" and packaged_home() in path.parents:
        return "Incluido (sin Internet)"
    size_mb = round(path.stat().st_size / 1024**2)
    return f"Instalado ({size_mb} MB)"


def validate_checksum(path: Path, name: str, progress=None) -> None:
    expected = MODELS[name]["checksum"]
    digest = hashlib.md5()
    with path.open("rb") as f:
        while True:
            data = f.read(4 * 1024 * 1024)
            if not data:
                break
            digest.update(data)
    if digest.hexdigest().lower() != expected:
        raise RuntimeError(
            "Archivo ONNX inválido: la suma MD5 no coincide con la publicada por rembg. "
            "No se instalará ni ejecutará este modelo."
        )
    if progress:
        progress("Integridad comprobada.")


def select_home(name: str) -> Path:
    """Configura el cache activo para rembg (proteger con LOCK)."""
    path = ready_path(name)
    if path is None:
        raise FileNotFoundError(
            f"El modelo '{name}' no está instalado. Pulsa 'Gestionar modelos IA' "
            "y usa 'Descargar' o 'Importar archivo ONNX'."
        )
    validate_checksum(path, name)
    root = path.parent.parent.parent
    os.environ["U2NET_HOME"] = str(root)
    os.environ["REMBG_HOME"] = str(root)
    return path


def create_session(name: str, providers=None, *, tiled_birefnet=False):
    """No descarga modelos: selecciona cache y proveedor ONNX explícito."""
    from rembg import new_session
    with LOCK:
        original = select_home(name)
        if providers is None:
            providers = ["CPUExecutionProvider"]
        if tiled_birefnet and name == "birefnet-general":
            from studio_birefnet import create_tiled_session
            return create_tiled_session(original, providers)
        return new_session(name, providers=providers)


def download_model(name: str, progress=None, cancel_event=None) -> Path:
    """Descarga explícita, con porcentaje (si hay Content-Length) y comprobación MD5."""
    if name not in MODELS or not MODELS[name]["url"]:
        raise ValueError("Este modelo ya está incluido o no tiene descarga independiente.")
    with LOCK:
        existing = ready_path(name)
        if existing:
            # Si el archivo opcional se corrompió, el usuario puede volver a descargarlo.
            try:
                validate_checksum(existing, name)
                if progress:
                    progress("Ya está descargado y verificado.")
                return existing
            except RuntimeError:
                if existing.resolve() == file_in_home(user_model_home(), name).resolve():
                    existing.unlink()
                    if progress:
                        progress("Modelo anterior dañado: se descargará nuevamente.")
                else:
                    raise RuntimeError("El modelo que acompaña al programa no pasó la verificación.")
        root = user_model_home()
        dest = file_in_home(root, name)
        dest.parent.mkdir(parents=True, exist_ok=True)
        part = dest.with_name(dest.name + ".descarga_parcial")
        if progress:
            progress("Conectando con el repositorio oficial del modelo...")
        req = Request(MODELS[name]["url"], headers={"User-Agent": "MR-KIMBO-BG-Remover/0.1.4"})
        received = 0
        last_report = -1
        try:
            with urlopen(req, timeout=45) as response, part.open("wb") as target:
                total = int(response.headers.get("Content-Length") or 0)
                if total and total > MAX_DOWNLOAD_BYTES:
                    raise RuntimeError("Archivo excede el tamaño máximo permitido.")
                digest = hashlib.md5()
                while True:
                    if cancel_event is not None and cancel_event.is_set():
                        raise InterruptedError("Descarga cancelada: se elimina el archivo incompleto.")
                    chunk = response.read(CHUNK_BYTES)
                    if not chunk:
                        break
                    received += len(chunk)
                    if received > MAX_DOWNLOAD_BYTES:
                        raise RuntimeError("Descarga supera el tamaño máximo permitido.")
                    target.write(chunk)
                    digest.update(chunk)
                    mb = received / 1024**2
                    percent = int(received / total * 100) if total else 0
                    milestone = percent if total else int(mb // 10)
                    if progress and milestone != last_report:
                        progress(f"Descargando: {percent}% ({mb:.0f} MB)" if total else f"Descargando: {mb:.0f} MB")
                        last_report = milestone
            if received <= 1_000_000:
                raise RuntimeError("El modelo descargado está incompleto.")
            if digest.hexdigest().lower() != MODELS[name]["checksum"]:
                raise RuntimeError("La verificación de integridad falló: no se guardó el modelo.")
            os.replace(part, dest)
            if progress:
                progress("Modelo descargado y verificado correctamente.")
            return dest
        except Exception as exc:
            try:
                part.unlink(missing_ok=True)
            except OSError:
                pass
            if isinstance(exc, InterruptedError):
                raise
            if isinstance(exc, (OSError, ConnectionError)):
                raise RuntimeError(
                    "No se pudo acceder a GitHub para descargar el modelo. "
                    "Puedes usar 'Importar ONNX' si tienes el archivo oficial. "
                    f"Detalle: {exc}"
                ) from exc
            raise


def import_model(name: str, source: Path, progress=None) -> Path:
    """Importa archivo del usuario únicamente si coincide con el checksum oficial."""
    if name == "isnet-anime":
        raise ValueError("El modelo Anime/MMD viene incluido en el programa.")
    if name not in MODELS:
        raise ValueError("Modelo no admitido.")
    source = Path(source)
    if not source.is_file():
        raise FileNotFoundError(str(source))
    with LOCK:
        if progress:
            progress("Verificando archivo ONNX seleccionado...")
        validate_checksum(source, name)
        dest = file_in_home(user_model_home(), name)
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_name(dest.name + ".importando")
        try:
            if source.resolve() == dest.resolve():
                return dest
            shutil.copyfile(source, tmp)
            validate_checksum(tmp, name)
            os.replace(tmp, dest)
            if progress:
                progress("Modelo importado y verificado correctamente.")
            return dest
        finally:
            tmp.unlink(missing_ok=True)
