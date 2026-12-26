"""Cliente de IA multiproveedor (Anthropic / OpenAI / Gemini).

Las partes de usuario se pasan como una lista de diccionarios:
    {"type": "text", "text": "..."}
    {"type": "file", "mime": "application/pdf" | "image/png" | ..., "data": <base64 str>, "name": "x.pdf"}
Los PDF e imágenes se envían de forma nativa a los tres proveedores, de modo que el modelo
"ve" el diseño (colores, diagramación) y no solo el texto.
"""
import json
import logging
import re

import requests

_logger = logging.getLogger(__name__)

DEFAULT_MODELS = {
    "anthropic": "claude-sonnet-5-5",
    "openai": "gpt-5",
    "gemini": "gemini-2.5-pro",
}


class AIError(Exception):
    pass


def _anthropic(api_key, model, system, parts, max_tokens, timeout):
    content = []
    for p in parts:
        if p["type"] == "text":
            content.append({"type": "text", "text": p["text"]})
        elif p["mime"] == "application/pdf":
            content.append({"type": "document",
                            "source": {"type": "base64", "media_type": "application/pdf", "data": p["data"]}})
        elif p["mime"].startswith("image/"):
            content.append({"type": "image",
                            "source": {"type": "base64", "media_type": p["mime"], "data": p["data"]}})
    resp = requests.post(
        "https://api.anthropic.com/v1/messages",
        headers={"x-api-key": api_key, "anthropic-version": "2023-06-01", "content-type": "application/json"},
        json={"model": model, "max_tokens": max_tokens, "system": system,
              "messages": [{"role": "user", "content": content}]},
        timeout=timeout,
    )
    if resp.status_code >= 400:
        raise AIError("Anthropic %s: %s" % (resp.status_code, resp.text[:800]))
    data = resp.json()
    return "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")


def _openai(api_key, model, system, parts, max_tokens, timeout):
    content = []
    for p in parts:
        if p["type"] == "text":
            content.append({"type": "text", "text": p["text"]})
        elif p["mime"] == "application/pdf":
            content.append({"type": "file", "file": {
                "filename": p.get("name") or "documento.pdf",
                "file_data": "data:application/pdf;base64,%s" % p["data"]}})
        elif p["mime"].startswith("image/"):
            content.append({"type": "image_url",
                            "image_url": {"url": "data:%s;base64,%s" % (p["mime"], p["data"])}})
    resp = requests.post(
        "https://api.openai.com/v1/chat/completions",
        headers={"Authorization": "Bearer %s" % api_key, "content-type": "application/json"},
        json={"model": model, "max_completion_tokens": max_tokens,
              "response_format": {"type": "json_object"},
              "messages": [{"role": "system", "content": system}, {"role": "user", "content": content}]},
        timeout=timeout,
    )
    if resp.status_code >= 400:
        raise AIError("OpenAI %s: %s" % (resp.status_code, resp.text[:800]))
    return resp.json()["choices"][0]["message"]["content"] or ""


def _gemini(api_key, model, system, parts, max_tokens, timeout):
    gparts = []
    for p in parts:
        if p["type"] == "text":
            gparts.append({"text": p["text"]})
        else:
            gparts.append({"inline_data": {"mime_type": p["mime"], "data": p["data"]}})
    resp = requests.post(
        "https://generativelanguage.googleapis.com/v1beta/models/%s:generateContent" % model,
        params={"key": api_key},
        json={"systemInstruction": {"parts": [{"text": system}]},
              "contents": [{"role": "user", "parts": gparts}],
              "generationConfig": {"responseMimeType": "application/json", "maxOutputTokens": max_tokens}},
        timeout=timeout,
    )
    if resp.status_code >= 400:
        raise AIError("Gemini %s: %s" % (resp.status_code, resp.text[:800]))
    cands = resp.json().get("candidates") or []
    if not cands:
        raise AIError("Gemini no devolvió respuesta: %s" % resp.text[:500])
    return "".join(x.get("text", "") for x in cands[0].get("content", {}).get("parts", []))


PROVIDERS = {"anthropic": _anthropic, "openai": _openai, "gemini": _gemini}


def call_ai(env, system, parts, max_tokens=None):
    icp = env["ir.config_parameter"].sudo()
    provider = icp.get_param("odone_ai_offer.provider", "anthropic")
    api_key = icp.get_param("odone_ai_offer.api_key")
    model = icp.get_param("odone_ai_offer.model") or DEFAULT_MODELS.get(provider)
    max_tokens = max_tokens or int(icp.get_param("odone_ai_offer.max_tokens", "32000"))
    timeout = int(icp.get_param("odone_ai_offer.timeout", "600"))
    if not api_key:
        raise AIError("Configure el proveedor y la API key en Ventas > Configuración > Ofertas con IA.")
    fn = PROVIDERS.get(provider)
    if not fn:
        raise AIError("Proveedor de IA no soportado: %s" % provider)
    _logger.info("Ofertas IA: llamando %s/%s", provider, model)
    return fn(api_key, model, system, parts, max_tokens, timeout)


def parse_json(text):
    """Extrae el primer objeto JSON de la respuesta del modelo (tolera ```json ...```)."""
    if not text:
        raise AIError("La IA devolvió una respuesta vacía.")
    t = text.strip()
    t = re.sub(r"^```(?:json)?\s*", "", t)
    t = re.sub(r"\s*```$", "", t)
    try:
        return json.loads(t)
    except ValueError:
        start, end = t.find("{"), t.rfind("}")
        if start >= 0 and end > start:
            try:
                return json.loads(t[start:end + 1])
            except ValueError as e:
                raise AIError("La IA devolvió un JSON inválido: %s" % e) from e
        raise AIError("La IA no devolvió JSON.")
