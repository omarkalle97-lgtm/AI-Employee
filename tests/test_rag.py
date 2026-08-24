from app.rag import cosine_similarity, select_relevant_chunks, split_knowledge


def test_split_knowledge_uses_company_sections() -> None:
    text = "اسم الشركة: مثال\n\nالخدمات:\n- تصميم مواقع\n\nالأسعار:\n- 100 كرونة"

    assert split_knowledge(text) == [
        "اسم الشركة: مثال",
        "الخدمات:\n- تصميم مواقع",
        "الأسعار:\n- 100 كرونة",
    ]


def test_retrieval_selects_the_most_relevant_information() -> None:
    chunks = [
        {"text": "الأسعار: تصميم الموقع 15,000 كرونة", "embedding": [1.0, 0.0]},
        {"text": "ساعات العمل: من 09:00 إلى 17:00", "embedding": [0.0, 1.0]},
        {"text": "وسائل التواصل: hello@example.com", "embedding": [-1.0, 0.0]},
    ]

    result = select_relevant_chunks(
        [0.99, 0.1],
        chunks,
        top_k=1,
        min_similarity=0.5,
    )

    assert result == ["الأسعار: تصميم الموقع 15,000 كرونة"]


def test_retrieval_returns_no_context_below_threshold() -> None:
    chunks = [{"text": "الأسعار", "embedding": [1.0, 0.0]}]

    result = select_relevant_chunks(
        [0.0, 1.0],
        chunks,
        min_similarity=0.5,
    )

    assert result == []


def test_cosine_similarity_rejects_different_dimensions() -> None:
    try:
        cosine_similarity([1.0], [1.0, 0.0])
    except ValueError as exc:
        assert str(exc) == "Embedding vectors must have the same dimensions."
    else:
        raise AssertionError("Expected mismatched vectors to raise ValueError")
