from abc import ABC, abstractmethod
from enum import Enum
from typing import Callable


class SafetyLevel(Enum):
    SAFE = "safe"
    MODERATE = "moderate"
    DANGEROUS = "dangerous"


class Tool(ABC):
    @property
    @abstractmethod
    def name(self) -> str:
        pass

    @property
    @abstractmethod
    def description(self) -> str:
        pass

    @property
    @abstractmethod
    def parameters(self) -> dict:
        pass

    @property
    def safety_level(self) -> SafetyLevel:
        return SafetyLevel.MODERATE

    @abstractmethod
    def execute(self, **kwargs) -> str:
        pass


class FunctionTool(Tool):
    """A tool created from a decorated function."""

    def __init__(
        self,
        fn: Callable[..., str],
        name: str,
        description: str,
        parameters: dict,
        safety_level: SafetyLevel,
    ):
        self._fn = fn
        self._name = name
        self._description = description
        self._parameters = parameters
        self._safety_level = safety_level

    @property
    def name(self) -> str:
        return self._name

    @property
    def description(self) -> str:
        return self._description

    @property
    def parameters(self) -> dict:
        return self._parameters

    @property
    def safety_level(self) -> SafetyLevel:
        return self._safety_level

    def execute(self, **kwargs) -> str:
        result = self._fn(**kwargs)
        return str(result) if result is not None else ""

    def __call__(self, *args, **kwargs) -> str:
        result = self._fn(*args, **kwargs)
        return str(result) if result is not None else ""
