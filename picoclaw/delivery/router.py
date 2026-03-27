from __future__ import annotations

import datetime
import logging
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from picoclaw.channels.registry import ChannelRegistry
    from picoclaw.delivery.rules import RoutingRuleEngine
    from picoclaw.adaptive.patterns import PatternTracker
    from picoclaw.events.types import Priority

log = logging.getLogger(__name__)


class DeliveryRouter:
    """
    Decides which channel (and peer_id) to use for a proactive/outbound message.

    Routing waterfall (in order):
    1. Explicit rules — RoutingRuleEngine.evaluate(context) → if matches, use rule's channel.
       - If action == "hold": defer (return None) unless urgency is in except_urgencies list.
       - If action == "route": use channel if available, else try fallback, else continue.
       - If action == "drop": return ("drop", "") sentinel.
    2. Urgency match — filter ChannelRegistry.channels_for_urgency(urgency_str).
    3. Availability filter — keep only channels where is_available(name) is True.
    4. Pattern preference — from PatternTracker, get preferred channel for current hour/day.
       If preferred channel is in the available set, use it first.
    5. Fallback — pick first available push-capable channel, or defer (return None).
    """

    def __init__(
        self,
        channel_registry: "ChannelRegistry",
        rule_engine: "RoutingRuleEngine | None" = None,
        pattern_tracker: "PatternTracker | None" = None,
        default_peer_ids: dict[str, str] | None = None,
    ) -> None:
        self._registry = channel_registry
        self._rule_engine = rule_engine
        self._pattern_tracker = pattern_tracker
        self._default_peer_ids: dict[str, str] = default_peer_ids or {}

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def route(
        self,
        message: str,
        urgency: "Priority",
        context: dict | None = None,
    ) -> tuple[str, str] | None:
        """
        Returns (channel_name, peer_id) or None to defer.
        Returns ("drop", "") if a "drop" rule matches.

        context: optional dict with event info:
          {"event": {"type": "...", "source": "...", "priority": "..."}}
        """
        urgency_str = self._priority_to_str(urgency)

        # ----------------------------------------------------------------
        # Step 1: Explicit rules
        # ----------------------------------------------------------------
        if self._rule_engine is not None:
            rule_context = self._build_rule_context(context)
            action = self._rule_engine.evaluate(rule_context)
            if action is not None:
                if action.action == "drop":
                    log.debug("DeliveryRouter: drop rule matched")
                    return ("drop", "")

                if action.action == "hold":
                    if urgency_str not in action.except_urgencies:
                        log.debug("DeliveryRouter: hold rule matched, deferring")
                        return None
                    # Urgency bypasses hold — fall through to waterfall
                    log.debug(
                        "DeliveryRouter: hold bypassed by urgency=%s", urgency_str
                    )

                elif action.action == "route":
                    # Try rule's channel first
                    if action.channel and self._registry.is_available(action.channel):
                        return self._resolve(action.channel)
                    # Try fallback
                    if action.fallback and self._registry.is_available(action.fallback):
                        return self._resolve(action.fallback)
                    # Neither available — continue waterfall
                    log.debug(
                        "DeliveryRouter: rule channel(s) unavailable, continuing waterfall"
                    )

        # ----------------------------------------------------------------
        # Step 2: Urgency match
        # ----------------------------------------------------------------
        candidates = [
            m.name for m in self._registry.channels_for_urgency(urgency_str)
        ]

        # ----------------------------------------------------------------
        # Step 3: Availability filter
        # ----------------------------------------------------------------
        available = [n for n in candidates if self._registry.is_available(n)]

        if not available:
            log.debug("DeliveryRouter: no available channels after urgency filter")
            return self._fallback_push_capable()

        # ----------------------------------------------------------------
        # Step 4: Pattern preference
        # ----------------------------------------------------------------
        if self._pattern_tracker is not None:
            now = datetime.datetime.now()
            preferred = self._pattern_tracker.get_preferred_channel(
                now.hour, now.weekday()
            )
            if preferred and preferred in available:
                log.debug(
                    "DeliveryRouter: pattern preferred channel=%s", preferred
                )
                return self._resolve(preferred)

        # ----------------------------------------------------------------
        # Step 5: Fallback — first available push-capable channel
        # ----------------------------------------------------------------
        return self._fallback_push_capable(available)

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _resolve(self, channel: str) -> tuple[str, str]:
        """Return (channel, peer_id), using default_peer_ids or '' placeholder."""
        peer_id = self._default_peer_ids.get(channel, "")
        return (channel, peer_id)

    def _fallback_push_capable(
        self, available: list[str] | None = None
    ) -> tuple[str, str] | None:
        """
        Pick the first push-capable channel that is also in *available*.
        If *available* is None, only use push_capable_channels that are available.
        Returns None to defer if nothing qualifies.
        """
        push_caps = [m.name for m in self._registry.push_capable_channels()]
        if available is not None:
            # Intersect: push-capable AND in the available set
            candidates = [n for n in push_caps if n in available]
        else:
            # No prior available list; check is_available directly
            candidates = [n for n in push_caps if self._registry.is_available(n)]

        if candidates:
            return self._resolve(candidates[0])

        log.debug("DeliveryRouter: no push-capable channel available, deferring")
        return None

    def _priority_to_str(self, urgency: "Priority") -> str:
        """Convert Priority enum to string name (lowercase)."""
        return urgency.name.lower()

    def _build_rule_context(self, context: dict | None) -> dict:
        """Build context dict for rule evaluation (adds time key)."""
        ctx: dict = {}
        if context:
            ctx.update(context)
        ctx["time"] = datetime.datetime.now()
        return ctx
