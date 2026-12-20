"""Comparador visual seguro de un fotograma original y su versión procesada.

Genera un PNG con tablero alfa, sin subir archivos ni modificar los originales.
No pretende medir calidad con una sola imagen; permite inspección visual real.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path
from PIL import Image, ImageDraw, ImageOps


def unused_path(path: Path) -> Path:
    """Nunca sobrescribe una comparación anterior."""
    if not path.exists():
        return path
    for n in range(2, 10000):
        attempt = path.with_name(f"{path.stem}_{n}{path.suffix}")
        if not attempt.exists():
            return attempt
    raise RuntimeError("No hay un nombre de archivo libre para el comparador.")


def open_comparison(path: Path, report=print) -> None:
    if sys.platform == "win32":
        try:
            os.startfile(str(path))
        except OSError as error:
            report(f"No se pudo abrir el visor para la comparación guardada ({error}).")


def checkerboard(width: int, height: int, tile=24) -> Image.Image:
    image = Image.new("RGB", (width, height), (176, 181, 188))
    draw = ImageDraw.Draw(image)
    for y in range(0, height, tile):
        for x in range(0, width, tile):
            if ((x // tile) + (y // tile)) % 2:
                draw.rectangle(
                    (x, y, min(width - 1, x + tile - 1), min(height - 1, y + tile - 1)),
                    fill=(78, 85, 96),
                )
    return image


def _panel(source: Image.Image, width: int, height: int) -> Image.Image:
    layer = checkerboard(width, height)
    image = ImageOps.contain(source.convert("RGBA"), (width, height), Image.Resampling.LANCZOS)
    x = (width - image.width) // 2
    y = (height - image.height) // 2
    layer.paste(image, (x, y), image)
    return layer


def save_comparison(
    original: Image.Image,
    processed: Image.Image,
    output: Path,
    *,
    left_label: str = "ORIGINAL",
    right_label: str = "MEJORADO",
    panel_width: int = 640,
) -> Path:
    """Dos paneles alineados por aspecto; el de la derecha respeta el alfa.

    panel_width se limita para que un archivo 4K no genere un comparador gigante.
    """
    if panel_width < 160 or panel_width > 1024:
        raise ValueError("El tamaño del comparador debe estar entre 160 y 1024 px por panel.")
    if original.width < 1 or original.height < 1 or processed.width < 1 or processed.height < 1:
        raise ValueError("La imagen original y la procesada deben tener dimensiones válidas.")
    ratio = original.height / original.width
    panel_h = max(120, min(960, round(panel_width * ratio)))
    gap, top, bottom = 12, 52, 24
    output = unused_path(Path(output))
    canvas = Image.new("RGB", (panel_width * 2 + gap * 3, panel_h + top + bottom), (18, 25, 35))
    canvas.paste(_panel(original, panel_width, panel_h), (gap, top))
    canvas.paste(_panel(processed, panel_width, panel_h), (panel_width + gap * 2, top))
    draw = ImageDraw.Draw(canvas)
    draw.text((gap + 8, 18), left_label, fill=(220, 232, 245))
    draw.text((panel_width + gap * 2 + 8, 18), right_label, fill=(130, 233, 180))
    draw.text((gap + 8, top + panel_h + 6), "MR. KIMBO  /  VIDEO AI STUDIO", fill=(168, 187, 208))
    output.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(output, format="PNG", optimize=True)
    return output
