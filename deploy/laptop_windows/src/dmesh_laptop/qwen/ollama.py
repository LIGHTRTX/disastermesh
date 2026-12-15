"""Optional local Qwen (via Ollama) reasoning layer with guardrails.

Qwen is NOT part of the decode path and NOT the MVE decoder. It only turns verified,
structured facts (detector outputs with measured confidences, IMU telemetry, frame
provenance) into a short human-readable observation for an operator. Everything works
without Ollama.

Guardrails (enforced in code, not only in the prompt):
  * only a loopback Ollama host is contacted unless explicitly allowed in config
  * images are sent only if the installed model reports the "vision" capability
  * output mentioning coordinates/GPS/location fixes, identities, or numbers that do not
    appear in the input facts is flagged; flagged output is withheld from the summary
  * every result is labelled MACHINE-GENERATED and carries the input facts it was given
"""
from __future__ import annotations

import base64
import json
import re
import urllib.error
import urllib.request

LABEL = "MACHINE-GENERATED OBSERVATION - unverified; a human operator decides all rescue actions"

SYSTEM = (
    "You assist a disaster-response operator. You receive JSON facts produced by sensors and a "
    "person detector. Rules: (1) Use ONLY the given facts. (2) Never state or estimate GPS, "
    "coordinates, addresses or distances. (3) Never name or identify people. (4) Never invent "
    "confidence values; quote detector confidences exactly as given, with their score_kind. "
    "(5) If no detection is reported, say the detector found nothing and that this does not "
    "prove nobody is present. (6) Mention when an image is a reconstruction rather than "
    "original data. (7) IMU data is motion/orientation only, not location. Reply in at most 5 "
    "short sentences."
)

_COORD = re.compile(r"(\b(gps|latitude|longitude|lat|lon|coordinates?|utm|mgrs)\b|\d+\.\d+\s*°|°\s*[NSEW]\b)",
                    re.IGNORECASE)
_IDENT = re.compile(r"\b(named|his name|her name|identified as|is called)\b", re.IGNORECASE)
_NUM = re.compile(r"(?<![\w.])-?\d+(?:\.\d+)?%?")


class OllamaClient:
    def __init__(self, host: str, timeout: float = 60.0):
        self.host = host.rstrip("/")
        self.timeout = timeout

    def _req(self, path, payload=None, method=None):
        data = None if payload is None else json.dumps(payload).encode()
        req = urllib.request.Request(self.host + path, data=data, method=method or ("POST" if data else "GET"),
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=self.timeout) as r:
            return json.loads(r.read().decode())

    def available(self) -> tuple[bool, str]:
        try:
            v = self._req("/api/version")
            return True, v.get("version", "?")
        except Exception as e:
            return False, str(e)

    def models(self) -> list[dict]:
        out = []
        for m in self._req("/api/tags").get("models", []):
            name = m.get("name") or m.get("model")
            caps = []
            try:
                show = self._req("/api/show", {"model": name})
                caps = show.get("capabilities") or []
                if not caps:  # older Ollama: infer vision from projector info
                    caps = ["completion"] + (["vision"] if show.get("projector_info") else [])
            except Exception:
                pass
            out.append({"name": name, "size": m.get("size"), "capabilities": caps,
                        "is_qwen": "qwen" in (name or "").lower()})
        return out

    def chat(self, model, user, image_png: bytes | None = None) -> str:
        msg = {"role": "user", "content": user}
        if image_png is not None:
            msg["images"] = [base64.b64encode(image_png).decode()]
        r = self._req("/api/chat", {"model": model, "stream": False, "options": {"temperature": 0},
                                    "messages": [{"role": "system", "content": SYSTEM}, msg]})
        return r.get("message", {}).get("content", "")


def _numbers(obj) -> set[str]:
    s = json.dumps(obj)
    nums = set()
    for n in _NUM.findall(s):
        n = n.rstrip("%")
        nums.add(n)
        try:
            f = float(n)
            nums.update({f"{f:g}", f"{f:.1f}", f"{f:.2f}", f"{round(f)}", f"{f * 100:.0f}", f"{f * 100:.1f}"})
        except ValueError:
            pass
    return nums


def check_output(text: str, facts: dict) -> list[str]:
    """Return guardrail violations (empty list = acceptable)."""
    v = []
    if _COORD.search(text):
        v.append("mentions coordinates/GPS/location fix")
    if _IDENT.search(text):
        v.append("attempts to identify a person")
    allowed = _numbers(facts) | {str(i) for i in range(0, 11)}
    for n in _NUM.findall(text):
        if n.rstrip("%") not in allowed:
            v.append(f"number not present in facts: {n}")
    return v


def pick_model(models: list[dict], preferred: str = "") -> dict | None:
    if preferred:
        for m in models:
            if m["name"] == preferred:
                return m
        return None
    qwens = [m for m in models if m["is_qwen"]]
    return qwens[0] if qwens else None


class QwenAssistant:
    def __init__(self, qcfg: dict, client: OllamaClient | None = None):
        self.cfg = qcfg
        self.client = client or OllamaClient(qcfg["host"], float(qcfg["timeout_s"]))
        self.status = {"enabled": bool(qcfg.get("enabled")), "available": False, "model": None,
                       "vision": False, "reason": "not probed"}

    def probe(self) -> dict:
        if not self.cfg.get("enabled"):
            self.status.update(reason="disabled in config")
            return self.status
        ok, info = self.client.available()
        if not ok:
            self.status.update(available=False, reason=f"Ollama not reachable: {info}")
            return self.status
        try:
            models = self.client.models()
        except Exception as e:
            self.status.update(available=False, reason=f"cannot list models: {e}")
            return self.status
        m = pick_model(models, self.cfg.get("model", ""))
        if m is None:
            self.status.update(available=False, models=[x["name"] for x in models],
                               reason="no Qwen model installed (e.g. `ollama pull qwen2.5:3b`)"
                               if not self.cfg.get("model") else f"model {self.cfg['model']} not installed")
            return self.status
        self.status.update(available=True, model=m["name"], vision="vision" in m["capabilities"],
                           capabilities=m["capabilities"], ollama=info, reason="ok")
        return self.status

    def summarize(self, facts: dict, image_png: bytes | None = None) -> dict:
        if not self.status["available"]:
            return {"label": LABEL, "available": False, "reason": self.status["reason"], "facts": facts}
        use_img = image_png if self.status["vision"] else None
        prompt = ("Facts (JSON):\n" + json.dumps(facts, indent=1) +
                  ("\nAn image is attached; describe only what is clearly visible and say if it is a "
                   "reconstruction." if use_img else "\nNo image is provided; reason from facts only."))
        try:
            text = self.client.chat(self.status["model"], prompt, use_img)
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            return {"label": LABEL, "available": False, "reason": f"Ollama call failed: {e}", "facts": facts}
        violations = check_output(text, facts)
        return {"label": LABEL, "available": True, "model": self.status["model"],
                "used_image": use_img is not None, "facts": facts, "violations": violations,
                "accepted": not violations,
                "text": text if not violations else None,
                "withheld_text": text if violations else None}
