"""Rendu sans PNG, deux lectures Tesseract en parallele, JPEG gris."""
from __future__ import annotations

import io

import pymupdf
from PIL import Image

from caviardoc import concurrence
from caviardoc.documents import caviardage, ocr
from caviardoc.documents.ocr import MotOCR, PageOCR


def _page_pdf():
    doc = pymupdf.open()
    page = doc.new_page(width=200, height=100)
    page.insert_text((20, 50), "Bonjour", fontsize=20, color=(1, 0, 0))
    return doc, page


def test_rendu_identique_a_l_ancien_chemin_png():
    doc, page = _page_pdf()
    pix = page.get_pixmap(dpi=100)
    ancien = Image.open(io.BytesIO(pix.tobytes("png"))).convert("RGB")
    nouveau = caviardage._rendu(page, 100)
    assert nouveau.mode == "RGB" and nouveau.size == ancien.size
    assert nouveau.tobytes() == ancien.tobytes()


def test_jpeg_page_grise_en_niveaux_de_gris():
    image = Image.new("RGB", (400, 300), (250, 250, 250))
    image.paste((0, 0, 0), (50, 50, 200, 100))
    jpeg = Image.open(io.BytesIO(caviardage._jpeg(image, 100)))
    assert jpeg.mode == "L"
    assert jpeg.getpixel((100, 75)) == 0           # le noir reste noir


def test_jpeg_page_avec_aplat_colore_reste_rgb():
    image = Image.new("RGB", (400, 300), (250, 250, 250))
    image.paste((200, 30, 30), (0, 0, 400, 150))
    assert Image.open(io.BytesIO(caviardage._jpeg(image, 100))).mode == "RGB"


def test_jpeg_300_dpi_reduit_a_200_dpi():
    image = Image.new("RGB", (2480, 3508), (250, 250, 250))
    taille = Image.open(io.BytesIO(caviardage._jpeg(image, 300))).size
    assert abs(taille[0] - 1654) <= 1 and abs(taille[1] - 2339) <= 1


def test_jpeg_a_200_dpi_ou_moins_garde_sa_taille():
    for dpi in (200, 150):
        image = Image.new("RGB", (1654, 2339), (250, 250, 250))
        jpeg = Image.open(io.BytesIO(caviardage._jpeg(image, dpi)))
        assert jpeg.size == (1654, 2339)


def test_aplat_noir_reste_noir_apres_reduction():
    image = Image.new("RGB", (2480, 3508), (250, 250, 250))
    image.paste((0, 0, 0), (500, 500, 1500, 1000))
    jpeg = Image.open(io.BytesIO(caviardage._jpeg(image, 300)))
    assert jpeg.getpixel((round(1000 * 2 / 3), round(750 * 2 / 3))) == 0


def test_page_grise_reconstruite_en_devicegray():
    gris = Image.new("RGB", (200, 100), (240, 240, 240))
    doc, _ = _page_pdf()
    octets = caviardage._remplacer_pages(doc, {1: gris})
    sortie = pymupdf.open(stream=octets)
    xref = sortie[0].get_images()[0][0]
    assert sortie.extract_image(xref)["colorspace"] == 1


def test_ocr_page_donne_le_meme_resultat_que_deux_appels_sequentiels(
        monkeypatch):
    def faux(image, langue="fra", dpi=300, config=""):
        mot = "epars" if config else "defaut"
        page = PageOCR(largeur=10, hauteur=10, dpi=dpi)
        page.mots.append(MotOCR(mot, 0, 0, 5, 5, 95, 1, 1))
        page.texte = mot
        return page

    monkeypatch.setattr(ocr, "ocr_image", faux)
    sequentiel = faux(None)
    sequentiel_epars = faux(None, config=ocr.PSM_EPARS)
    sequentiel_epars.mots = [m for m in sequentiel_epars.mots
                             if m.confiance >= ocr.CONFIANCE_EPARS]
    ocr.completer(sequentiel, sequentiel_epars, ocr.BLOC_EPARS)

    parallele = ocr.ocr_page(None)
    assert parallele.texte == sequentiel.texte
    assert [m.texte for m in parallele.mots] == [m.texte for m in
                                                  sequentiel.mots]


def test_ocr_page_relache_le_verrou_pdf_et_le_reprend(monkeypatch):
    vus = []

    def faux(image, langue="fra", dpi=300, config=""):
        vus.append(concurrence._pdf.acquire(blocking=False))
        if vus[-1]:
            concurrence._pdf.release()
        return PageOCR()

    monkeypatch.setattr(ocr, "ocr_image", faux)
    with concurrence.pdf():
        ocr.ocr_page(None)
        assert concurrence._profondeur() == 1
    assert vus == [True, True]


def test_ocr_page_propage_l_exception_du_fil_de_travail(monkeypatch):
    class Boum(Exception):
        pass

    def faux(image, langue="fra", dpi=300, config=""):
        if config:
            raise Boum
        return PageOCR()

    monkeypatch.setattr(ocr, "ocr_image", faux)
    with concurrence.pdf():
        try:
            ocr.ocr_page(None)
        except Boum:
            pass
        else:
            raise AssertionError("l'exception aurait du remonter")
        assert concurrence._profondeur() == 1
