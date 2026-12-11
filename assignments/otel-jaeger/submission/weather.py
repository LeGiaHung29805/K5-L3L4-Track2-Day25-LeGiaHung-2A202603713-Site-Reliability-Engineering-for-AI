import time
from typing import Literal

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from telemetry import record_http_status, server_span

app = FastAPI()


class WeatherRequest(BaseModel):
    fault: Literal["tool_error", "tool_timeout"] | None = None


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/weather")
def weather(payload: WeatherRequest, request: Request):
    with server_span(request, "/weather") as span:
        if payload.fault == "tool_timeout":
            time.sleep(2)
        else:
            time.sleep(0.08)

        if payload.fault == "tool_error":
            record_http_status(span, 500)
            return JSONResponse({"error": "weather_unavailable"}, status_code=500)

        record_http_status(span, 200)
        return {"temperature_c": 28, "condition": "nắng"}
