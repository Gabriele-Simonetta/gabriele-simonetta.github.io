"""Rende interrogabili gli schemi PDF dei nodi.

Aggiunge in coda al PDF (aggiornamento incrementale: i byte del disegno
originale restano intatti) dei pulsanti trasparenti, senza bordo ne'
riempimento, sopra i componenti del disegno. Al clic si apre un riquadro
con il dato della verifica nodi (app.alert, supportato da Acrobat/Reader e
dal visualizzatore PDF di Chrome/Edge). Al passaggio del mouse compare anche
il suggerimento (/TU) con lo stesso testo.

Le aree sono fissate in strumenti/aree_nodi.json, in punti PDF misurati
dall'angolo in basso a sinistra della pagina. Per aggiornare un disegno basta
sostituire il PDF con uno nuovo con lo stesso nome e la stessa impaginazione:
le aree restano dove sono. Il PDF ricorda (nel modulo /AcroForm) la lunghezza
del disegno originale e un'impronta delle aree: se le aree cambiano, i vecchi
pulsanti vengono tolti e rifatti; se il PDF e' nuovo, i pulsanti vengono aggiunti.

Uso (da cbpc/T-T):
      python3 strumenti/pdf_interattivi.py --tutti         -> tutti i nodi, solo dove serve
      python3 strumenti/pdf_interattivi.py 413 [altri]     -> solo i nodi indicati
      python3 strumenti/pdf_interattivi.py 413 --prova     -> prova_413.pdf con aree rosse visibili
La GitHub Action .github/workflows/pdf-interattivi.yml lancia --tutti a ogni
modifica degli schemi o di aree_nodi.json.
"""
import hashlib
import io
import json
import sys
from pathlib import Path

from pypdf import PdfReader, PdfWriter
from pypdf.generic import (ArrayObject, BooleanObject, DecodedStreamObject,
                           DictionaryObject, FloatObject, NameObject,
                           NumberObject, TextStringObject)

BASE = Path(__file__).resolve().parent.parent


def js_str(s):
    return json.dumps(s, ensure_ascii=True)  # stringa JS con escape \uXXXX


def appearance(writer, w, h, prova):
    s = DecodedStreamObject()
    s.set_data(b"1 0 0 RG 1 w 0.5 0.5 %.2f %.2f re S" % (w - 1, h - 1) if prova else b"")
    s.update({NameObject("/Type"): NameObject("/XObject"),
              NameObject("/Subtype"): NameObject("/Form"),
              NameObject("/BBox"): ArrayObject([FloatObject(0), FloatObject(0), FloatObject(w), FloatObject(h)])})
    return writer._add_object(s)


DIVERSI = []  # PDF con impaginazione diversa da quella su cui sono misurate le aree


def impronta(cfg):
    return hashlib.sha1(json.dumps([cfg["titolo"], cfg["dati"], cfg["aree"], cfg.get("pagina")], sort_keys=True,
                                   ensure_ascii=False).encode()).hexdigest()


def originale(src):
    """Byte del disegno senza i nostri pulsanti, e impronta delle aree presenti (o None)."""
    data = src.read_bytes()
    root = PdfReader(io.BytesIO(data)).trailer["/Root"]
    if "/AcroForm" not in root:
        return data, None
    form = root["/AcroForm"].get_object()
    if "/CBPCOriginale" not in form:
        sys.exit(f"{src.name}: ha gia' un modulo non creato da questo script, parti dal PDF originale")
    return data[:int(form["/CBPCOriginale"])], str(form.get("/CBPCAree", ""))


def rendi_interattivo(nodo, cfg, prova=False, out=None):
    src = BASE / cfg["pdf"]
    if not src.exists():
        print(f"{src.name}: PDF mancante, salto il nodo {nodo}")
        return
    data, attuale = originale(src)
    mb = PdfReader(io.BytesIO(data)).pages[0].mediabox
    dim = [round(float(mb.width), 1), round(float(mb.height), 1)]
    if cfg.get("pagina") and any(abs(a - b) > 2 for a, b in zip(dim, cfg["pagina"])):
        DIVERSI.append(f"{src.name}: pagina {dim[0]}x{dim[1]} pt, le aree sono per {cfg['pagina'][0]}x{cfg['pagina'][1]}")
    if attuale == impronta(cfg) and not prova:
        return
    writer = PdfWriter(clone_from=io.BytesIO(data)) if prova else PdfWriter(io.BytesIO(data), incremental=True)
    page = writer.pages[0]
    # le aree sono relative all'angolo in basso a sinistra della pagina visibile
    ox, oy = float(page.mediabox.left), float(page.mediabox.bottom)
    annots = page.get("/Annots")
    annots = annots.get_object() if annots is not None else ArrayObject()
    fields = ArrayObject()
    for i, area in enumerate(cfg["aree"]):
        x1, y1, x2, y2 = area["rect"]
        x1, x2, y1, y2 = x1 + ox, x2 + ox, y1 + oy, y2 + oy
        testo = cfg["dati"][area["dato"]] or "Dato mancante"
        js = "app.alert({cMsg: %s, cTitle: %s, nIcon: 3});" % (js_str(testo), js_str(cfg["titolo"]))
        action = DictionaryObject({NameObject("/S"): NameObject("/JavaScript"),
                                   NameObject("/JS"): TextStringObject(js)})
        ap = DictionaryObject({NameObject("/N"): appearance(writer, x2 - x1, y2 - y1, prova)})
        w = DictionaryObject({
            NameObject("/Type"): NameObject("/Annot"),
            NameObject("/Subtype"): NameObject("/Widget"),
            NameObject("/FT"): NameObject("/Btn"),
            NameObject("/Ff"): NumberObject(65536),  # pulsante
            NameObject("/T"): TextStringObject(f"nodo{nodo}_{area['dato']}_{i + 1}"),
            NameObject("/TU"): TextStringObject(testo.replace("\n", " - ")),
            NameObject("/Rect"): ArrayObject([FloatObject(v) for v in (x1, y1, x2, y2)]),
            NameObject("/F"): NumberObject(4),  # stampabile; il pulsante non disegna nulla
            NameObject("/H"): NameObject("/N"),
            NameObject("/MK"): DictionaryObject(),
            NameObject("/AP"): ap,
            NameObject("/A"): action,
            NameObject("/P"): page.indirect_reference,
        })
        ref = writer._add_object(w)
        annots.append(ref)
        fields.append(ref)
    page[NameObject("/Annots")] = annots
    writer._root_object[NameObject("/AcroForm")] = writer._add_object(DictionaryObject({
        NameObject("/Fields"): fields,
        NameObject("/NeedAppearances"): BooleanObject(False),
        NameObject("/CBPCOriginale"): NumberObject(len(data)),
        NameObject("/CBPCAree"): TextStringObject(impronta(cfg)),
    }))
    dest = out or src
    with open(dest, "wb") as f:
        writer.write(f)
    print(f"{dest}: {len(cfg['aree'])} aree")


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    prova = "--prova" in sys.argv
    cfg = json.loads((BASE / "strumenti/aree_nodi.json").read_text(encoding="utf-8"))["nodi"]
    if "--tutti" in sys.argv:
        args = list(cfg)
    for n in args:
        out = None
        if prova:
            out = Path.cwd() / f"prova_{n}.pdf"
        rendi_interattivo(n, cfg[n], prova, out)
    if DIVERSI:
        print("ATTENZIONE: impaginazione diversa, controlla le aree di:\n  " + "\n  ".join(DIVERSI))
        sys.exit(1)
