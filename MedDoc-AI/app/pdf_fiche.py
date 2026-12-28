"""PDF professionnel d'une fiche clinique validée (champs relus et paraphés).

Mise en page A4 :
- en-tête : identité du cabinet (nom, adresse, téléphone) à gauche et
  coordonnées du médecin validateur en haut à droite ;
- bloc patient ;
- tableau des seuls champs remplis et validés (libellé + valeur validée) ;
- pied de page : paraphe du médecin (tracé vectoriel) et mentions légales.
"""
import io
import os
import re
from datetime import datetime
from xml.sax.saxutils import escape as xml_escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

NAVY = colors.HexColor("#0F2D4A")
EMERALD = colors.HexColor("#0F6C4C")
MUTED = colors.HexColor("#64748B")
BORDER = colors.HexColor("#DCE5E0")
ICE = colors.HexColor("#F4F7F6")
SOFT = colors.HexColor("#ECFDF5")

_FONTES = {}


def _enregistrer_fontes():
    if _FONTES:
        return _FONTES
    candidats = [
        (r"C:\Windows\Fonts\arial.ttf", r"C:\Windows\Fonts\arialbd.ttf"),
        ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
         "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
        ("/usr/share/fonts/dejavu/DejaVuSans.ttf",
         "/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf"),
        ("/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
         "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"),
        ("/Library/Fonts/Arial.ttf", "/Library/Fonts/Arial Bold.ttf"),
    ]
    for regular, bold in candidats:
        if os.path.isfile(regular) and os.path.isfile(bold):
            try:
                pdfmetrics.registerFont(TTFont("MedDocSans", regular))
                pdfmetrics.registerFont(TTFont("MedDocSans-Bold", bold))
                _FONTES.update({"regular": "MedDocSans", "bold": "MedDocSans-Bold"})
                return _FONTES
            except Exception:
                continue
    _FONTES.update({"regular": "Helvetica", "bold": "Helvetica-Bold"})
    return _FONTES


_ARABE = re.compile(r"[\u0600-\u06FF]")
try:  # mise en forme arabe facultative (déjà installée avec RapidOCR)
    import arabic_reshaper
    from bidi.algorithm import get_display as _bidi_display
except Exception:  # pragma: no cover - repli honnête
    arabic_reshaper = None
    _bidi_display = None


def _affichable(valeur) -> str:
    texte = str(valeur if valeur is not None else "")
    if _ARABE.search(texte) and arabic_reshaper is not None and _bidi_display is not None:
        try:
            return _bidi_display(arabic_reshaper.reshape(texte))
        except Exception:
            return texte
    return texte


def _p(valeur) -> str:
    """Texte échappé pour Paragraph reportlab."""
    return xml_escape(_affichable(valeur)).replace("\n", "<br/>")


# ---------------------------------------------------------------- paraphe SVG
_TOKEN = re.compile(r"[MLCZmlcz]|-?\d*\.?\d+")


def _dessiner_paraphe(canvas, strokes, x, y, w, h, couleur=NAVY):
    """Convertit les tracés SVG du paraphe (viewBox 200x100) en vecteurs PDF."""
    dessine = False
    for trace in (strokes or [])[:40]:
        if not isinstance(trace, str) or not trace.strip():
            continue
        trace = trace[:6000]
        tokens = _TOKEN.findall(trace)
        i, cmd = 0, None
        cx = cy = sx = sy = 0.0

        def tr(px, py):
            return x + (px / 200.0) * w, y + (1.0 - py / 100.0) * h

        chemin = canvas.beginPath()
        commence = False
        while i < len(tokens):
            tok = tokens[i]
            if tok.isalpha():
                cmd = tok
                i += 1
                if cmd in "Zz" and commence:
                    chemin.close()
                    cx, cy = sx, sy
                continue
            if cmd is None:
                break
            try:
                if cmd in "Mm":
                    px, py = float(tokens[i]), float(tokens[i + 1])
                    i += 2
                    if cmd == "m":
                        px, py = px + cx, py + cy
                    cx, cy = sx, sy = px, py
                    tx, ty = tr(cx, cy)
                    chemin.moveTo(tx, ty)
                    commence = True
                    dessine = True
                    cmd = "L" if cmd == "M" else "l"
                elif cmd in "Ll":
                    px, py = float(tokens[i]), float(tokens[i + 1])
                    i += 2
                    if cmd == "l":
                        px, py = px + cx, py + cy
                    cx, cy = px, py
                    tx, ty = tr(cx, cy)
                    chemin.lineTo(tx, ty)
                    dessine = True
                elif cmd in "Cc":
                    x1, y1 = float(tokens[i]), float(tokens[i + 1])
                    x2, y2 = float(tokens[i + 2]), float(tokens[i + 3])
                    px, py = float(tokens[i + 4]), float(tokens[i + 5])
                    i += 6
                    if cmd == "c":
                        x1, y1 = x1 + cx, y1 + cy
                        x2, y2 = x2 + cx, y2 + cy
                        px, py = px + cx, py + cy
                    cx, cy = px, py
                    a = tr(x1, y1)
                    b = tr(x2, y2)
                    c = tr(cx, cy)
                    chemin.curveTo(a[0], a[1], b[0], b[1], c[0], c[1])
                    dessine = True
                else:
                    i += 1
            except (IndexError, ValueError):
                break
        if commence:
            canvas.saveState()
            canvas.setStrokeColor(couleur)
            canvas.setLineWidth(1.5)
            canvas.setLineCap(1)
            canvas.setLineJoin(1)
            canvas.drawPath(chemin, stroke=1, fill=0)
            canvas.restoreState()
    return dessine


def _texte_droite(canvas, texte, x_droite, y, font, taille, couleur):
    canvas.setFont(font, taille)
    canvas.setFillColor(couleur)
    canvas.drawRightString(x_droite, y, texte)


def generer_pdf_fiche(document, medecin_nom, champs_valides, cabinet=None,
                      signature=None, medecin=None) -> bytes:
    """Construit le PDF (bytes) de la fiche clinique validée.

    ``medecin`` (optionnel) : dict {nom, specialite, telephone} issu de la
    table users/cabinets ; à défaut, les coordonnées du cabinet servent de repli.
    """
    cabinet = cabinet or {}
    medecin = medecin or {}
    fontes = _enregistrer_fontes()
    regular, bold = fontes["regular"], fontes["bold"]

    buffer = io.BytesIO()
    largeur, hauteur = A4
    marge = 16 * mm
    haut_reserve = 44 * mm
    bas_reserve = 42 * mm

    patient = document.patient
    code = document.code or f"DOC-{document.id}"
    emis_le = datetime.now().strftime("%d/%m/%Y à %H:%M")
    valide_le = ""
    if document.validated_at:
        try:
            valide_le = document.validated_at.strftime("%d/%m/%Y")
        except Exception:
            valide_le = ""
    nom_cabinet = _affichable(cabinet.get("nom") or "Cabinet Médical MedDoc")
    adresse_cabinet = _affichable(cabinet.get("adresse") or "12, Avenue Hassan II, Casablanca, Maroc")
    tel_cabinet = _affichable(cabinet.get("telephone") or "+212 5 22 00 00 00")
    specialite = _affichable(medecin.get("specialite") or "Médecin")
    tel_medecin = _affichable(medecin.get("telephone") or tel_cabinet)
    medecin = _affichable(medecin_nom or "Médecin validateur")

    def dessiner_entete_pied(canvas, _doc):
        canvas.saveState()
        # ----- En-tête gauche : marque + cabinet
        x = marge
        y_mark = hauteur - 26 * mm
        canvas.setFillColor(EMERALD)
        canvas.roundRect(x, y_mark, 11 * mm, 11 * mm, 2.5 * mm, stroke=0, fill=1)
        canvas.setStrokeColor(colors.white)
        canvas.setLineWidth(2.4)
        cx, cy = x + 5.5 * mm, y_mark + 5.5 * mm
        canvas.line(cx - 2.6 * mm, cy, cx + 2.6 * mm, cy)
        canvas.line(cx, cy - 2.6 * mm, cx, cy + 2.6 * mm)
        canvas.setFillColor(NAVY)
        canvas.setFont(bold, 16)
        canvas.drawString(x + 14 * mm, y_mark + 6.2 * mm, "MedDoc AI")
        canvas.setFillColor(MUTED)
        canvas.setFont(regular, 8.5)
        canvas.drawString(x + 14 * mm, y_mark + 2.1 * mm, "Fiche clinique validée")
        canvas.setFillColor(NAVY)
        canvas.setFont(bold, 10)
        canvas.drawString(x, y_mark - 5.5 * mm, nom_cabinet)
        canvas.setFillColor(MUTED)
        canvas.setFont(regular, 8.3)
        canvas.drawString(x, y_mark - 9.8 * mm, adresse_cabinet)
        canvas.drawString(x, y_mark - 13.6 * mm, f"Tél : {tel_cabinet}")

        # ----- En-tête droite : médecin + coordonnées
        x_droite = largeur - marge
        y = y_mark + 7.6 * mm
        _texte_droite(canvas, medecin, x_droite, y, bold, 13, NAVY)
        y -= 5.0 * mm
        _texte_droite(canvas, specialite, x_droite, y, regular, 8.6, EMERALD)
        y -= 4.4 * mm
        _texte_droite(canvas, f"Tél : {tel_medecin}", x_droite, y, regular, 8.6, MUTED)
        y -= 4.4 * mm
        _texte_droite(canvas, nom_cabinet, x_droite, y, bold, 8.8, NAVY)
        y -= 4.2 * mm
        _texte_droite(canvas, adresse_cabinet, x_droite, y, regular, 8.2, MUTED)

        # ----- Filet de séparation
        y_filet = hauteur - 37 * mm
        canvas.setStrokeColor(NAVY)
        canvas.setLineWidth(1.1)
        canvas.line(marge, y_filet, largeur - marge, y_filet)
        canvas.setStrokeColor(colors.HexColor("#1AA384"))
        canvas.setLineWidth(2.2)
        canvas.line(marge, y_filet - 1.1 * mm, marge + 34 * mm, y_filet - 1.1 * mm)

        # ----- Pied de page : mentions + paraphe
        y_pied = 38 * mm
        canvas.setStrokeColor(BORDER)
        canvas.setLineWidth(0.8)
        canvas.line(marge, y_pied, largeur - marge, y_pied)

        canvas.setFont(bold, 8.2)
        canvas.setFillColor(NAVY)
        canvas.drawString(marge, y_pied - 5.5 * mm, f"Document {code} — {_affichable(document.type_document or document.categorie)}")
        canvas.setFont(regular, 7.6)
        canvas.setFillColor(MUTED)
        ligne2 = f"Validé par {medecin}" + (f" le {valide_le}" if valide_le else "") + f" • Édité le {emis_le}"
        canvas.drawString(marge, y_pied - 10 * mm, ligne2)
        canvas.drawString(marge, y_pied - 14 * mm,
                          "Fiche confidentielle — données de santé, à conserver selon la réglementation en vigueur.")

        # Paraphe / signature (bas droite)
        x_sig_d = largeur - marge
        x_sig_g = x_sig_d - 52 * mm
        _texte_droite(canvas, "Signature et paraphe", x_sig_d, y_pied - 5.5 * mm, regular, 7.8, MUTED)
        trace = _dessiner_paraphe(canvas, signature, x_sig_g + 4 * mm, y_pied - 24 * mm, 44 * mm, 15 * mm)
        if not trace:
            canvas.setFont(regular, 8)
            canvas.setFillColor(MUTED)
            canvas.drawCentredString((x_sig_g + x_sig_d) / 2, y_pied - 17 * mm, "(paraphe non fourni)")
        canvas.setStrokeColor(NAVY)
        canvas.setLineWidth(0.8)
        canvas.line(x_sig_g, y_pied - 25.5 * mm, x_sig_d, y_pied - 25.5 * mm)
        canvas.setFont(bold, 8.4)
        canvas.setFillColor(NAVY)
        canvas.drawCentredString((x_sig_g + x_sig_d) / 2, y_pied - 29.5 * mm, medecin)
        canvas.setFont(regular, 7.4)
        canvas.setFillColor(MUTED)
        canvas.drawCentredString((x_sig_g + x_sig_d) / 2, y_pied - 33.2 * mm, specialite)

        # Numéro de page
        canvas.setFont(regular, 7.4)
        canvas.setFillColor(MUTED)
        canvas.drawCentredString(largeur / 2, 10 * mm, f"Page {canvas.getPageNumber()}")
        canvas.restoreState()

    doc = SimpleDocTemplate(
        buffer, pagesize=A4, leftMargin=marge, rightMargin=marge,
        topMargin=haut_reserve, bottomMargin=bas_reserve,
        title=f"Fiche clinique {code}", author=medecin,
        subject="Fiche clinique validée — MedDoc AI",
    )

    st_titre = ParagraphStyle("titre", fontName=bold, fontSize=17, leading=21, textColor=NAVY)
    st_sous = ParagraphStyle("sous", fontName=regular, fontSize=9, leading=12.5, textColor=MUTED)
    st_section = ParagraphStyle("section", fontName=bold, fontSize=10.5, leading=13, textColor=EMERALD)
    st_lab = ParagraphStyle("lab", fontName=regular, fontSize=8.3, leading=10.5, textColor=MUTED)
    st_val = ParagraphStyle("val", fontName=bold, fontSize=9.4, leading=12, textColor=NAVY)
    st_th = ParagraphStyle("th", fontName=bold, fontSize=9.2, leading=11.5, textColor=colors.white)
    st_td_lab = ParagraphStyle("tdlab", fontName=bold, fontSize=9.2, leading=12, textColor=NAVY)
    st_td_val = ParagraphStyle("tdval", fontName=regular, fontSize=9.4, leading=12.5, textColor=colors.HexColor("#1E293B"))
    st_note = ParagraphStyle("note", fontName=regular, fontSize=7.8, leading=10.5, textColor=MUTED)

    story = []
    story.append(Paragraph("FICHE CLINIQUE", st_titre))
    infos_doc = " • ".join(
        str(v) for v in [
            _affichable(document.type_document or document.categorie or ""),
            _affichable(document.service or ""),
            _affichable(f"Date du document : {document.date_document}") if document.date_document else "",
        ] if v
    )
    story.append(Spacer(1, 1.6 * mm))
    story.append(Paragraph(_p(infos_doc), st_sous))
    story.append(Spacer(1, 5 * mm))

    # ----- Bloc patient
    if patient is not None:
        nom_patient = f"{patient.prenom or ''} {patient.nom or ''}".strip()
        lignes_patient = [
            [Paragraph("PATIENT", st_section), "", "", ""],
            [Paragraph("Nom et prénom", st_lab), Paragraph(_p(nom_patient or "—"), st_val),
             Paragraph("N° de dossier", st_lab), Paragraph(_p(patient.num_dossier or "—"), st_val)],
            [Paragraph("CIN", st_lab), Paragraph(_p(patient.cin or "—"), st_val),
             Paragraph("Date de naissance", st_lab), Paragraph(_p(patient.date_naissance or "—"), st_val)],
            [Paragraph("Téléphone", st_lab), Paragraph(_p(patient.telephone or "—"), st_val),
             Paragraph("Couverture", st_lab), Paragraph(_p(patient.couverture or "—"), st_val)],
        ]
        largeur_table = largeur - 2 * marge
        t_patient = Table(lignes_patient, colWidths=[27 * mm, 60 * mm, 32 * mm, largeur_table - 119 * mm])
        t_patient.setStyle(TableStyle([
            ("SPAN", (0, 0), (-1, 0)),
            ("BACKGROUND", (0, 0), (-1, 0), SOFT),
            ("BACKGROUND", (0, 1), (-1, -1), ICE),
            ("BOX", (0, 0), (-1, -1), 0.8, BORDER),
            ("LINEBELOW", (0, 0), (-1, 0), 0.6, BORDER),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("TOPPADDING", (0, 0), (-1, -1), 5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
            ("LEFTPADDING", (0, 0), (-1, -1), 7),
            ("RIGHTPADDING", (0, 0), (-1, -1), 7),
        ]))
        story.append(t_patient)
        story.append(Spacer(1, 6 * mm))

    # ----- Champs remplis et validés uniquement
    story.append(Paragraph("Champs cliniques renseignés et validés", st_section))
    story.append(Spacer(1, 2.6 * mm))
    lignes = [[Paragraph("Champ", st_th), Paragraph("Valeur validée", st_th)]]
    for champ in champs_valides:
        valeur = str(champ.valeur_validee or "").strip()
        if champ.unite and champ.unite.strip() and champ.unite.strip().lower() not in valeur.lower():
            valeur = f"{valeur} {champ.unite.strip()}"
        lignes.append([Paragraph(_p(champ.libelle or champ.nom_champ or ""), st_td_lab),
                       Paragraph(_p(valeur), st_td_val)])
    if len(lignes) == 1:
        lignes.append([Paragraph("—", st_td_val), Paragraph("Aucun champ validé", st_td_val)])
    largeur_table = largeur - 2 * marge
    col_champ = 62 * mm
    t_champs = Table(lignes, colWidths=[col_champ, largeur_table - col_champ], repeatRows=1)
    style_champs = [
        ("BACKGROUND", (0, 0), (-1, 0), NAVY),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("GRID", (0, 0), (-1, -1), 0.5, BORDER),
        ("BOX", (0, 0), (-1, -1), 0.8, colors.HexColor("#C7D5CE")),
        ("TOPPADDING", (0, 0), (-1, -1), 6.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6.5),
        ("LEFTPADDING", (0, 0), (-1, -1), 8),
        ("RIGHTPADDING", (0, 0), (-1, -1), 8),
    ]
    for idx in range(1, len(lignes)):
        if idx % 2 == 0:
            style_champs.append(("BACKGROUND", (0, idx), (-1, idx), ICE))
    t_champs.setStyle(TableStyle(style_champs))
    story.append(t_champs)
    story.append(Spacer(1, 6 * mm))
    story.append(Paragraph(
        "Fiche établie exclusivement à partir des champs relus, corrigés et paraphés par le professionnel de santé. "
        "Les valeurs validées font foi ; toute valeur erronée de l'IA a été barrée et corrigée avant validation. "
        "Document médical confidentiel.",
        st_note,
    ))

    doc.build(story, onFirstPage=dessiner_entete_pied, onLaterPages=dessiner_entete_pied)
    return buffer.getvalue()
