"""Safe, local preset definitions for MR. KIMBO Video AI Studio Qt6.

Settings are stored in QSettings by the GUI, never in the application folder.
No video content, paths, passwords, access tokens, or telemetry are stored.
"""
from __future__ import annotations

import json
import re

from studio_quality import validate_transition

PRESETS = {
    "Alerta OBS · Alta calidad": {
        "model": "auto", "resolution": "1080", "fps": "30",
        "border": 0, "feather": 1, "dehalo": 1, "temporal": 1, "spill": 0, "crf": 22,
        "transitions": {
            "fade_in": True, "fade_out": True, "fade_audio": True, "fade_duration": 0.6,
            "transition_in": "fade", "transition_out": "fade",
        },
    },
    "Performance · Anime / MMD": {
        "model": "isnet-anime", "resolution": "1080", "fps": "30",
        "border": 0, "feather": 0, "dehalo": 0, "temporal": 1, "spill": 0, "crf": 26,
    },
    "Balanced · BiRefNet Lite": {
        "model": "birefnet-general-lite", "resolution": "1080", "fps": "30",
        "border": 0, "feather": 1, "dehalo": 1, "temporal": 2, "spill": 0, "crf": 22,
    },
    "Ultra Precision · BiRefNet": {
        "model": "birefnet-general", "resolution": "1080", "fps": "30",
        "border": 0, "feather": 2, "dehalo": 2, "temporal": 2, "spill": 0, "crf": 18,
    },
    "Anime / MMD · equilibrado": {
        "model": "isnet-anime", "resolution": "1080", "fps": "30",
        "border": 0, "feather": 0, "dehalo": 1, "temporal": 1, "spill": 0, "crf": 26,
    },
    "Anime / MMD · cabello fino": {
        "model": "isnet-anime", "resolution": "1080", "fps": "30",
        "border": 0, "feather": 0, "dehalo": 0, "temporal": 1, "spill": 0, "crf": 26,
    },
    "Anime / MMD · bordes suaves": {
        "model": "isnet-anime", "resolution": "1080", "fps": "30",
        "border": 0, "feather": 1, "dehalo": 1, "temporal": 1, "spill": 0, "crf": 26,
    },
    "Anime / MMD · escena estática": {
        "model": "isnet-anime", "resolution": "1080", "fps": "30",
        "border": 0, "feather": 1, "dehalo": 1, "temporal": 2, "spill": 0, "crf": 26,
    },
    "Legado v0.3 · original": {
        "model": "isnet-anime", "resolution": "1080", "fps": "30",
        "border": 0, "feather": 0, "dehalo": 0, "temporal": 1, "spill": 0, "crf": 26,
    },
}
MAX_CUSTOM = 20
SETTINGS_KEY = "presets/background_v2"
LEGACY_SETTINGS_KEY = "presets/background_v1"
FIELDS = ("model", "resolution", "fps", "border", "feather", "dehalo", "temporal", "spill", "crf")
LEGACY_FIELDS = FIELDS[:-2]
TRANSITION_FIELDS = {"fade_in", "fade_out", "fade_audio", "fade_duration", "transition_in", "transition_out"}


def validate(data: dict, allowed_models=("isnet-anime",)) -> dict:
    if not isinstance(data, dict):
        raise ValueError("El preset debe contener campos de configuración.")
    base_fields = set(data) - {"transitions"}
    if base_fields == set(LEGACY_FIELDS):
        # Los presets anteriores se cargan sin perder opciones guardadas.
        data = {**data, "spill": 0, "crf": 26}
    elif base_fields != set(FIELDS):
        raise ValueError("El preset tiene campos faltantes o no reconocidos.")
    if data["model"] not in allowed_models:
        raise ValueError("El modelo ya no está disponible.")
    if data["resolution"] not in ("1080", "1440", "Original"):
        raise ValueError("Resolución no válida.")
    if data["fps"] not in ("30", "60"):
        raise ValueError("FPS no válidos.")
    for field, values in (("border", (-1, 0, 1)),
                          ("feather", (0, 1, 2)),
                          ("dehalo", (0, 1, 2)),
                          ("temporal", (0, 1, 2)),
                          ("spill", (0, 1, 2)),
                          ("crf", (18, 22, 26))):
        if type(data[field]) is not int or data[field] not in values:
            raise ValueError(f"El ajuste {field} no es válido.")
    cleaned = {field: data[field] for field in FIELDS}
    if "transitions" in data:
        effects = data["transitions"]
        if not isinstance(effects, dict) or set(effects) != TRANSITION_FIELDS:
            raise ValueError("La configuración de las transiciones no es válida.")
        duration, *_ = validate_transition(
            effects["fade_duration"], effects["fade_in"], effects["fade_out"], effects["fade_audio"],
            transition_in=effects["transition_in"], transition_out=effects["transition_out"])
        cleaned["transitions"] = {**effects, "fade_duration": duration}
    return cleaned


def validate_name(name: str) -> str:
    if not isinstance(name, str):
        raise ValueError("Nombre de preset no válido.")
    name = name.strip()
    if not 2 <= len(name) <= 40 or re.search(r"[\x00-\x1f\\/:*?<>|]", name):
        raise ValueError("Usa un nombre de 2 a 40 caracteres sin símbolos de ruta.")
    if name in PRESETS or name == "Ajustes manuales":
        raise ValueError("Ese nombre está reservado.")
    return name


def load_custom(settings, allowed_models=("isnet-anime",)) -> dict:
    """Descarta entradas corruptas o incompatibles sin impedir abrir la app."""
    try:
        raw = settings.value(SETTINGS_KEY, "", type=str)
        if not raw:
            raw = settings.value(LEGACY_SETTINGS_KEY, "{}", type=str)
        if len(raw) > 65536:
            return {}
        entries = json.loads(raw)
    except (ValueError, TypeError):
        return {}
    if not isinstance(entries, dict):
        return {}
    cleaned = {}
    for key, value in list(entries.items())[:MAX_CUSTOM]:
        try:
            name = validate_name(key)
            cleaned[name] = validate(value, allowed_models)
        except (ValueError, TypeError):
            continue
    return cleaned


def save_custom(settings, entries: dict, allowed_models=("isnet-anime",)):
    if not isinstance(entries, dict) or len(entries) > MAX_CUSTOM:
        raise ValueError(f"Se admiten hasta {MAX_CUSTOM} presets personales.")
    cleaned = {
        validate_name(name): validate(values, allowed_models)
        for name, values in entries.items()
    }
    settings.setValue(SETTINGS_KEY, json.dumps(cleaned, ensure_ascii=False, sort_keys=True))
    settings.sync()
