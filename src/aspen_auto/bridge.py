"""Optional external knowledge-base plugin bridge (never required for standalone operation)."""
from __future__ import annotations

import importlib.util
from pathlib import Path
import sys
from typing import Any

from .config import AspenAutoConfig, get_config

_MODULE_CACHE: dict[tuple[str, str], Any] = {}


class OptionalKBBridge:
    """Optionally loads local user-supplied KB scripts when ASPEN_KB_ROOT is explicitly configured."""

    def __init__(self, config: AspenAutoConfig | None = None) -> None:
        self.config = config or get_config()

    @property
    def available(self) -> bool:
        return bool(self.config.scripts_dir and self.config.scripts_dir.exists())

    def load_optional_script(self, alias: str, filename: str) -> Any | None:
        if not self.available or self.config.scripts_dir is None:
            return None
        scripts_dir = self.config.scripts_dir
        script_path = scripts_dir / filename
        if not script_path.exists():
            return None
        s_str = str(scripts_dir)
        if s_str not in sys.path:
            sys.path.insert(0, s_str)
        cache_key = (s_str, alias)
        if cache_key in _MODULE_CACHE:
            return _MODULE_CACHE[cache_key]
        try:
            spec = importlib.util.spec_from_file_location(f"_aspen_ext_{alias}", script_path)
            if spec is None or spec.loader is None:
                return None
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            _MODULE_CACHE[cache_key] = mod
            return mod
        except Exception:
            return None


# Backwards-compatible alias
ReverseAspenBridge = OptionalKBBridge
