# Copyright 2026 LanderBV8309
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     https://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Structured JSON logging, Intent-vs-Outcome auditing, and OpenTelemetry tracing.

Provides:
- ``JsonLogFormatter``: emits single-line structured JSON logs (zero ``print()``)
  with automatic PII redaction across messages and extra metadata.
- ``StructuredObservabilityPlugin`` (ADK ``BasePlugin``): wraps every agent,
  model, and tool call across the Runner to:
    1. Log explicit **Intent** before execution (``event="tool_intent"`` /
       ``"model_intent"``).
    2. Log explicit **Outcome** after execution (``event="tool_outcome"`` /
       ``"model_outcome"``) including latency, status, and error codes.
    3. Link custom OpenTelemetry spans (``opentelemetry.trace``) to the active
       distributed trace context.
"""

from __future__ import annotations

import json
import logging
import os
import sys
import time
from datetime import UTC, datetime
from typing import Any

from google.adk.agents.callback_context import CallbackContext
from google.adk.models.llm_request import LlmRequest
from google.adk.models.llm_response import LlmResponse
from google.adk.plugins.base_plugin import BasePlugin
from google.adk.tools import BaseTool, ToolContext
from opentelemetry import trace
from opentelemetry.trace import Status, StatusCode

from app.pii import get_pii_scrubber

_STANDARD_LOG_ATTRS: frozenset[str] = frozenset(
    {
        "args",
        "asctime",
        "created",
        "exc_info",
        "exc_text",
        "filename",
        "funcName",
        "levelname",
        "levelno",
        "lineno",
        "module",
        "msecs",
        "message",
        "msg",
        "name",
        "pathname",
        "process",
        "processName",
        "relativeCreated",
        "stack_info",
        "thread",
        "threadName",
        "taskName",
    }
)


class JsonLogFormatter(logging.Formatter):
    """Formats every log record as PII-scrubbed, Cloud Logging-compatible JSON."""

    def format(self, record: logging.LogRecord) -> str:
        scrubber = get_pii_scrubber()
        span_ctx = trace.get_current_span().get_span_context()
        trace_id = (
            format(span_ctx.trace_id, "032x")
            if span_ctx and span_ctx.is_valid
            else None
        )
        span_id = (
            format(span_ctx.span_id, "016x")
            if span_ctx and span_ctx.is_valid
            else None
        )

        payload: dict[str, Any] = {
            "timestamp": datetime.now(UTC).isoformat(),
            "severity": record.levelname,
            "logger": record.name,
            "message": scrubber.scrub_text(record.getMessage()).text,
            "service": os.environ.get("OTEL_SERVICE_NAME", "aiin5days"),
        }
        if trace_id:
            payload["trace_id"] = trace_id
            payload["span_id"] = span_id

        for key, value in record.__dict__.items():
            if key not in _STANDARD_LOG_ATTRS and not key.startswith("_"):
                payload[key] = scrubber.scrub_object(value)

        if record.exc_info:
            payload["exception"] = scrubber.scrub_text(
                self.formatException(record.exc_info)
            ).text

        return json.dumps(payload, default=str, ensure_ascii=False)


def configure_structured_logging(level: str | None = None) -> logging.Logger:
    """Configure the ``aiin5days`` logger hierarchy with JSON output."""
    resolved_level = (level or os.environ.get("LOG_LEVEL", "INFO")).upper()
    root_app_logger = logging.getLogger("aiin5days")
    root_app_logger.setLevel(getattr(logging, resolved_level, logging.INFO))

    if not any(isinstance(h.formatter, JsonLogFormatter) for h in root_app_logger.handlers):
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(JsonLogFormatter())
        root_app_logger.addHandler(handler)
        root_app_logger.propagate = False

    return root_app_logger


logger = configure_structured_logging()
_tracer = trace.get_tracer("aiin5days.meal_planner")


def _summarize_tool_outcome(result: Any) -> dict[str, Any]:
    """Build a concise, safe outcome summary from a tool return dictionary."""
    if isinstance(result, dict):
        summary: dict[str, Any] = {
            "outcome_status": result.get("status", "ok"),
        }
        for key in (
            "error_code",
            "plan_id",
            "is_valid",
            "self_eval_score",
            "total_matches",
            "estimated_total_mxn",
            "approved",
        ):
            if key in result:
                summary[key] = result[key]
        return summary
    return {"outcome_status": "ok", "result_type": type(result).__name__}


class StructuredObservabilityPlugin(BasePlugin):
    """Runner-wide ADK plugin recording Intent vs. Outcome logs and OTel spans."""

    def __init__(self, name: str = "structured_observability") -> None:
        super().__init__(name=name)
        self._tool_starts: dict[str, tuple[float, Any]] = {}
        self._model_starts: dict[str, float] = {}

    @staticmethod
    def _tool_key(tool_name: str, tool_context: ToolContext) -> str:
        inv_id = getattr(tool_context, "invocation_id", "local")
        return f"{inv_id}:{tool_name}"

    async def before_model_callback(
        self,
        *,
        callback_context: CallbackContext,
        llm_request: LlmRequest,
    ) -> LlmResponse | None:
        agent_name = getattr(callback_context, "agent_name", "unknown")
        inv_id = getattr(callback_context, "invocation_id", "local")
        self._model_starts[f"{inv_id}:{agent_name}"] = time.monotonic()

        logger.info(
            "model_invocation_intent",
            extra={
                "event": "model_intent",
                "agent_name": agent_name,
                "model": getattr(llm_request, "model", None),
                "content_turns": len(getattr(llm_request, "contents", []) or []),
            },
        )
        return None

    async def after_model_callback(
        self,
        *,
        callback_context: CallbackContext,
        llm_response: LlmResponse,
    ) -> LlmResponse | None:
        agent_name = getattr(callback_context, "agent_name", "unknown")
        inv_id = getattr(callback_context, "invocation_id", "local")
        started = self._model_starts.pop(f"{inv_id}:{agent_name}", None)
        latency_ms = round((time.monotonic() - started) * 1000, 2) if started else None

        usage = getattr(llm_response, "usage_metadata", None)
        logger.info(
            "model_invocation_outcome",
            extra={
                "event": "model_outcome",
                "agent_name": agent_name,
                "latency_ms": latency_ms,
                "prompt_tokens": getattr(usage, "prompt_token_count", None),
                "candidate_tokens": getattr(usage, "candidates_token_count", None),
                "error_code": getattr(llm_response, "error_code", None),
            },
        )
        return None

    async def before_tool_callback(
        self,
        *,
        tool: BaseTool,
        tool_args: dict[str, Any],
        tool_context: ToolContext,
    ) -> dict[str, Any] | None:
        """Record the agent's INTENDED tool action and open an OTel span."""
        scrubber = get_pii_scrubber()
        redacted_args = scrubber.scrub_object(tool_args)
        span = _tracer.start_span(
            f"meal_planner.tool.{tool.name}",
            attributes={
                "gen_ai.tool.name": tool.name,
                "meal_planner.intent": f"execute:{tool.name}",
            },
        )
        key = self._tool_key(tool.name, tool_context)
        self._tool_starts[key] = (time.monotonic(), span)

        logger.info(
            "tool_execution_intent",
            extra={
                "event": "tool_intent",
                "intended_tool": tool.name,
                "intended_args": redacted_args,
                "agent_name": getattr(tool_context, "agent_name", "unknown"),
            },
        )
        return None

    async def after_tool_callback(
        self,
        *,
        tool: BaseTool,
        tool_args: dict[str, Any],
        tool_context: ToolContext,
        result: dict[str, Any],
    ) -> dict[str, Any] | None:
        """Record the ACTUAL outcome and close the OTel span."""
        del tool_args
        key = self._tool_key(tool.name, tool_context)
        started, span = self._tool_starts.pop(key, (None, None))
        latency_ms = round((time.monotonic() - started) * 1000, 2) if started else None
        outcome = _summarize_tool_outcome(result)

        if span is not None:
            span.set_attribute("meal_planner.outcome.status", str(outcome.get("outcome_status")))
            if latency_ms is not None:
                span.set_attribute("meal_planner.outcome.latency_ms", latency_ms)
            if outcome.get("outcome_status") == "error":
                span.set_status(Status(StatusCode.ERROR, str(outcome.get("error_code", "tool_error"))))
            else:
                span.set_status(Status(StatusCode.OK))
            span.end()

        logger.info(
            "tool_execution_outcome",
            extra={
                "event": "tool_outcome",
                "tool_name": tool.name,
                "latency_ms": latency_ms,
                **outcome,
            },
        )
        return None

    async def on_tool_error_callback(
        self,
        *,
        tool: BaseTool,
        tool_args: dict[str, Any],
        tool_context: ToolContext,
        error: Exception,
    ) -> dict[str, Any] | None:
        """Record failure outcome on exception and close the OTel span cleanly."""
        del tool_args
        key = self._tool_key(tool.name, tool_context)
        started, span = self._tool_starts.pop(key, (None, None))
        latency_ms = round((time.monotonic() - started) * 1000, 2) if started else None
        scrubbed_err = get_pii_scrubber().scrub_text(str(error)).text

        if span is not None:
            span.record_exception(error)
            span.set_status(Status(StatusCode.ERROR, scrubbed_err))
            span.end()

        logger.error(
            "tool_execution_error_outcome",
            extra={
                "event": "tool_outcome",
                "tool_name": tool.name,
                "outcome_status": "exception",
                "error_type": type(error).__name__,
                "error_message": scrubbed_err,
                "latency_ms": latency_ms,
            },
        )
        return None
