from scripts.api_types import TARGET, generated


def test_the_types_of_the_page_are_those_of_the_api() -> None:
    assert TARGET.read_text(encoding="utf-8") == generated(), "run: python -m scripts.api_types"
