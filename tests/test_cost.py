"""Cost estimation unit tests."""
from app.services.cost import PRICE_TABLE, estimate_cost, get_price


def test_exact_match():
    price = get_price("gpt-4o")
    assert price is not None
    assert price.input_per_million == 2.50
    assert price.display_name == "GPT-4o"


def test_substring_match():
    # doubao-seed-1.6-flash should match doubao-seed-1.6-flash
    price = get_price("doubao-seed-1.6-flash-250715")
    assert price is not None
    assert "Doubao" in price.display_name


def test_unknown_model_fallback():
    price = get_price("some-random-model-xyz")
    assert price is None  # get_price returns None; estimate_cost falls back internally


def test_estimate_cost_exact():
    # gpt-4o: $2.5/M input, $10/M output
    # 1000 input + 500 output = 2.5*0.001 + 10*0.0005 = 0.0025 + 0.005 = 0.0075
    cost = estimate_cost("gpt-4o", 1000, 500)
    assert abs(cost - 0.0075) < 1e-6


def test_estimate_cost_unknown_fallback():
    # Unknown model falls back to gpt-4o-mini ($0.15/M input, $0.60/M output)
    # 1000 input + 500 output = 0.15*0.001 + 0.60*0.0005 = 0.00015 + 0.0003 = 0.00045
    cost = estimate_cost("unknown-model", 1000, 500)
    expected = PRICE_TABLE["gpt-4o-mini"].estimate(1000, 500)
    assert abs(cost - expected) < 1e-9


def test_price_table_has_major_providers():
    """The price table should cover at least the major providers."""
    names = set(PRICE_TABLE.keys())
    assert any("gpt" in n for n in names)
    assert any("claude" in n for n in names)
    assert any("doubao" in n for n in names)
