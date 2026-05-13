"""
Agent Registry - Dynamic agent capability discovery.

Registry for registering and discovering agent capabilities at runtime.
Phase 14: Dynamism implementation.
"""

from typing import Dict, List, Optional, Any
from pydantic import BaseModel, Field
from enum import Enum


class AgentDomain(str, Enum):
    """Agent domain types."""
    HEALTH = "health"
    RETIREMENT = "retirement"
    GENERAL = "general"


class AgentCapability(BaseModel):
    """Agent capability model."""
    name: str = Field(description="Agent name")
    description: str = Field(description="Agent description")
    domain: AgentDomain = Field(description="Agent domain")
    version: str = Field(default="1.0.0", description="Agent version")
    endpoints: List[str] = Field(default_factory=list, description="Supported endpoints")
    plugins: List[str] = Field(default_factory=list, description="Loaded plugins")


class AgentRegistry:
    """
    Registry for dynamic agent loading and capability discovery.
    
    Provides:
    - register(): Add agent capabilities
    - unregister(): Remove agent capabilities
    - list_all(): Get all registered agents
    - find_by_domain(): Filter by domain
    - find_by_capability(): Search by name/description
    - get(): Get specific agent
    """
    
    def __init__(self):
        self._agents: Dict[str, AgentCapability] = {}
        self._agents_by_domain: Dict[AgentDomain, List[str]] = {
            AgentDomain.HEALTH: [],
            AgentDomain.RETIREMENT: [],
            AgentDomain.GENERAL: [],
        }
    
    def register(self, capability: AgentCapability):
        """Register an agent capability."""
        self._agents[capability.name] = capability
        self._agents_by_domain[capability.domain].append(capability.name)
    
    def unregister(self, name: str) -> bool:
        """Remove an agent from the registry."""
        if name not in self._agents:
            return False
        
        capability = self._agents[name]
        self._agents_by_domain[capability.domain].remove(name)
        del self._agents[name]
        return True
    
    def get(self, name: str) -> Optional[AgentCapability]:
        """Get an agent by name."""
        return self._agents.get(name)
    
    def list_all(self) -> List[AgentCapability]:
        """List all registered agents."""
        return list(self._agents.values())
    
    def find_by_domain(self, domain: AgentDomain) -> List[AgentCapability]:
        """Find agents by domain."""
        names = self._agents_by_domain.get(domain, [])
        return [self._agents[name] for name in names if name in self._agents]
    
    def find_by_capability(self, query: str) -> List[AgentCapability]:
        """Search agents by capability name (partial match)."""
        query_lower = query.lower()
        results = []
        for capability in self._agents.values():
            if query_lower in capability.name.lower() or query_lower in capability.description.lower():
                results.append(capability)
        return results
    
    def list_capabilities(self) -> List[str]:
        """List all capability names."""
        return list(self._agents.keys())


# Global registry instance
_registry: Optional[AgentRegistry] = None


def get_registry() -> AgentRegistry:
    """Get the global registry singleton."""
    global _registry
    if _registry is None:
        _registry = AgentRegistry()
        _register_default_agents(_registry)
    return _registry


def _register_default_agents(registry: AgentRegistry):
    """Register default agents."""
    # Health Expert
    registry.register(AgentCapability(
        name="health_expert",
        description="Health insurance expert for claims, partner searching, and reimbursement queries",
        domain=AgentDomain.HEALTH,
        version="1.0.0",
        endpoints=["/api/chat"],
        plugins=[]
    ))
    
    # Retirement Expert
    registry.register(AgentCapability(
        name="retirement_expert",
        description="Retirement expert for projections, arbitrage simulation, and PER queries",
        domain=AgentDomain.RETIREMENT,
        version="1.0.0",
        endpoints=["/api/chat"],
        plugins=[]
    ))
    
    # General fallback
    registry.register(AgentCapability(
        name="general",
        description="General purpose agent for non-domain-specific queries",
        domain=AgentDomain.GENERAL,
        version="1.0.0",
        endpoints=["/api/chat"],
        plugins=[]
    ))