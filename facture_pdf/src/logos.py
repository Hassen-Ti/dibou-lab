"""Génération de logos d'entreprise fictifs (PNG)."""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


LOGO_SPECS = [
    {
        "filename": "logo_nordis.png",
        "bg": (15, 76, 129),
        "accent": (255, 193, 7),
        "text": "N",
        "subtitle": "NORDIS",
    },
    {
        "filename": "logo_atlantica.png",
        "bg": (0, 105, 92),
        "accent": (178, 223, 219),
        "text": "A",
        "subtitle": "ATLANTICA",
    },
    {
        "filename": "logo_lumina.png",
        "bg": (123, 31, 162),
        "accent": (243, 229, 245),
        "text": "L",
        "subtitle": "LUMINA",
    },
    {
        "filename": "logo_ferforge.png",
        "bg": (55, 71, 79),
        "accent": (255, 112, 67),
        "text": "F",
        "subtitle": "FERFORGE",
    },
]


def _font(size: int) -> ImageFont.ImageFont:
    for name in (
        "arialbd.ttf",
        "Arial Bold.ttf",
        "DejaVuSans-Bold.ttf",
        "segoeuib.ttf",
    ):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default()


def generate_logos(output_dir: Path) -> list[Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    paths: list[Path] = []

    for spec in LOGO_SPECS:
        size = 280
        img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)

        margin = 8
        draw.rounded_rectangle(
            [margin, margin, size - margin, size - margin],
            radius=36,
            fill=spec["bg"],
        )
        # Cercle accent
        draw.ellipse([70, 40, 210, 180], outline=spec["accent"], width=6)
        font_big = _font(72)
        font_small = _font(18)
        bbox = draw.textbbox((0, 0), spec["text"], font=font_big)
        tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
        draw.text(
            ((size - tw) / 2, 70),
            spec["text"],
            fill=spec["accent"],
            font=font_big,
        )
        bbox2 = draw.textbbox((0, 0), spec["subtitle"], font=font_small)
        tw2 = bbox2[2] - bbox2[0]
        draw.text(
            ((size - tw2) / 2, 200),
            spec["subtitle"],
            fill=(255, 255, 255),
            font=font_small,
        )

        path = output_dir / spec["filename"]
        img.save(path, "PNG")
        paths.append(path)

    return paths
