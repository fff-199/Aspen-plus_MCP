"""Configuration, Windows Registry Aspen Plus auto-discovery, multi-version mapping, and pure-ASCII staging."""
from __future__ import annotations

import os
from pathlib import Path
import re
import tempfile
from typing import Any

from pydantic import BaseModel, Field

VERSION_TO_DATABANK: dict[str, str] = {
    "14.5": "APV145 PURE40",
    "14.0": "APV140 PURE40",
    "14": "APV140 PURE40",
    "12.1": "APV121 PURE39",
    "12.0": "APV120 PURE38",
    "12": "APV120 PURE38",
    "11.0": "APV110 PURE37",
    "11": "APV110 PURE37",
}


def is_ascii_safe_path(path: Path | str) -> bool:
    """Aspen Plus COM (InitFromFile2/SaveAs/Export) rejects non-ASCII, spaces, and '+' (COM 2038)."""
    s = str(path)
    return bool(s) and all(ord(ch) < 128 for ch in s) and (" " not in s) and ("+" not in s)


def detect_aspen_installation() -> tuple[Path | None, str]:
    """Auto-discover local Aspen Plus installation root and version (V11-V14.5) via Registry or standard paths."""
    env_root = os.environ.get("ASPEN_PLUS_ROOT")
    if env_root:
        p = Path(env_root)
        m = re.search(r"V(\d+(?:\.\d+)?)", str(p), re.I)
        ver = os.environ.get("ASPEN_VERSION") or (m.group(1) if m else "14.0")
        return p, ver

    env_install = os.environ.get("ASPEN_INSTALL_ROOT")
    if env_install:
        base = Path(env_install)
        if base.exists():
            cands = sorted(base.glob("Aspen Plus V*"), reverse=True)
            if cands:
                m = re.search(r"V(\d+(?:\.\d+)?)", cands[0].name, re.I)
                return cands[0], os.environ.get("ASPEN_VERSION") or (m.group(1) if m else "14.0")

    # 1. Windows Registry discovery via Apwn.Document COM ProgID (zero hardcoded drive letters)
    if os.name == "nt":
        try:
            import winreg

            with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, r"Apwn.Document\CLSID") as k:
                clsid, _ = winreg.QueryValueEx(k, "")
            with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, rf"CLSID\{clsid}\LocalServer32") as k:
                cmd, _ = winreg.QueryValueEx(k, "")
            m_exe = re.search(r'"?([A-Za-z]:\\[^"]*?AspenPlus\.exe)"?', str(cmd), re.I)
            if m_exe:
                exe_path = Path(m_exe.group(1))
                # Typical layout: <root>\Aspen Plus V14.0\GUI\Xeq\AspenPlus.exe
                for parent in exe_path.parents:
                    m_ver = re.match(r"Aspen Plus V(\d+(?:\.\d+)?)", parent.name, re.I)
                    if m_ver:
                        return parent, os.environ.get("ASPEN_VERSION") or m_ver.group(1)
        except Exception:
            pass

        # 2. Common Windows installation roots fallback
        for root_cand in (
            Path(r"C:\Program Files\AspenTech"),
            Path(r"C:\Program Files (x86)\AspenTech"),
        ):
            if root_cand.exists():
                cands = sorted(root_cand.glob("Aspen Plus V*"), reverse=True)
                if cands:
                    m = re.search(r"V(\d+(?:\.\d+)?)", cands[0].name, re.I)
                    return cands[0], os.environ.get("ASPEN_VERSION") or (m.group(1) if m else "14.0")

    return None, os.environ.get("ASPEN_VERSION", "14.0")


def _default_stage_root() -> Path:
    env_stage = os.environ.get("ASPEN_STAGE_ROOT")
    if env_stage:
        p = Path(env_stage)
        if not is_ascii_safe_path(p):
            raise ValueError(
                f"ASPEN_STAGE_ROOT must be pure-ASCII without spaces or '+' (COM 2038 rule): {p}"
            )
        return p
    cand = Path(tempfile.gettempdir()) / "aspen_auto_stage"
    if is_ascii_safe_path(cand):
        return cand
    return Path(r"C:\aspen_auto_stage") if os.name == "nt" else Path("/tmp/aspen_auto_stage")


def _default_project_root() -> Path:
    return Path(__file__).resolve().parent.parent.parent


def _default_kb_root() -> Path | None:
    env_kb = os.environ.get("ASPEN_KB_ROOT")
    if env_kb:
        p = Path(env_kb)
        if p.exists():
            return p
    return None


def _default_allowed_workdirs() -> list[Path]:
    raw = os.environ.get("ASPEN_ALLOWED_WORKDIRS", "").strip()
    if not raw:
        return []
    sep = ";" if os.name == "nt" else ":"
    return [Path(part.strip()).resolve() for part in raw.split(sep) if part.strip()]


class AspenAutoConfig(BaseModel):
    """Standalone-first configuration with auto-discovery, multi-version mapping, and optional KB plugin."""

    project_root: Path = Field(default_factory=_default_project_root)
    kb_root: Path | None = Field(default_factory=_default_kb_root)
    aspen_plus_root: Path | None = Field(default_factory=lambda: detect_aspen_installation()[0])
    aspen_version: str = Field(default_factory=lambda: detect_aspen_installation()[1])
    stage_root: Path = Field(default_factory=_default_stage_root)
    local_cache_dir: Path = Field(
        default_factory=lambda: Path(os.environ.get("ASPEN_CACHE_DIR", str(Path.home() / ".aspen_auto_cache")))
    )
    allowed_workdirs: list[Path] = Field(default_factory=_default_allowed_workdirs)
    allow_global_kill: bool = Field(
        default_factory=lambda: os.environ.get("ASPEN_ALLOW_GLOBAL_KILL", "0").strip().lower() in ("1", "true", "yes")
    )
    mcp_api_key: str | None = Field(default_factory=lambda: os.environ.get("ASPEN_MCP_API_KEY") or None)

    @property
    def default_databank(self) -> str:
        env_db = os.environ.get("ASPEN_DEFAULT_DATABANK")
        if env_db:
            return env_db
        return VERSION_TO_DATABANK.get(self.aspen_version, VERSION_TO_DATABANK.get(self.aspen_version.split(".")[0], "APV140 PURE40"))

    @property
    def agent_kit_dir(self) -> Path:
        return self.project_root / "agent_kit"

    @property
    def engine_dat_dir(self) -> Path | None:
        if self.aspen_plus_root is None:
            return None
        return self.aspen_plus_root / "Engine" / "Dat"

    @property
    def examples_dir(self) -> Path | None:
        env_ex = os.environ.get("ASPEN_EXAMPLES_DIR")
        if env_ex:
            return Path(env_ex)
        if self.aspen_plus_root is None:
            return None
        return self.aspen_plus_root / "GUI" / "Examples"

    @property
    def local_schema_index_path(self) -> Path:
        return self.local_cache_dir / "schema_dictionary.json"

    @property
    def local_kop_index_path(self) -> Path:
        return self.local_cache_dir / "kop_dictionary.json"

    @property
    def recon_dir(self) -> Path | None:
        return (self.kb_root / "recon") if self.kb_root else None

    @property
    def templates_dir(self) -> Path | None:
        return (self.kb_root / "recon" / "templates") if self.kb_root else None

    @property
    def block_sentences_dir(self) -> Path | None:
        return (self.kb_root / "recon" / "block_sentences") if self.kb_root else None

    @property
    def scripts_dir(self) -> Path | None:
        return (self.kb_root / "scripts") if self.kb_root else None

    @property
    def help_db_path(self) -> Path | None:
        env_db = os.environ.get("ASPEN_HELP_DB")
        if env_db:
            return Path(env_db)
        if self.kb_root:
            p = self.kb_root / "help_docs" / "aspen_help.db"
            if p.exists():
                return p
        p_cache = self.local_cache_dir / "aspen_help.db"
        return p_cache if p_cache.exists() else None

    @property
    def lock_file(self) -> Path:
        return self.stage_root / "aspen_com.lock"

    def ensure_safe_stage_root(self) -> Path:
        if not is_ascii_safe_path(self.stage_root):
            raise ValueError(
                f"stage_root violates Aspen COM pure-ASCII/no-space rule: {self.stage_root}"
            )
        self.stage_root.mkdir(parents=True, exist_ok=True)
        return self.stage_root

    def validate_write_path(self, dest: str | Path) -> Path:
        """Enforce optional ASPEN_ALLOWED_WORKDIRS guardrail against path traversal."""
        resolved = Path(dest).resolve()
        if not self.allowed_workdirs:
            return resolved
        for root in self.allowed_workdirs:
            try:
                resolved.relative_to(root)
                return resolved
            except ValueError:
                continue
        raise PermissionError(
            f"Write path '{resolved}' is outside ASPEN_ALLOWED_WORKDIRS: {[str(p) for p in self.allowed_workdirs]}"
        )

    def health_check(self) -> dict[str, Any]:
        """Return readiness of standalone core and optional local Aspen/KB integrations (0 COM side effects)."""
        has_local_schema = self.local_schema_index_path.exists()
        has_kb_schema = bool(self.recon_dir and (self.recon_dir / "schema_dictionary.json").exists())
        aspen_ok = bool(self.aspen_plus_root and self.aspen_plus_root.exists())
        checks = {
            "mode": "hybrid_with_kb" if self.kb_root else "standalone",
            "aspen_version": self.aspen_version,
            "default_databank": self.default_databank,
            "aspen_plus_installed": aspen_ok,
            "aspen_plus_root": str(self.aspen_plus_root) if self.aspen_plus_root else None,
            "stage_root": str(self.stage_root),
            "stage_root_ascii_safe": is_ascii_safe_path(self.stage_root),
            "agent_kit_available": self.agent_kit_dir.exists(),
            "local_schema_index_ready": has_local_schema or has_kb_schema,
            "help_fts5_ready": bool(self.help_db_path and self.help_db_path.exists()),
            "optional_kb_connected": bool(self.kb_root and self.kb_root.exists()),
            "allow_global_kill": self.allow_global_kill,
            "write_workdir_restricted": bool(self.allowed_workdirs),
            "http_auth_enabled": bool(self.mcp_api_key),
        }
        return {
            "status": "READY" if checks["stage_root_ascii_safe"] else "DEGRADED",
            "ready_offline": checks["stage_root_ascii_safe"],
            "ready_live_com": aspen_ok and checks["stage_root_ascii_safe"] and os.name == "nt",
            "ready_help_fts5": checks["help_fts5_ready"],
            "checks": checks,
        }


_DEFAULT_CONFIG: AspenAutoConfig | None = None


def get_config() -> AspenAutoConfig:
    global _DEFAULT_CONFIG
    if _DEFAULT_CONFIG is None:
        _DEFAULT_CONFIG = AspenAutoConfig()
    return _DEFAULT_CONFIG
