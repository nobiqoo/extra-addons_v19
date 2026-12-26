"""Extrae las fotos e ilustraciones incrustadas en un PDF de referencia (portadas, imágenes decorativas).

No rasteriza páginas (Odoo.sh no garantiza poppler): toma las imágenes que el PDF trae dentro, que es donde están
las fotos de portada y las ilustraciones de un diseño.
"""
import io
import logging

from PIL import Image

from odoo.tools.pdf import PdfReader

_logger = logging.getLogger(__name__)

MIN_W, MIN_H = 240, 160
MAX_ASPECT = 4.0  # descarta logos y franjas


def _name(obj, key):
    val = obj.get(key)
    if isinstance(val, list):
        val = val[0] if val else None
    return str(val) if val is not None else ""


def _decode(xobj):
    """Devuelve una imagen PIL o None si el formato no se puede leer."""
    filt = _name(xobj, "/Filter")
    try:
        if filt == "/DCTDecode":
            raw = getattr(xobj, "_data", None) or xobj.get_data()
            return Image.open(io.BytesIO(raw))
        if filt == "/JPXDecode":
            return Image.open(io.BytesIO(getattr(xobj, "_data", b"")))
        w, h = int(xobj["/Width"]), int(xobj["/Height"])
        bits = int(xobj.get("/BitsPerComponent", 8))
        cs = xobj.get("/ColorSpace")
        cs = cs.get_object() if hasattr(cs, "get_object") else cs
        cs = str(cs[0] if isinstance(cs, list) else cs)
        mode = {"/DeviceRGB": "RGB", "/DeviceGray": "L", "/DeviceCMYK": "CMYK"}.get(cs)
        if bits != 8 or not mode:
            return None
        data = xobj.get_data()
        return Image.frombytes(mode, (w, h), data)
    except Exception as e:  # noqa: BLE001 - un PDF raro no debe impedir el análisis
        _logger.debug("Ofertas IA: imagen del PDF no legible: %s", e)
        return None


def _walk(resources, page_no, out, seen, depth=0):
    if not resources or depth > 4:
        return
    resources = resources.get_object() if hasattr(resources, "get_object") else resources
    if not hasattr(resources, "get"):
        return
    # los fondos (background-image) quedan como patrones con su propia imagen adentro
    patterns = resources.get("/Pattern")
    patterns = patterns.get_object() if hasattr(patterns, "get_object") else patterns
    for name in list(patterns.keys()) if hasattr(patterns, "keys") else []:
        pat = patterns[name]
        pat = pat.get_object() if hasattr(pat, "get_object") else pat
        if hasattr(pat, "get"):
            _walk(pat.get("/Resources"), page_no, out, seen, depth + 1)
    xobjects = resources.get("/XObject")
    if not xobjects:
        return
    xobjects = xobjects.get_object() if hasattr(xobjects, "get_object") else xobjects
    for name in list(xobjects.keys()):
        xobj = xobjects[name]
        xobj = xobj.get_object() if hasattr(xobj, "get_object") else xobj
        subtype = _name(xobj, "/Subtype")
        if subtype == "/Form":
            _walk(xobj.get("/Resources"), page_no, out, seen, depth + 1)
            continue
        if subtype != "/Image":
            continue
        try:
            w, h = int(xobj["/Width"]), int(xobj["/Height"])
        except (KeyError, TypeError, ValueError):
            continue
        if w < MIN_W or h < MIN_H or max(w / h, h / w) > MAX_ASPECT:
            continue
        sig = (w, h, len(getattr(xobj, "_data", b"") or b""))
        if sig in seen:
            continue
        seen.add(sig)
        img = _decode(xobj)
        if img is None:
            continue
        if img.mode not in ("RGB", "L"):
            img = img.convert("RGB")
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=88)
        out.append({"page": page_no, "width": w, "height": h, "data": buf.getvalue()})


def extract_images(pdf_bytes, limit=12):
    """Imágenes grandes del PDF, de la más grande a la más pequeña: [{page, width, height, data (JPEG)}]."""
    out, seen = [], set()
    try:
        reader = PdfReader(io.BytesIO(pdf_bytes), strict=False)
        for no, page in enumerate(reader.pages, 1):
            _walk(page.get("/Resources"), no, out, seen)
            if len(out) >= limit * 3:
                break
    except Exception as e:  # noqa: BLE001
        _logger.warning("Ofertas IA: no se pudieron leer las imágenes del PDF: %s", e)
    out.sort(key=lambda x: x["width"] * x["height"], reverse=True)
    return out[:limit]
