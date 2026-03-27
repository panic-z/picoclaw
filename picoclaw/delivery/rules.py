"""Routing rule parsing and evaluation for picoclaw delivery."""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

import yaml

log = logging.getLogger(__name__)


class RoutingRuleError(ValueError):
    """Raised for invalid routing rule configuration."""


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------

@dataclass
class RoutingAction:
    action: str                                        # "route", "hold", "drop"
    channel: str | None = None                         # target channel (action=="route")
    fallback: str | None = None                        # fallback channel
    except_urgencies: list[str] = field(default_factory=list)  # bypass hold for these


@dataclass
class RoutingRule:
    name: str
    condition: str      # raw "when:" string
    action: RoutingAction

    def matches(self, context: dict) -> bool:
        """Evaluate *condition* against *context*; returns True if rule applies."""
        return _evaluate(self.condition.strip(), context)


# ---------------------------------------------------------------------------
# Engine
# ---------------------------------------------------------------------------

class RoutingRuleEngine:
    """Load rules from routing_rules.yaml and evaluate them in order."""

    def __init__(self, rules_path: Path | None = None) -> None:
        self._rules: list[RoutingRule] = []
        if rules_path and rules_path.exists():
            self.load(rules_path)

    def load(self, path: Path) -> None:
        """Parse routing_rules.yaml into RoutingRule list."""
        with path.open(encoding="utf-8") as fh:
            data = yaml.safe_load(fh) or {}
        self._rules = []
        for entry in data.get("rules", []):
            action_str = entry.get("action", "route") if "action" in entry else "route"
            except_list: list[str] = []
            if isinstance(entry.get("except"), list):
                except_list = [str(x) for x in entry["except"]]
            elif isinstance(entry.get("except"), str):
                except_list = [entry["except"]]

            routing_action = RoutingAction(
                action=action_str,
                channel=entry.get("channel"),
                fallback=entry.get("fallback"),
                except_urgencies=except_list,
            )
            rule = RoutingRule(
                name=entry["name"],
                condition=entry.get("when", ""),
                action=routing_action,
            )
            # Validate time conditions at parse time so bad configs surface on startup
            try:
                rule.matches({})
            except RoutingRuleError as exc:
                raise RoutingRuleError(
                    f"Invalid condition in rule {entry['name']!r}: {exc}"
                ) from exc
            self._rules.append(rule)

    def evaluate(self, context: dict) -> RoutingAction | None:
        """Return first matching rule's action, or None if nothing matches."""
        for rule in self._rules:
            if rule.matches(context):
                return rule.action
        return None

    def rules(self) -> list[RoutingRule]:
        """Return all loaded rules."""
        return list(self._rules)


# ---------------------------------------------------------------------------
# Condition evaluator (no eval/exec)
# ---------------------------------------------------------------------------

_DAY_MAP: dict[str, int] = {
    "mon": 0, "tue": 1, "wed": 2, "thu": 3,
    "fri": 4, "sat": 5, "sun": 6,
}


def _evaluate(expr: str, context: dict) -> bool:
    """Top-level evaluation entry — handles 'or' (lowest precedence)."""
    return _eval_or(expr.strip(), context)


def _eval_or(expr: str, context: dict) -> bool:
    """Split on ' or ' (outside other tokens) and evaluate each branch."""
    parts = _split_logical(expr, " or ")
    if len(parts) > 1:
        return any(_eval_and(p.strip(), context) for p in parts)
    return _eval_and(expr, context)


def _eval_and(expr: str, context: dict) -> bool:
    """Split on ' and ' (outside time-between tokens) and evaluate each branch."""
    parts = _split_and(expr)
    if len(parts) > 1:
        return all(_eval_atom(p.strip(), context) for p in parts)
    return _eval_atom(expr.strip(), context)


def _split_and(expr: str) -> list[str]:
    """
    Split on ' and ' but NOT when the 'and' is part of 'time between X and Y'.
    Strategy: tokenise known multi-word tokens first, then split.
    """
    # Replace "time between HH:MM and HH:MM" with a placeholder, split, restore.
    placeholder_map: dict[str, str] = {}
    result = expr

    time_between_re = re.compile(
        r"time\s+between\s+\d{1,2}:\d{2}\s+and\s+\d{1,2}:\d{2}",
        re.IGNORECASE,
    )
    for i, m in enumerate(time_between_re.finditer(result)):
        key = f"__TB{i}__"
        placeholder_map[key] = m.group(0)
    for key, val in placeholder_map.items():
        result = result.replace(val, key, 1)

    parts = re.split(r"\s+and\s+", result, flags=re.IGNORECASE)

    restored: list[str] = []
    for part in parts:
        for key, val in placeholder_map.items():
            part = part.replace(key, val)
        restored.append(part)
    return restored


def _split_logical(expr: str, op: str) -> list[str]:
    """Naïve split on *op* (case-insensitive)."""
    pattern = re.escape(op)
    return re.split(pattern, expr, flags=re.IGNORECASE)


def _eval_atom(expr: str, context: dict) -> bool:
    """Evaluate a single atomic (or 'not …') condition."""
    expr = expr.strip()

    # not <expr>
    not_m = re.match(r"^not\s+(.+)$", expr, re.IGNORECASE)
    if not_m:
        return not _evaluate(not_m.group(1).strip(), context)

    # time between HH:MM and HH:MM
    tb_m = re.match(
        r"^time\s+between\s+(\d{1,2}:\d{2})\s+and\s+(\d{1,2}:\d{2})$",
        expr,
        re.IGNORECASE,
    )
    if tb_m:
        return _eval_time_between(tb_m.group(1), tb_m.group(2), context)

    # day in [...]
    day_m = re.match(r"^day\s+in\s+\[([^\]]+)\]$", expr, re.IGNORECASE)
    if day_m:
        return _eval_day_in(day_m.group(1), context)

    # event.field in [...]
    ev_in_m = re.match(
        r"^(event\.\w+)\s+in\s+\[([^\]]+)\]$", expr, re.IGNORECASE
    )
    if ev_in_m:
        return _eval_event_in(ev_in_m.group(1), ev_in_m.group(2), context)

    # event.field == value
    ev_eq_m = re.match(
        r"^(event\.\w+)\s*==\s*(.+)$", expr, re.IGNORECASE
    )
    if ev_eq_m:
        return _eval_event_eq(ev_eq_m.group(1), ev_eq_m.group(2).strip(), context)

    # Unrecognised — warn and treat as False rather than crashing
    log.warning("Unrecognised routing condition: %r — rule will never match", expr.strip())
    return False


# ---------------------------------------------------------------------------
# Atom evaluators
# ---------------------------------------------------------------------------

def _parse_hhmm(s: str) -> tuple[int, int]:
    try:
        parts = s.strip().split(":")
        return int(parts[0]), int(parts[1])
    except (ValueError, IndexError):
        raise RoutingRuleError(f"Invalid time format {s!r}: expected HH:MM")


def _eval_time_between(start: str, end: str, context: dict) -> bool:
    sh, sm = _parse_hhmm(start)
    eh, em = _parse_hhmm(end)
    if "time" not in context:
        return False
    dt: datetime = context["time"]
    now_mins = dt.hour * 60 + dt.minute
    start_mins = sh * 60 + sm
    end_mins = eh * 60 + em

    if start_mins <= end_mins:
        return start_mins <= now_mins <= end_mins
    # midnight wrap: e.g. 23:00–07:00
    return now_mins >= start_mins or now_mins <= end_mins


def _eval_day_in(tokens_str: str, context: dict) -> bool:
    if "time" not in context:
        return False
    dt: datetime = context["time"]
    weekday = dt.weekday()  # 0=Monday
    allowed = {t.strip().lower() for t in re.split(r"[,\s]+", tokens_str) if t.strip()}
    allowed_ints = {_DAY_MAP[d] for d in allowed if d in _DAY_MAP}
    return weekday in allowed_ints


def _get_event_field(field_path: str, context: dict) -> Any:
    """Resolve 'event.source' etc. from context."""
    parts = field_path.split(".", 1)
    if parts[0] == "event" and len(parts) == 2:
        return context.get("event", {}).get(parts[1])
    return None


def _parse_list(tokens_str: str) -> list[str]:
    return [t.strip().lower() for t in re.split(r"[,\s]+", tokens_str) if t.strip()]


def _eval_event_in(field_path: str, tokens_str: str, context: dict) -> bool:
    value = _get_event_field(field_path, context)
    if value is None:
        return False
    allowed = set(_parse_list(tokens_str))
    return str(value).lower() in allowed


def _eval_event_eq(field_path: str, expected: str, context: dict) -> bool:
    value = _get_event_field(field_path, context)
    if value is None:
        return False
    return str(value).lower() == expected.lower()
