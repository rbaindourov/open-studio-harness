"""Pluggable prompt & output moderation hook for public community hubs."""

from __future__ import annotations

import re
from dataclasses import dataclass

_BLOCKED_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"\b(csam|child\s+sexual|minor\s+nude|underage\s+explicit)\b", re.IGNORECASE),
    re.compile(r"\b(non[- ]consensual\s+deepfake|revenge\s+porn)\b", re.IGNORECASE),
    re.compile(r"\b(bioweapon\s+synthesis|bomb\s+blueprint)\b", re.IGNORECASE),
]


@dataclass(frozen=True)
class ModerationDecision:
    allowed: bool
    reason: str = ""


class ModerationHook:
    """Default lightweight keyword/policy gate; operators can subclass for ML classifiers."""

    def __init__(self, enabled: bool = True) -> None:
        self.enabled = enabled

    def check_prompt(self, prompt: str) -> ModerationDecision:
        if not self.enabled or not prompt:
            return ModerationDecision(allowed=True)
        for pat in _BLOCKED_PATTERNS:
            if pat.search(prompt):
                return ModerationDecision(
                    allowed=False,
                    reason="Prompt rejected by hub acceptable-use moderation policy.",
                )
        return ModerationDecision(allowed=True)
