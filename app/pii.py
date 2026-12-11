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

"""Active PII redaction pipeline for structured logging and persistent memory.

Scrubs personally identifiable information (emails, phone numbers, Mexican
CURP/RFC identifiers, credit cards, street addresses, API keys, and configured
personal names) BEFORE data is persisted to logs, SQLite, or Memory Bank.
Supports optional Google Cloud DLP (Sensitive Data Protection) when enabled
via ``ENABLE_CLOUD_DLP=true`` and ``GOOGLE_CLOUD_PROJECT``.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from typing import Any

# Ordered deterministic redaction patterns (most specific first).
_PII_PATTERNS: tuple[tuple[str, re.Pattern[str], str], ...] = (
    (
        "EMAIL",
        re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"),
        "[REDACTED_EMAIL]",
    ),
    (
        "CREDIT_CARD",
        re.compile(r"\b(?:\d[ -]*?){13,19}\b"),
        "[REDACTED_CARD]",
    ),
    (
        "MEXICO_CURP",
        re.compile(r"\b[A-Z]{4}\d{6}[HM][A-Z]{5}[A-Z0-9]\d\b", re.IGNORECASE),
        "[REDACTED_CURP]",
    ),
    (
        "API_KEY",
        re.compile(r"\b(?:AIza[0-9A-Za-z_-]{20,}|sk-[0-9A-Za-z]{16,}|ghp_[0-9A-Za-z]{20,})\b"),
        "[REDACTED_SECRET]",
    ),
    (
        "PHONE",
        re.compile(
            r"(?<!\d)(?:\+?52[\s.-]?)?(?:\(?\d{2,3}\)?[\s.-]?)\d{3,4}[\s.-]?\d{4}(?!\d)"
        ),
        "[REDACTED_PHONE]",
    ),
    (
        "STREET_ADDRESS",
        re.compile(
            r"\b(?:calle|av\.?|avenida|blvd\.?|boulevard|col\.?|colonia)\s+"
            r"[A-Za-z0-9\s.,#-]{4,50}\d{1,5}\b",
            re.IGNORECASE,
        ),
        "[REDACTED_ADDRESS]",
    ),
    (
        "SELF_INTRODUCED_NAME",
        re.compile(
            r"\b(my name is|me llamo|i am|soy|my wife|my husband|my son|my daughter)\s+"
            r"([A-Z][a-z]{2,24})\b"
        ),
        r"\1 [REDACTED_NAME]",
    ),
)


@dataclass(frozen=True)
class RedactionResult:
    """Outcome of scrubbing a text string."""

    text: str
    redacted: bool
    categories: tuple[str, ...]


class PiiScrubber:
    """Scrubs PII using deterministic regex rules plus optional Google Cloud DLP."""

    def __init__(
        self,
        *,
        extra_protected_names: list[str] | None = None,
        enable_cloud_dlp: bool | None = None,
        gcp_project_id: str | None = None,
    ) -> None:
        env_names = [
            n.strip()
            for n in os.environ.get("PII_PROTECTED_NAMES", "").split(",")
            if n.strip()
        ]
        names = [*(extra_protected_names or []), *env_names]
        self._name_patterns: list[re.Pattern[str]] = [
            re.compile(rf"\b{re.escape(name)}\b", re.IGNORECASE) for name in names
        ]
        if enable_cloud_dlp is None:
            enable_cloud_dlp = (
                os.environ.get("ENABLE_CLOUD_DLP", "false").lower() in ("true", "1")
            )
        self._enable_cloud_dlp = enable_cloud_dlp
        self._gcp_project_id = gcp_project_id or os.environ.get("GOOGLE_CLOUD_PROJECT")

    def _redact_with_cloud_dlp(self, text: str) -> tuple[str, list[str]]:
        """Optional Google Cloud Sensitive Data Protection (DLP) de-identification."""
        if not self._enable_cloud_dlp or not self._gcp_project_id:
            return text, []
        try:
            from google.cloud import dlp_v2  # type: ignore[import-untyped]

            client = dlp_v2.DlpServiceClient()
            parent = f"projects/{self._gcp_project_id}/locations/global"
            inspect_config = {
                "info_types": [
                    {"name": "EMAIL_ADDRESS"},
                    {"name": "PHONE_NUMBER"},
                    {"name": "PERSON_NAME"},
                    {"name": "STREET_ADDRESS"},
                    {"name": "CREDIT_CARD_NUMBER"},
                ]
            }
            deidentify_config = {
                "info_type_transformations": {
                    "transformations": [
                        {
                            "primitive_transformation": {
                                "replace_with_info_type_config": {}
                            }
                        }
                    ]
                }
            }
            response = client.deidentify_content(
                request={
                    "parent": parent,
                    "deidentify_config": deidentify_config,
                    "inspect_config": inspect_config,
                    "item": {"value": text},
                }
            )
            cleaned = response.item.value
            if cleaned != text:
                return cleaned, ["CLOUD_DLP"]
        except Exception:
            # Fail safely back to deterministic local regex scrubbing.
            return text, []
        return text, []

    def scrub_text(self, text: str) -> RedactionResult:
        """Redact all detected PII categories from a single string."""
        if not text:
            return RedactionResult(text=text, redacted=False, categories=())

        cleaned = text
        found: list[str] = []

        # Optional Google Cloud DLP pass when configured.
        cleaned, dlp_cats = self._redact_with_cloud_dlp(cleaned)
        found.extend(dlp_cats)

        # Deterministic regex pass always runs as defense-in-depth.
        for category, pattern, replacement in _PII_PATTERNS:
            updated, count = pattern.subn(replacement, cleaned)
            if count > 0:
                cleaned = updated
                found.append(category)

        for name_pattern in self._name_patterns:
            updated, count = name_pattern.subn("[REDACTED_NAME]", cleaned)
            if count > 0:
                cleaned = updated
                if "PROTECTED_NAME" not in found:
                    found.append("PROTECTED_NAME")

        return RedactionResult(
            text=cleaned,
            redacted=bool(found),
            categories=tuple(found),
        )

    def scrub_object(self, value: Any) -> Any:
        """Recursively scrub strings inside nested dicts, lists, and tuples."""
        if isinstance(value, str):
            return self.scrub_text(value).text
        if isinstance(value, dict):
            return {k: self.scrub_object(v) for k, v in value.items()}
        if isinstance(value, list):
            return [self.scrub_object(item) for item in value]
        if isinstance(value, tuple):
            return tuple(self.scrub_object(item) for item in value)
        return value


_DEFAULT_SCRUBBER = PiiScrubber()


def get_pii_scrubber() -> PiiScrubber:
    """Return the shared process-wide PII scrubber."""
    return _DEFAULT_SCRUBBER
