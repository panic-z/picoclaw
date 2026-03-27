from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional, TYPE_CHECKING

import yaml

if TYPE_CHECKING:
    from picoclaw.events import Event, EventBus

log = logging.getLogger(__name__)

VALID_APPROVALS = {"none", "confirm", "escalate"}
VALID_ESCALATIONS = {"never", "on_error", "immediate"}
_TRIGGER_RE = re.compile(r"^(event|cron)\((.+)\)$")


@dataclass
class StandingOrder:
    """A single standing order defining autonomous agent authority."""

    name: str
    scope: str
    trigger: str
    approval: str
    escalation: str

    def __post_init__(self) -> None:
        if self.approval not in VALID_APPROVALS:
            raise ValueError(
                f"Invalid approval '{self.approval}', must be one of {VALID_APPROVALS}"
            )
        if self.escalation not in VALID_ESCALATIONS:
            raise ValueError(
                f"Invalid escalation '{self.escalation}', must be one of {VALID_ESCALATIONS}"
            )
        if self.trigger != "heartbeat" and not _TRIGGER_RE.match(self.trigger):
            raise ValueError(
                f"Invalid trigger {self.trigger!r}: must be 'heartbeat', "
                f"'event(<event_type>)', or 'cron(<cron_expr>)'"
            )

    @property
    def trigger_kind(self) -> str:
        """Returns 'heartbeat', 'event', or 'cron'."""
        m = _TRIGGER_RE.match(self.trigger)
        if m:
            return m.group(1)
        return "heartbeat"

    @property
    def trigger_arg(self) -> Optional[str]:
        """Returns the argument inside event(...) or cron(...), or None for heartbeat."""
        m = _TRIGGER_RE.match(self.trigger)
        if m:
            return m.group(2)
        return None


class StandingOrderManager:
    """Loads and manages standing orders from STANDING_ORDERS.md."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self.orders: list[StandingOrder] = []

    def load(self) -> None:
        """Load standing orders from the YAML code block in STANDING_ORDERS.md."""
        self.orders = []
        if not self._path.exists():
            log.debug("No STANDING_ORDERS.md at %s", self._path)
            return

        content = self._path.read_text().strip()
        if not content:
            return

        yaml_block = self._extract_yaml(content)
        if not yaml_block:
            log.warning("No YAML block found in %s", self._path)
            return

        try:
            data = yaml.safe_load(yaml_block)
        except yaml.YAMLError:
            log.exception("Failed to parse YAML in %s", self._path)
            return

        if not data or "orders" not in data:
            return

        for entry in data["orders"]:
            try:
                order = StandingOrder(
                    name=entry["name"],
                    scope=entry["scope"],
                    trigger=str(entry["trigger"]),
                    approval=entry["approval"],
                    escalation=entry["escalation"],
                )
                self.orders.append(order)
            except (KeyError, ValueError) as exc:
                log.warning("Skipping invalid standing order: %s", exc)

    def get_heartbeat_orders(self) -> list[StandingOrder]:
        """Return orders triggered during heartbeat."""
        return [o for o in self.orders if o.trigger_kind == "heartbeat"]

    def get_event_orders(self) -> list[StandingOrder]:
        """Return orders triggered by events."""
        return [o for o in self.orders if o.trigger_kind == "event"]

    def get_cron_orders(self) -> list[StandingOrder]:
        """Return orders triggered by cron schedules."""
        return [o for o in self.orders if o.trigger_kind == "cron"]

    def wire_event_orders(
        self,
        event_bus: "EventBus",
        callback: Callable[["StandingOrder", "Event"], None],
    ) -> None:
        """Subscribe event-triggered standing orders to the EventBus.

        All orders register with immediate=True so callbacks fire on publish().
        The order's escalation field is metadata the callback uses to decide
        how urgently to act — it does not control whether the callback fires.
        """
        for order in self.get_event_orders():
            event_type = order.trigger_arg
            if not event_type:
                continue

            def make_handler(o: StandingOrder) -> Callable[["Event"], None]:
                return lambda event: callback(o, event)

            event_bus.subscribe(event_type, make_handler(order), immediate=True)

    def _extract_yaml(self, content: str) -> Optional[str]:
        """Extract the first YAML fenced code block from markdown."""
        pattern = re.compile(r"```ya?ml\s*\n(.*?)```", re.DOTALL)
        m = pattern.search(content)
        return m.group(1) if m else None
