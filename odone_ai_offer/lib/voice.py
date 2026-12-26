"""Voz en el servidor: transcripción (audio → texto) y lectura en voz alta (texto → audio).

Sirve en cualquier navegador (Firefox y Safari no traen reconocimiento de voz) y da una voz más natural que la
del sistema operativo. Proveedores: OpenAI (gpt-4o-transcribe / gpt-4o-mini-tts) o Gemini (audio nativo).
Si no hay proveedor configurado, el estudio usa la voz del navegador (Chrome o Edge).
"""
import base64
import io
import logging
import struct

import requests

from .ai_client import AIError

_logger = logging.getLogger(__name__)

DEFAULTS = {
    "openai": {"stt": "gpt-4o-transcribe", "tts": "gpt-4o-mini-tts", "voice": "coral"},
    "gemini": {"stt": "gemini-2.5-flash", "tts": "gemini-2.5-flash-preview-tts", "voice": "Kore"},
}
TTS_INSTRUCTIONS = ("Habla en español de Colombia, con tono profesional, cálido y claro, a ritmo natural. "
                    "Lee las cifras en pesos como un asesor comercial.")
MAX_AUDIO_BYTES = 20 * 1024 * 1024


def config(env):
    icp = env["ir.config_parameter"].sudo()
    provider = icp.get_param("odone_ai_offer.voice_provider") or "browser"
    key = icp.get_param("odone_ai_offer.voice_api_key")
    if not key and provider == icp.get_param("odone_ai_offer.provider", "anthropic"):
        key = icp.get_param("odone_ai_offer.api_key")
    defaults = DEFAULTS.get(provider, {})
    return {
        "provider": provider if provider in DEFAULTS and key else "browser",
        "key": key,
        "stt_model": icp.get_param("odone_ai_offer.voice_stt_model") or defaults.get("stt"),
        "tts_model": icp.get_param("odone_ai_offer.voice_tts_model") or defaults.get("tts"),
        "voice": icp.get_param("odone_ai_offer.voice_name") or defaults.get("voice"),
        "tts": icp.get_param("odone_ai_offer.voice_tts", "True") not in ("False", "0", ""),
        "timeout": int(icp.get_param("odone_ai_offer.voice_timeout", "60")),
    }


def _ext(mime):
    mime = (mime or "").split(";")[0]
    return {"audio/webm": "webm", "audio/ogg": "ogg", "audio/mp4": "mp4", "audio/mpeg": "mp3",
            "audio/wav": "wav", "audio/x-wav": "wav", "audio/aac": "aac"}.get(mime, "webm")


def transcribe(env, audio_b64, mime, hint=""):
    """Devuelve el texto dictado. `hint` lleva nombres propios (cliente, módulos) para que se escriban bien."""
    cfg = config(env)
    if cfg["provider"] == "browser":
        raise AIError("No hay proveedor de voz configurado (Ventas › Configuración › Agente comercial).")
    audio = base64.b64decode(audio_b64 or "")
    if not audio:
        raise AIError("No llegó audio.")
    if len(audio) > MAX_AUDIO_BYTES:
        raise AIError("El audio es demasiado largo; dicte instrucciones más cortas.")
    mime = (mime or "audio/webm").split(";")[0]
    if cfg["provider"] == "openai":
        resp = requests.post(
            "https://api.openai.com/v1/audio/transcriptions",
            headers={"Authorization": "Bearer %s" % cfg["key"]},
            files={"file": ("dictado.%s" % _ext(mime), io.BytesIO(audio), mime)},
            data={"model": cfg["stt_model"], "language": "es", "response_format": "json",
                  "prompt": ("Comercial de una firma de consultoría Odoo en Colombia dictando cambios a una propuesta. "
                             + hint)[:900]},
            timeout=cfg["timeout"],
        )
        if resp.status_code >= 400:
            raise AIError("OpenAI (voz) %s: %s" % (resp.status_code, resp.text[:500]))
        return (resp.json().get("text") or "").strip()
    resp = requests.post(
        "https://generativelanguage.googleapis.com/v1beta/models/%s:generateContent" % cfg["stt_model"],
        params={"key": cfg["key"]},
        json={"contents": [{"role": "user", "parts": [
            {"text": "Transcribe literalmente este audio en español de Colombia. Responde solo con el texto dictado, "
                     "sin comillas ni comentarios. Nombres que pueden aparecer: %s" % hint[:600]},
            {"inline_data": {"mime_type": mime, "data": audio_b64}}]}],
              "generationConfig": {"temperature": 0}},
        timeout=cfg["timeout"],
    )
    if resp.status_code >= 400:
        raise AIError("Gemini (voz) %s: %s" % (resp.status_code, resp.text[:500]))
    cands = resp.json().get("candidates") or []
    parts = cands[0].get("content", {}).get("parts", []) if cands else []
    return "".join(p.get("text", "") for p in parts).strip()


def _wav(pcm, rate=24000):
    """Envuelve audio PCM 16 bits mono (lo que devuelve Gemini) en un WAV reproducible por el navegador."""
    header = b"RIFF" + struct.pack("<I", 36 + len(pcm)) + b"WAVEfmt " + struct.pack(
        "<IHHIIHH", 16, 1, 1, rate, rate * 2, 2, 16) + b"data" + struct.pack("<I", len(pcm))
    return header + pcm


def speak(env, text):
    """Devuelve {"mime", "data" (base64)} con la respuesta en voz, o False si se usa la voz del navegador."""
    cfg = config(env)
    text = (text or "").strip()[:1500]
    if cfg["provider"] == "browser" or not cfg["tts"] or not text:
        return False
    if cfg["provider"] == "openai":
        resp = requests.post(
            "https://api.openai.com/v1/audio/speech",
            headers={"Authorization": "Bearer %s" % cfg["key"], "content-type": "application/json"},
            json={"model": cfg["tts_model"], "voice": cfg["voice"], "input": text,
                  "instructions": TTS_INSTRUCTIONS, "response_format": "mp3"},
            timeout=cfg["timeout"],
        )
        if resp.status_code >= 400:
            raise AIError("OpenAI (voz) %s: %s" % (resp.status_code, resp.text[:500]))
        return {"mime": "audio/mpeg", "data": base64.b64encode(resp.content).decode()}
    resp = requests.post(
        "https://generativelanguage.googleapis.com/v1beta/models/%s:generateContent" % cfg["tts_model"],
        params={"key": cfg["key"]},
        json={"contents": [{"role": "user", "parts": [{"text": "%s\n\n%s" % (TTS_INSTRUCTIONS, text)}]}],
              "generationConfig": {"responseModalities": ["AUDIO"], "speechConfig": {
                  "voiceConfig": {"prebuiltVoiceConfig": {"voiceName": cfg["voice"]}}}}},
        timeout=cfg["timeout"],
    )
    if resp.status_code >= 400:
        raise AIError("Gemini (voz) %s: %s" % (resp.status_code, resp.text[:500]))
    cands = resp.json().get("candidates") or []
    parts = cands[0].get("content", {}).get("parts", []) if cands else []
    inline = next((p.get("inline_data") or p.get("inlineData") for p in parts
                   if p.get("inline_data") or p.get("inlineData")), None)
    if not inline:
        raise AIError("Gemini no devolvió audio.")
    mime = inline.get("mime_type") or inline.get("mimeType") or ""
    raw = base64.b64decode(inline.get("data") or "")
    if "pcm" in mime or "L16" in mime:
        rate = 24000
        for bit in mime.split(";"):
            if bit.strip().startswith("rate="):
                rate = int(bit.strip()[5:])
        raw, mime = _wav(raw, rate), "audio/wav"
    return {"mime": mime or "audio/wav", "data": base64.b64encode(raw).decode()}
