"""
Plugin Loader - Dynamic plugin loading and execution.

Phase 14: Dynamism implementation.

Provides:
- PluginLoader: Discover, load, and execute plugins
"""

import logging
from typing import Dict, List, Any, Optional
from pathlib import Path

from .base import Plugin, PluginConfig, PluginError
from .builtin import BUILTIN_PLUGINS, get_plugin as get_builtin_plugin


logger = logging.getLogger(__name__)


class PluginLoader:
    """
    Plugin loader for discovering and executing plugins.
    
    Supports:
    - Built-in plugins (rate_limiter, cache_warmer, response_formatter)
    - Dynamic loading from Python files (future)
    """
    
    def __init__(self):
        self._loaded_plugins: Dict[str, Plugin] = {}
        self._plugin_configs: Dict[str, PluginConfig] = {}
    
    def discover_plugins(self, directory: Optional[str] = None) -> List[str]:
        """
        Discover available plugins.
        
        Looks for:
        - Built-in plugins
        - Python files in directory (future)
        """
        available = list(BUILTIN_PLUGINS.keys())
        
        if directory:
            # Future: scan directory for plugins
            plugin_dir = Path(directory)
            if plugin_dir.exists():
                for py_file in plugin_dir.glob("*.py"):
                    if py_file.stem not in BUILTIN_PLUGINS:
                        available.append(py_file.stem)
        
        return available
    
    def load_plugin(self, name: str, config: Optional[Dict[str, Any]] = None) -> bool:
        """Load a plugin by name."""
        try:
            plugin = get_builtin_plugin(name, config)
            self._loaded_plugins[name] = plugin
            self._plugin_configs[name] = PluginConfig(config=config or {})
            logger.info("Loaded plugin=%s", name)
            return True
        except Exception:
            logger.exception("Failed to load plugin=%s", name)
            return False
    
    def unload_plugin(self, name: str) -> bool:
        """Unload a plugin."""
        if name in self._loaded_plugins:
            del self._loaded_plugins[name]
            if name in self._plugin_configs:
                del self._plugin_configs[name]
            return True
        return False
    
    def execute_plugin(self, name: str, input_data: Dict[str, Any]) -> Dict[str, Any]:
        """Execute a loaded plugin."""
        if name not in self._loaded_plugins:
            # Try to load on-the-fly
            if not self.load_plugin(name):
                raise PluginError(f"Plugin not loaded: {name}")
        
        plugin = self._loaded_plugins[name]
        
        # Check if enabled
        config = self._plugin_configs.get(name)
        if config and not plugin.validate_config(config):
            return {"skipped": True, "reason": "Plugin disabled"}
        
        try:
            # Check if plugin.execute is a coroutine
            import asyncio
            result = plugin.execute(input_data)
            if asyncio.iscoroutine(result):
                return asyncio.get_event_loop().run_until_complete(result)
            return result
        except PluginError:
            raise
        except Exception as exc:
            logger.exception("Plugin execution error plugin=%s", name)
            raise PluginError(f"Plugin {name} failed") from exc
    
    def list_loaded(self) -> List[str]:
        """List loaded plugin names."""
        return list(self._loaded_plugins.keys())
    
    def list_available(self) -> List[str]:
        """List available plugin names (including not loaded)."""
        return list(BUILTIN_PLUGINS.keys())


# Global loader instance
_plugin_loader: Optional[PluginLoader] = None


def get_plugin_loader() -> PluginLoader:
    """Get the global plugin loader."""
    global _plugin_loader
    if _plugin_loader is None:
        _plugin_loader = PluginLoader()
        # Pre-load common plugins
        _plugin_loader.load_plugin("rate_limiter", {"max_requests": 100, "window_seconds": 60})
        _plugin_loader.load_plugin("response_formatter", {"format_type": "standard"})
    return _plugin_loader