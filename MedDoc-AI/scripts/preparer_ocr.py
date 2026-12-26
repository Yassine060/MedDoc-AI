"""Prépare les modèles OCR à la première installation.

Le modèle latin/multilingue est inclus dans le paquet rapidocr. Le modèle
arabe (~8 Mo) est téléchargé une seule fois ici, pendant que l'utilisateur
est connecté pour pip, afin que l'OCR fonctionne ensuite hors ligne.
"""
import tempfile
from pathlib import Path


def main() -> int:
    try:
        from PIL import Image, ImageDraw

        from app.extraction import _ocr_image

        image = Image.new("RGB", (900, 260), "white")
        draw = ImageDraw.Draw(image)
        draw.text((40, 50), "MedDoc AI - OCR francais / english", fill="black")
        draw.text((40, 130), "Date : 12/03/2026", fill="black")
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tmp:
            image.save(tmp.name)
            path = Path(tmp.name)
        try:
            lines, note = _ocr_image(path)
        finally:
            path.unlink(missing_ok=True)
        print(f"OCR pret : {len(lines)} ligne(s) de test lues. {note}")
        return 0 if lines else 1
    except Exception as exc:  # ne jamais bloquer le lancement pour l'OCR
        print(f"ATTENTION : preparation OCR incomplete ({exc}).")
        print("Relancez LANCER.bat connecte a Internet, puis reimportez le document.")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
