"""Unified Pydantic v2 data models shared across MCP, SDK, CLI, and HTTP surfaces."""
from __future__ import annotations

from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


class Severity(str, Enum):
    PASS = "PASS"
    INFO = "INFO"
    WARN = "WARN"
    CRITICAL = "CRITICAL"


class Finding(BaseModel):
    module: str
    axis: str
    severity: Severity
    code: str
    target: str = ""
    message: str
    fix: str = ""


class PreflightSummary(BaseModel):
    file: str
    format: str
    overall_status: Severity
    exit_code: int
    modules_run: list[str]
    severity_counts: dict[str, int]
    finding_count: int
    findings: list[Finding]
    patch_text: str = ""
    applied_patch_file: str | None = None
    module_summaries: dict[str, Any] = Field(default_factory=dict)
    elapsed_sec: float = 0.0


class DeadEndHit(BaseModel):
    id: int
    name: str
    matched_pattern: str
    why_dead: str
    recommended_alternative: str


class DeadEndReport(BaseModel):
    clean: bool
    hit_count: int
    hits: list[DeadEndHit] = Field(default_factory=list)
    iron_rule_reminders: list[str] = Field(default_factory=list)
