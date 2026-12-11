import json
import os
import random
import time
from typing import Literal
from urllib.error import HTTPError, URLError
from urllib.request import Request as OutboundRequest, urlopen

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from opentelemetry.trace import SpanKind
from pydantic import BaseModel

from telemetry import propagator, record_http_status, server_span, tracer

app = FastAPI()
WEATHER_URL = os.environ["WEATHER_URL"]
TOOL_TIMEOUT_S = 0.6
MAX_ATTEMPTS = 3


class ChatRequest(BaseModel):
    query: str
    fault: Literal["tool_error", "tool_timeout", "llm_error"] | None = None


class MockLLMError(Exception):
    pass


@app.get("/health")
def health():
    return {"status": "ok"}


def weather_attempt(body, attempt):
    attributes = {"http.request.method": "POST", "url.full": WEATHER_URL}
    if attempt:
        attributes["http.request.resend_count"] = attempt
    with tracer.start_as_current_span("POST", kind=SpanKind.CLIENT,
                                      attributes=attributes) as span:
        headers = {"Content-Type": "application/json"}
        propagator.inject(headers)
        request = OutboundRequest(WEATHER_URL, data=body, headers=headers, method="POST")
        try:
            with urlopen(request, timeout=TOOL_TIMEOUT_S) as response:
                record_http_status(span, response.status, client=True)
                return response.status, json.load(response)
        except HTTPError as exc:
            record_http_status(span, exc.code, client=True)
            exc.close()
            return exc.code, None


def get_weather(fault):
    tool_fault = fault if fault in ("tool_error", "tool_timeout") else None
    body = json.dumps({"fault": tool_fault}).encode("utf-8")
    for attempt in range(MAX_ATTEMPTS):
        if attempt:
            ceiling = min(0.25, 0.10 * 2 ** (attempt - 1))
            time.sleep(random.uniform(0, ceiling))
        status, weather = weather_attempt(body, attempt)
        if not 500 <= status < 600:
            return weather
    return None


def generate_reply(query, weather, fault):
    with tracer.start_as_current_span(
        "chat demo-model",
        kind=SpanKind.INTERNAL,
        attributes={
            "gen_ai.operation.name": "chat",
            "gen_ai.provider.name": "mock",
            "gen_ai.request.model": "demo-model",
            "gen_ai.usage.input_tokens": len(query.split()),
        },
    ) as span:
        time.sleep(0.15)
        if fault == "llm_error":
            raise MockLLMError("Mock model failed")
        answer = f"Thời tiết mô phỏng: {weather['temperature_c']}°C, {weather['condition']}."
        span.set_attribute("gen_ai.usage.output_tokens", len(answer.split()))
        return answer


def error_response(span, status, reason):
    record_http_status(span, status)
    return JSONResponse({"error": reason}, status_code=status)


@app.post("/chat")
def chat(payload: ChatRequest, request: Request):
    with server_span(request, "/chat") as span:
        try:
            weather = get_weather(payload.fault)
        except TimeoutError:
            return error_response(span, 504, "weather_timeout")
        except URLError as exc:
            if isinstance(exc.reason, TimeoutError):
                return error_response(span, 504, "weather_timeout")
            return error_response(span, 503, "weather_unavailable")
        if weather is None:
            return error_response(span, 503, "weather_unavailable")
        try:
            answer = generate_reply(payload.query, weather, payload.fault)
        except MockLLMError:
            return error_response(span, 502, "model_failed")
        record_http_status(span, 200)
        return {"answer": answer}
