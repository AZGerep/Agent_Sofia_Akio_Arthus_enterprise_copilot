"""
Base Agent class for the Gerep Cognitive Hub.
Defines the common interface and structure for all AI agents in the system.
"""

from abc import ABC, abstractmethod
from typing import Dict, Any, Optional
import logging
import json

logger = logging.getLogger(__name__)

class BaseAgent(ABC):
    """
    Abstract base class for AI agents in the Gerep Cognitive Hub.
    Each agent implements specific workflows using LangGraph or similar orchestration.
    """

    def __init__(self, config: Dict[str, Any]):
        """
        Initialize the agent with configuration.

        Args:
            config: Dictionary containing configuration parameters for the agent
        """
        self.config = config
        self.logger = logging.getLogger(self.__class__.__name__)
        self.logger.info(f"Initializing {self.__class__.__name__}")

    @abstractmethod
    def process(self, input_data: Dict[str, Any]) -> Dict[str, Any]:
        """
        Process the input data and produce a result.

        Args:
            input_data: Dictionary containing the input data for processing

        Returns:
            Dictionary containing the result of the processing
        """
        pass

    @abstractmethod
    def validate_input(self, input_data: Dict[str, Any]) -> bool:
        """
        Validate the input data before processing.

        Args:
            input_data: Dictionary containing the input data to validate

        Returns:
            True if the input is valid, False otherwise
        """
        pass

    def health_check(self) -> bool:
        """
        Check the health of the agent.
        By default, returns True if the agent is initialized.
        Override in subclasses for more specific health checks.

        Returns:
            True if the agent is healthy, False otherwise
        """
        return self.config is not None

    def close(self):
        """
        Close any open connections or cleanup resources.
        To be implemented by subclasses if needed.
        """
        self.logger.info(f"Closing {self.__class__.__name__}")