"""FastAPI backend + static dashboard. Binds to loopback only (enforced by config)."""
from __future__ import annotations

import asyncio
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse, Response

STATIC = Path(__file__).resolve().parents[1] / "dashboard" / "static"


def create_app(pipeline) -> FastAPI:
    app = FastAPI(title="DisasterMesh receiver", docs_url="/api/docs", redoc_url=None)

    @app.get("/")
    def index():
        return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-store"})

    @app.get("/static/{name}")
    def static(name: str):
        p = (STATIC / name).resolve()
        if p.parent != STATIC.resolve() or not p.is_file():
            raise HTTPException(404)
        return FileResponse(p)

    @app.get("/api/state")
    def state():
        return JSONResponse(pipeline.state())

    @app.get("/api/health")
    def health():
        st = pipeline.state()
        return {"mode": st["mode"], "link": st["link"], "frames": len(pipeline.rx.frames),
                "invalid_packets": st["packet_stats"]["invalid"], "detector": st["detector"],
                "qwen": st["qwen"]}

    @app.get("/api/frames/{fid}/image")
    def image(fid: str):
        try:
            got = pipeline.get_image(fid)
        except ValueError:
            raise HTTPException(400, "bad frame id") from None
        if got is None:
            raise HTTPException(404, "no image for this frame (missing reference or not decoded)")
        data, mime, prov = got
        return Response(data, media_type=mime, headers={"X-Provenance": prov, "Cache-Control": "no-store"})

    @app.post("/api/frames/{fid}/qwen")
    async def qwen(fid: str):
        if pipeline.qwen is None:
            raise HTTPException(503, "Qwen integration disabled")
        try:
            key = tuple(int(x) for x in fid.split("-"))
        except ValueError:
            raise HTTPException(400, "bad frame id") from None
        rec = pipeline.rx.frames.get(key)
        if rec is None:
            raise HTTPException(404)
        det = pipeline.detections.get(key, {})
        tel = list(pipeline.rx.telemetry)[-3:]
        facts = {"frame": rec.summary(), "detector": det.get("detector"),
                 "detections": det.get("detections", []), "detector_statement": det.get("statement"),
                 "recent_imu_telemetry": tel}
        png = None
        if rec.image is not None:
            from ..pipeline import png_bytes
            png = png_bytes(rec.image)
        return await asyncio.get_running_loop().run_in_executor(None, pipeline.qwen.summarize, facts, png)

    return app
