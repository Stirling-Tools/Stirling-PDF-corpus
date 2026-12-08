"""Build scans-ocr-faults/: scans whose OCR text layer is wrong in one way each.

Every file is a page rendered from this repository, degraded, then OCR'd by OCRmyPDF the
way a user would get it. A text editor or search tool should trust the controls and
distrust the faults. Needs Ghostscript, ImageMagick 7, qpdf and OCRmyPDF with Tesseract's
English, French and Simplified Chinese data; Stirling-PDF's fat Docker image has them all. Run it with --network=none.

Usage: make_ocr_faults.py REPORT_PDF UDHR_DIR OUT_DIR
"""

import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from make_scans import (  # noqa: E402
    A4, Writer, g4_image, gray_jpeg, magick, ocr, place, rewrite_content, run, scanned, size_of)


def render(pdf, png, dpi):
    run("gs", "-q", "-dSAFER", "-dBATCH", "-dNOPAUSE", "-sDEVICE=pnggray", "-r%d" % dpi,
        "-dFirstPage=1", "-dLastPage=1", "-sOutputFile=" + png, pdf)
    return png


def image_pdf(png, pdf, size=A4, quality=40, rotate=0):
    wr = Writer()
    wr.page(size, b"q %.2f 0 0 %.2f 0 0 cm /Im0 Do Q\n" % size,
            {"Im0": wr.image(*size_of(png), gray_jpeg(png, quality), b"/DCTDecode")}, rotate=rotate)
    wr.save(pdf, "Scan")
    return pdf


def edit_ocr_layer(src, out, matrix):
    """Wrap every invisible-text stream in a cm, as if the layer were placed for another image."""
    def edit(pdf):
        for ref in pdf.find(lambda d: True):
            e = pdf.entry(ref)
            if "stream" in e and b"3 Tr" in pdf.data(ref):
                pdf.set_data(ref, b"q " + matrix + b" cm\n" + pdf.data(ref) + b"\nQ")
    rewrite_content(src, out, edit)


def main(report_pdf, udhr, out):
    os.makedirs(out, exist_ok=True)
    t = tempfile.mkdtemp()
    try:
        build(report_pdf, udhr, out, t)
    finally:
        shutil.rmtree(t)


def build(report_pdf, udhr, out, t):
    def T(name):
        return os.path.join(t, name)

    def O(name):
        return os.path.join(out, name + ".pdf")

    report = render(report_pdf, T("report.png"), 150)
    w, h = size_of(report)

    clean = scanned(report, T("clean.png"), 3, 0.3, dark_border=False, holes=False, noise=0.1)
    ocr(image_pdf(clean, T("clean.pdf")), O("ocr-control-clean"))

    messy = scanned(report, T("messy.png"), 12, 3.5, noise=0.35, blur=0.9)
    ocr(image_pdf(messy, T("messy.pdf"), quality=30), O("ocr-control-skewed-noisy"))

    # Boxes burnt over words, as on a page flattened after redaction, then OCR'd.
    fw, fh = w, h
    boxes = []
    for x, y, bw in [(0.30, 0.163, 0.25), (0.45, 0.197, 0.15), (0.25, 0.745, 0.35), (0.55, 0.805, 0.10)]:
        boxes += ["-draw", "rectangle %d,%d %d,%d" % (fw * x, fh * y, fw * (x + bw), fh * y + fh * 0.016)]
    magick(report, "-fill", "black", *boxes, T("boxed.png"))
    boxed = scanned(T("boxed.png"), T("boxed2.png"), 4, 0.2, dark_border=False, holes=False, noise=0.1)
    ocr(image_pdf(boxed, T("boxed.pdf")), O("ocr-fault-junk-on-redaction-boxes"))

    # Tesseract reads a sideways page's lines along the page; upside down, it reads nonsense.
    side = T("side.png")
    magick(clean, "-rotate", "90", side)
    ocr(image_pdf(side, T("side.pdf"), size=(A4[1], A4[0])), O("ocr-control-sideways-page-not-rotated"))
    upside = T("upside.png")
    magick(clean, "-rotate", "180", upside)
    ocr(image_pdf(upside, T("upside.pdf")), O("ocr-fault-upside-down-page-not-rotated"))

    # A good layer under pixels turned afterwards, as when a scan is rotated by re-rendering its image.
    ocr(image_pdf(clean, T("turn-src.pdf")), T("turn-ocr.pdf"))

    # The turned pixels letterboxed into the same portrait box, so only their direction is wrong.
    boxed_side = T("boxed-side.png")
    magick(side, "-resize", "%dx%d" % (w, h), "-background", "white", "-gravity", "center", "-extent", "%dx%d" % (w, h),
           boxed_side)

    def swap_to_side(pdf):
        sw, sh = size_of(boxed_side)
        for ref in pdf.find(lambda d: d.get("/Subtype") == "/Image"):
            pdf.entry(ref)["stream"]["dict"] = {
                "/Type": "/XObject", "/Subtype": "/Image", "/Width": sw, "/Height": sh,
                "/ColorSpace": "/DeviceGray", "/BitsPerComponent": 8, "/Filter": "/DCTDecode"}
            pdf.set_data(ref, gray_jpeg(boxed_side, 40))
    rewrite_content(T("turn-ocr.pdf"), O("ocr-fault-layer-upright-over-sideways-pixels"), swap_to_side)

    # The layer placed for a 300 dpi image over a 150 dpi one: half size, in the bottom-left quarter.
    edit_ocr_layer(O("ocr-control-clean"), O("ocr-fault-layer-at-half-scale"), b"0.5 0 0 0.5 0 0")

    # Salt-and-pepper specks that Tesseract reads as punctuation and short words.
    salty = T("salty.png")
    magick(clean, "-seed", "17", "-attenuate", "0.35", "+noise", "Impulse", salty)
    wr = Writer()
    wr.page(A4, place(A4), {"Im0": g4_image(salty)(wr)})
    wr.save(T("salty.pdf"), "Scan")
    ocr(T("salty.pdf"), O("ocr-fault-salt-and-pepper-noise"))

    # Too few pixels to read: 50 dpi and blurred, so most words come out as nonsense.
    low = T("low.png")
    magick(clean, "-resize", "33%", "-blur", "0x1.2", "-resize", "%dx%d!" % (w, h), low)
    ocr(image_pdf(low, T("low.pdf"), quality=35), O("ocr-fault-unreadable-low-resolution"))

    # A Chinese page read with the English model only.
    zh = scanned(render(os.path.join(udhr, "cmn_hans.pdf"), T("zh0.png"), 150), T("zh.png"), 6, 0.3,
                 dark_border=False, holes=False, noise=0.1)
    ocr(image_pdf(zh, T("zh.pdf")), O("ocr-fault-wrong-language-model"))
    run("ocrmypdf", "-l", "chi_sim", "--output-type", "pdf", "-O0", "--quiet", T("zh.pdf"), O("ocr-control-chinese-right-model"))
    fr = scanned(render(os.path.join(udhr, "fra.pdf"), T("fr0.png"), 150), T("fr.png"), 8, -0.4,
                 dark_border=False, holes=False, noise=0.1)
    run("ocrmypdf", "-l", "fra", "--output-type", "pdf", "-O0", "--quiet", image_pdf(fr, T("fr.pdf")),
        O("ocr-control-french-right-model"))

    # White text on black read with its boxes intact, as from a negative scan.
    neg = T("neg.png")
    magick(clean, "-negate", neg)
    ocr(image_pdf(neg, T("neg.pdf")), O("ocr-control-negative-scan"))


if __name__ == "__main__":
    main(*sys.argv[1:4])
