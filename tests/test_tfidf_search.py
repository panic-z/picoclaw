import pytest
from picoclaw.memory.search import TFIDFSearch


@pytest.fixture
def search():
    return TFIDFSearch()


def test_tokenize_lowercases_and_splits(search):
    tokens = search.tokenize("Hello World")
    assert "hello" in tokens
    assert "world" in tokens


def test_tokenize_removes_punctuation(search):
    tokens = search.tokenize("Hello, world!")
    assert "hello" in tokens
    assert "world" in tokens
    assert "," not in tokens


def test_tokenize_removes_stopwords(search):
    tokens = search.tokenize("the cat sat on the mat")
    assert "the" not in tokens
    assert "on" not in tokens
    assert "cat" in tokens
    assert "mat" in tokens


def test_compute_tfidf_returns_scores(search):
    corpus = [["cat", "sat"], ["dog", "ran"], ["cat", "ran"]]
    vec = search.compute_tfidf(["cat", "sat"], corpus)
    assert "cat" in vec
    assert "sat" in vec
    assert vec["sat"] > vec["cat"]  # "sat" is more unique than "cat"


def test_cosine_similarity_identical(search):
    vec = {"cat": 0.5, "sat": 0.3}
    assert search.cosine_similarity(vec, vec) == pytest.approx(1.0)


def test_cosine_similarity_orthogonal(search):
    vec_a = {"cat": 1.0}
    vec_b = {"dog": 1.0}
    assert search.cosine_similarity(vec_a, vec_b) == pytest.approx(0.0)


def test_cosine_similarity_empty(search):
    assert search.cosine_similarity({}, {"cat": 1.0}) == pytest.approx(0.0)


def test_search_returns_ranked_results(search):
    docs = [
        "the cat sat on the mat",
        "dogs are great pets",
        "cats and dogs are animals",
    ]
    results = search.search("cat", docs, top_k=3)
    assert len(results) > 0
    assert results[0][0] == 0  # "the cat sat on the mat" should rank first


def test_search_empty_corpus(search):
    results = search.search("cat", [], top_k=5)
    assert results == []


def test_mmr_rerank_returns_top_k(search):
    docs = [
        "cat sat mat",
        "cat sat mat",  # near-duplicate of doc 0
        "dog ran fast",
    ]
    initial = [(0, 0.9), (1, 0.85), (2, 0.5)]
    reranked = search.mmr_rerank(initial, docs, lambda_=0.7, top_k=2)
    assert len(reranked) == 2
    indices = [idx for idx, _ in reranked]
    assert indices[0] == 0   # highest-scoring always selected first
    # Doc 1 is near-duplicate of doc 0; MMR should prefer diverse doc 2
    assert 2 in indices
    assert 1 not in indices


def test_mmr_rerank_empty(search):
    assert search.mmr_rerank([], [], top_k=5) == []
