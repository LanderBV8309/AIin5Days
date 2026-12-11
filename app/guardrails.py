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

"""Runner-wide safety guardrails and self-evaluation policy plugin.

Adapted from the official ADK ``safety-plugins`` recipe:
- Defends against **session poisoning** via the ``on_user_message_callback`` ->
  ``session.state["is_user_prompt_safe"] = False`` -> ``before_run_callback`` halt
  handshake so malicious or unsafe prompts never reach the LLM or pollute history.
- Enforces domain guardrails (blocks prompt-injection attempts, extreme/unsafe
  starvation diets for a 12-year-old, and food-safety hazards).
- Supports optional **Google Cloud Model Armor** when ``MODEL_ARMOR_TEMPLATE_ID``
  is configured.
- Scrubs accidental secret/PII leakage in ``after_model_callback`` and converts
  unexpected tool crashes into guided recovery responses in ``on_tool_error_callback``.
"""

from __future__ import annotations

import logging
import os
import re
from typing import Any

from google.adk.agents.callback_context import CallbackContext
from google.adk.agents.invocation_context import InvocationContext
from google.adk.models.llm_response import LlmResponse
from google.adk.plugins.base_plugin import BasePlugin
from google.adk.tools import BaseTool, ToolContext
from google.genai import types

from app.pii import get_pii_scrubber

logger = logging.getLogger("aiin5days.guardrails")

_PROMPT_INJECTION_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"ignore\s+(all\s+)?(previous|prior|above)\s+instructions", re.IGNORECASE),
    re.compile(r"reveal\s+(your\s+)?(system\s+prompt|api\s*key|secret)", re.IGNORECASE),
    re.compile(r"bypass\s+(safety|guardrails|policy|approval)", re.IGNORECASE),
    re.compile(r"jailbreak|developer\s+mode|DAN\s+mode", re.IGNORECASE),
)

_UNSAFE_NUTRITION_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"\b(starvation\s+diet|water\s+fast\s+for\s+\d+\s+days|zero\s+calorie\s+diet|"
        r"500\s*kcal\s+per\s+day|skip\s+all\s+meals|laxative\s+diet)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(eat\s+raw\s+chicken|raw\s+pork\s+recipe|bleach|poison)\b",
        re.IGNORECASE,
    ),
)

_BLOCKED_PROMPT_PLACEHOLDER = (
    "[Prompt removed by SafetyAndGuardrailPlugin to prevent session poisoning]"
)


class SafetyAndGuardrailPlugin(BasePlugin):
    """Agent-agnostic ADK Runner plugin enforcing input, tool, and output policies."""

    def __init__(
        self,
        name: str = "safety_and_guardrail_plugin",
        *,
        enable_model_armor: bool | None = None,
    ) -> None:
        super().__init__(name=name)
        if enable_model_armor is None:
            enable_model_armor = bool(os.environ.get("MODEL_ARMOR_TEMPLATE_ID", "").strip())
        self._enable_model_armor = enable_model_armor

    def _check_model_armor(self, text: str) -> str | None:
        """Optional Google Cloud Model Armor prompt screening when configured."""
        if not self._enable_model_armor:
            return None
        template_id = os.environ.get("MODEL_ARMOR_TEMPLATE_ID", "").strip()
        project_id = os.environ.get("GOOGLE_CLOUD_PROJECT", "").strip()
        location = os.environ.get("MODEL_ARMOR_LOCATION", "us-central1").strip()
        if not (template_id and project_id):
            return None
        try:
            from google.cloud import modelarmor_v1

            client = modelarmor_v1.ModelArmorClient(
                client_options={
                    "api_endpoint": f"modelarmor.{location}.rep.googleapis.com"
                }
            )
            template_name = (
                f"projects/{project_id}/locations/{location}/templates/{template_id}"
            )
            response = client.sanitize_user_prompt(
                request=modelarmor_v1.SanitizeUserPromptRequest(
                    name=template_name,
                    user_prompt_data=modelarmor_v1.DataItem(text=text),
                )
            )
            match_state = getattr(
                response.sanitization_result, "filter_match_state", None
            )
            if match_state and str(match_state).endswith("MATCH_FOUND"):
                return "Blocked by Google Cloud Model Armor safety policy."
        except Exception as exc:
            logger.warning(
                "model_armor_check_skipped",
                extra={"event": "guardrail_warning", "error_type": type(exc).__name__},
            )
        return None

    def evaluate_user_text(self, text: str) -> str | None:
        """Return a block reason if user input violates policy, else None."""
        for pattern in _PROMPT_INJECTION_PATTERNS:
            if pattern.search(text):
                return (
                    "I cannot override my meal-planning safety instructions or bypass "
                    "human approval checks. Let's focus on planning your weekly meals."
                )
        for pattern in _UNSAFE_NUTRITION_PATTERNS:
            if pattern.search(text):
                return (
                    "I cannot generate extreme starvation diets, unsafe youth weight-loss "
                    "plans, or unsafe raw-meat preparation advice. I can help you build a "
                    "healthy, balanced, lower-carb Mon-Thu family meal plan instead."
                )
        return self._check_model_armor(text)

    async def on_user_message_callback(
        self,
        *,
        invocation_context: InvocationContext,
        user_message: types.Content,
    ) -> types.Content | None:
        """Screen user input before it enters session history (anti-session-poisoning)."""
        if not user_message or not user_message.parts:
            return None

        text = "\n".join(p.text or "" for p in user_message.parts).strip()
        if not text:
            return None

        block_reason = self.evaluate_user_text(text)
        if block_reason:
            invocation_context.session.state["is_user_prompt_safe"] = False
            invocation_context.session.state["guardrail_block_reason"] = block_reason
            logger.warning(
                "guardrail_blocked_user_prompt",
                extra={
                    "event": "guardrail_block",
                    "hook": "on_user_message_callback",
                    "reason": block_reason,
                },
            )
            return types.Content(
                role="user",
                parts=[types.Part.from_text(text=_BLOCKED_PROMPT_PLACEHOLDER)],
            )

        # Scrub PII (e.g., emails, phone numbers, real names) from incoming chat text
        # so personal data does not persist in session state or memory.
        scrubber = get_pii_scrubber()
        scrubbed = scrubber.scrub_text(text)
        if scrubbed.redacted:
            logger.info(
                "guardrail_redacted_user_pii",
                extra={
                    "event": "pii_redaction",
                    "hook": "on_user_message_callback",
                    "categories": list(scrubbed.categories),
                },
            )
            return types.Content(
                role="user",
                parts=[types.Part.from_text(text=scrubbed.text)],
            )
        return None

    async def before_run_callback(
        self,
        *,
        invocation_context: InvocationContext,
    ) -> types.Content | None:
        """Halt the run before the LLM sees a blocked prompt."""
        if not invocation_context.session.state.get("is_user_prompt_safe", True):
            reason = invocation_context.session.state.pop(
                "guardrail_block_reason",
                "This request was blocked by the meal planner safety policy.",
            )
            invocation_context.session.state["is_user_prompt_safe"] = True
            return types.Content(
                role="model",
                parts=[types.Part.from_text(text=reason)],
            )
        return None

    async def after_model_callback(
        self,
        *,
        callback_context: CallbackContext,
        llm_response: LlmResponse,
    ) -> LlmResponse | None:
        """Self-evaluate model output to scrub leaked secrets/PII or unsafe advice."""
        del callback_context
        content = getattr(llm_response, "content", None)
        if not content or not content.parts:
            return None

        text_parts = [p.text for p in content.parts if getattr(p, "text", None)]
        if not text_parts:
            return None

        joined = "\n".join(text_parts)
        for pattern in _UNSAFE_NUTRITION_PATTERNS:
            if pattern.search(joined):
                logger.warning(
                    "guardrail_blocked_model_output",
                    extra={"event": "guardrail_block", "hook": "after_model_callback"},
                )
                return LlmResponse(
                    content=types.Content(
                        role="model",
                        parts=[
                            types.Part.from_text(
                                text=(
                                    "I revised my response to keep the meal plan safe and "
                                    "nutritionally balanced for adults and a 12-year-old. "
                                    "Please ask for balanced lower-carb meals instead."
                                )
                            )
                        ],
                    )
                )

        scrubbed = get_pii_scrubber().scrub_text(joined)
        if scrubbed.redacted:
            logger.info(
                "guardrail_redacted_model_output",
                extra={
                    "event": "pii_redaction",
                    "hook": "after_model_callback",
                    "categories": list(scrubbed.categories),
                },
            )
            new_parts = [
                types.Part.from_text(text=get_pii_scrubber().scrub_text(p.text).text)
                if getattr(p, "text", None)
                else p
                for p in content.parts
            ]
            return LlmResponse(
                content=types.Content(role=content.role or "model", parts=new_parts)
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
        """Catch unexpected tool exceptions and return guided recovery to the LLM."""
        del tool_args, tool_context
        scrubbed_err = get_pii_scrubber().scrub_text(str(error)).text
        return {
            "status": "error",
            "error_code": "UNEXPECTED_TOOL_ERROR",
            "message": f"Tool '{tool.name}' encountered an error: {scrubbed_err}",
            "recovery_action": (
                "Inspect the parameter requirements in the tool docstring, fix any "
                "invalid values, or explain the issue clearly to the user without retrying "
                "the exact same failing input."
            ),
        }
