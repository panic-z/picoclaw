"""
picoclaw.adaptive — lightweight user-behaviour modelling.
"""

from __future__ import annotations

try:
    from picoclaw.adaptive.patterns import PatternTracker

    __all__ = ["PatternTracker", "SentimentSignal", "AdaptiveToneEngine", "NotificationBudget", "BudgetConfig"]
except ModuleNotFoundError:
    __all__ = ["SentimentSignal", "AdaptiveToneEngine", "NotificationBudget", "BudgetConfig"]

from picoclaw.adaptive.sentiment import SentimentSignal
from picoclaw.adaptive.tone import AdaptiveToneEngine
from picoclaw.adaptive.budget import NotificationBudget, BudgetConfig
