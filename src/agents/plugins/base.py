"""
Plugin Base - Base class for Agent plugins.

Phase 14: Dynamism implementation.
"""

from abc import ABC, abstractmethod
from typing import Dict, Any, Optional
from pydantic import BaseModel, Field


class PluginConfig(BaseModel):
    """Plugin configuration."""
    enabled: bool = Field(default=True, description="Enable/disable plugin")
    config: Dict[str, Any] = Field(default_factory=dict, description="Plugin-specific config")


class Plugin(ABC):
    """
    Base plugin interface.
    
    All plugins must implement:
    - name: str - Unique plugin name
    - version: str - Plugin version
    - execute(input): Run plugin logic
    - validate_config(): Validate plugin config
    """
    
    name: str = "base_plugin"
    version: str = "1.0.0"
    
    @abstractmethod
    async def execute(self, input_data: Dict[str, Any]) -> Dict[str, Any]:
        """Execute plugin logic."""
        pass
    
    def validate_config(self, config: PluginConfig) -> bool:
        """Validate plugin configuration."""
        return config.enabled


class PluginError(Exception):
    """Plugin execution error."""
    pass