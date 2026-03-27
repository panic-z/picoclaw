"""
Lightweight heuristic sentiment / engagement scorer.
No LLM required — pure keyword and structural heuristics.
"""

from __future__ import annotations


class SentimentSignal:
    """
    Lightweight heuristic mood/engagement scorer. No LLM required.

    Returns a float -1.0 (disengaged/frustrated) to +1.0 (engaged/receptive).
    """

    BACKOFF_KEYWORDS: frozenset[str] = frozenset(
        {
            "busy",
            "later",
            "not now",
            "stop",
            "quiet",
            "brb",
            "gtg",
            "leave me alone",
            "not interested",
            "go away",
            "shh",
        }
    )

    DISMISSIVE_REPLIES: frozenset[str] = frozenset(
        {
            "ok",
            "k",
            "fine",
            "sure",
            "yeah",
            "yep",
            "nope",
            "no",
            "yes",
            "uh",
            "hmm",
            "meh",
        }
    )

    ENGAGEMENT_KEYWORDS: frozenset[str] = frozenset(
        {
            "interesting",
            "tell me more",
            "explain",
            "why",
            "how",
            "what",
            "great",
            "awesome",
            "love",
            "perfect",
            "yes please",
            "go on",
        }
    )

    def score(
        self,
        message: str,
        *,
        avg_length: float | None = None,
        avg_latency: float | None = None,
        current_latency: float | None = None,
    ) -> float:
        """
        Score the message. Combines multiple heuristics, clamps to [-1, 1].

        Heuristics applied in order, each contributes to a running sum:
        1. Backoff keyword check: any keyword in message → -0.8
        2. Dismissive single-word reply: strip/lower exact match → -0.3
        3. Message length delta: if avg_length provided and len < 0.5*avg → -0.2
        4. Response latency: if avg_latency and current > 2*avg_latency → -0.2
        5. Engagement keyword: any keyword in message.lower() → +0.4
        6. Multi-sentence or question (≥2 sentences OR ends with ?) → +0.2
        7. Long message (> 1.5*avg_length if provided, else > 200 chars) → +0.1
        """
        total = 0.0
        lower = message.lower()

        # 1. Backoff keywords
        if self.is_backoff(message):
            total -= 0.8

        # 2. Dismissive single-word/phrase reply
        if self.is_dismissive(message):
            total -= 0.3

        # 3. Short message relative to average
        if avg_length is not None and len(message) < 0.5 * avg_length:
            total -= 0.2

        # 4. High response latency
        if avg_latency is not None and current_latency is not None:
            if current_latency > 2 * avg_latency:
                total -= 0.2

        # 5. Engagement keywords
        if any(kw in lower for kw in self.ENGAGEMENT_KEYWORDS):
            total += 0.4

        # 6. Multi-sentence or question follow-up
        sentences = [s.strip() for s in message.replace("!", ".").split(".") if s.strip()]
        has_two_sentences = len(sentences) >= 2
        ends_with_question = message.rstrip().endswith("?")
        if has_two_sentences or ends_with_question:
            total += 0.2

        # 7. Long message
        if avg_length is not None:
            if len(message) > 1.5 * avg_length:
                total += 0.1
        elif len(message) > 200:
            total += 0.1

        return max(-1.0, min(1.0, total))

    def is_backoff(self, message: str) -> bool:
        """True if message contains a backoff keyword (case-insensitive)."""
        lower = message.lower()
        return any(kw in lower for kw in self.BACKOFF_KEYWORDS)

    def is_dismissive(self, message: str) -> bool:
        """True if message (stripped, lowered) is a single dismissive word/phrase."""
        return message.strip().lower() in self.DISMISSIVE_REPLIES

    def is_engaged(self, message: str) -> bool:
        """True if message contains engagement keywords OR has ≥2 sentences."""
        lower = message.lower()
        if any(kw in lower for kw in self.ENGAGEMENT_KEYWORDS):
            return True
        sentences = [s.strip() for s in message.replace("!", ".").split(".") if s.strip()]
        return len(sentences) >= 2
