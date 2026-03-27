import math
import re

STOPWORDS = {
    "a", "an", "the", "and", "or", "but", "in", "on", "at", "to", "for",
    "of", "with", "by", "from", "is", "are", "was", "were", "be", "been",
    "have", "has", "had", "do", "does", "did", "will", "would", "could",
    "should", "may", "might", "shall", "can", "it", "its", "this", "that",
    "these", "those", "i", "you", "he", "she", "we", "they", "me", "him",
    "her", "us", "them", "my", "your", "his", "our", "their",
}


class TFIDFSearch:
    """TF-IDF search with MMR re-ranking."""

    def tokenize(self, text: str) -> list[str]:
        """Tokenize text: lowercase, split on non-alphanumeric, remove stopwords."""
        words = re.split(r"[^a-z0-9]+", text.lower())
        return [w for w in words if w and w not in STOPWORDS]

    def compute_tfidf(
        self,
        tokens: list[str],
        corpus: list[list[str]],
    ) -> dict[str, float]:
        """Compute TF-IDF vector for tokens against a corpus."""
        if not tokens or not corpus:
            return {}

        tf: dict[str, float] = {}
        for token in tokens:
            tf[token] = tf.get(token, 0) + 1
        total = len(tokens)
        tf = {t: count / total for t, count in tf.items()}

        num_docs = len(corpus)
        idf: dict[str, float] = {}
        for token in tf:
            docs_with_term = sum(1 for doc in corpus if token in doc)
            idf[token] = math.log((num_docs + 1) / (docs_with_term + 1)) + 1

        return {token: tf[token] * idf[token] for token in tf}

    def cosine_similarity(
        self,
        vec_a: dict[str, float],
        vec_b: dict[str, float],
    ) -> float:
        """Compute cosine similarity between two TF-IDF vectors."""
        if not vec_a or not vec_b:
            return 0.0
        dot = sum(vec_a.get(k, 0.0) * vec_b.get(k, 0.0) for k in vec_a)
        norm_a = math.sqrt(sum(v * v for v in vec_a.values()))
        norm_b = math.sqrt(sum(v * v for v in vec_b.values()))
        if norm_a == 0 or norm_b == 0:
            return 0.0
        return dot / (norm_a * norm_b)

    def search(
        self,
        query: str,
        documents: list[str],
        top_k: int = 10,
    ) -> list[tuple[int, float]]:
        """Search documents, return (index, score) pairs sorted by score."""
        if not documents:
            return []

        tokenized_docs = [self.tokenize(doc) for doc in documents]
        query_tokens = self.tokenize(query)
        if not query_tokens:
            return []

        query_vec = self.compute_tfidf(query_tokens, tokenized_docs)

        results = []
        for idx, doc_tokens in enumerate(tokenized_docs):
            if not doc_tokens:
                continue
            doc_vec = self.compute_tfidf(doc_tokens, tokenized_docs)
            score = self.cosine_similarity(query_vec, doc_vec)
            if score > 0:
                results.append((idx, score))

        results.sort(key=lambda x: x[1], reverse=True)
        return results[:top_k]

    def mmr_rerank(
        self,
        results: list[tuple[int, float]],
        documents: list[str],
        lambda_: float = 0.7,
        top_k: int = 5,
    ) -> list[tuple[int, float]]:
        """Re-rank results using Maximal Marginal Relevance for diversity.

        MMR score = lambda * relevance - (1 - lambda) * max_similarity_to_selected

        Pre-computes all document vectors once against the same corpus so that
        inter-document similarities are in the same vector space as the initial
        relevance scores.
        """
        if not results:
            return []

        # Tokenize in the same order as results; corpus = these tokenized docs
        result_indices = [orig_idx for orig_idx, _ in results]
        corpus = [self.tokenize(documents[orig_idx]) for orig_idx in result_indices]

        # Pre-compute all TF-IDF vectors once against the same corpus
        doc_vecs: dict[int, dict[str, float]] = {}
        for orig_idx, tokens in zip(result_indices, corpus):
            doc_vecs[orig_idx] = self.compute_tfidf(tokens, corpus) if tokens else {}

        scores = {orig_idx: score for orig_idx, score in results}

        selected: list[tuple[int, float]] = []
        remaining = list(results)

        while remaining and len(selected) < top_k:
            best_orig_idx = None
            best_mmr = -float("inf")

            for orig_idx, rel_score in remaining:
                if not selected:
                    mmr = rel_score
                else:
                    max_sim = max(
                        self.cosine_similarity(doc_vecs[orig_idx], doc_vecs[sel_idx])
                        for sel_idx, _ in selected
                    )
                    mmr = lambda_ * rel_score - (1 - lambda_) * max_sim

                if mmr > best_mmr:
                    best_mmr = mmr
                    best_orig_idx = orig_idx

            if best_orig_idx is not None:
                selected.append((best_orig_idx, scores[best_orig_idx]))
                remaining = [(idx, s) for idx, s in remaining if idx != best_orig_idx]

        return selected
