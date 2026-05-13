"""Expert factory for Agent_Sofia."""
from typing import Dict, Type


class ExpertFactory:
    """Factory for creating expert agents."""

    _registry: Dict[str, Type] = {}

    @classmethod
    def register(cls, name: str, expert_class: Type):
        """Register an expert class."""
        cls._registry[name] = expert_class

    @classmethod
    def create(cls, name: str):
        """Create an expert instance by name."""
        if name not in cls._registry:
            raise ValueError(f"Unknown expert: {name}")
        return cls._registry[name]()

    @classmethod
    def register_defaults(cls):
        """Register default experts."""
        from src.agents.experts.health_expert import HealthExpert
        from src.agents.experts.retirement_expert import RetirementExpert

        cls.register("health", HealthExpert)
        cls.register("retirement", RetirementExpert)


# Auto-register defaults when module is imported
ExpertFactory.register_defaults()