"""Tests for the SAT quantum solver."""

import pytest

from quantumsolver import sat_quantum
from quantumsolver.app import app as flask_app

LONG_EXPR = " & ".join(
    [
        "(x1 | !x2 | x3)",
        "(!x1 | x3 | x1)",
        "(x2 | !x3 | x1)",
        "(!x3 | x4 | !x2 | x1)",
        "(!x4 | !x1)",
        "(x4 | x3 | !x1)",
    ]
)

# Bit strings that are NOT valid solutions to LONG_EXPR.
INVALID = {"0000", "0101", "0111", "1000", "1110"}


@pytest.fixture
def client():
    """Flask test client fixture."""
    flask_app.config["TESTING"] = True
    with flask_app.test_client() as c:
        yield c


def test_direct():
    """Solve directly and check that the answer is a valid satisfying assignment."""
    result = sat_quantum.solve({"boolexpr": LONG_EXPR})
    assert result["answer"] not in INVALID


def test_api(client):
    """POST to /sat-quantum and check that the answer is a valid satisfying assignment."""
    resp = client.post("/sat-quantum", json={"boolexpr": LONG_EXPR})
    assert resp.status_code == 200
    assert resp.json["answer"] not in INVALID


@pytest.mark.parametrize(
    "expr, bits",
    [
        ("(x0 & !x1)", "10"),
        ("(!x0 & x1)", "01"),
        ("(x0 & x1)", "11"),
        ("(!x0 & !x1)", "00"),
    ],
)
def test_one_solution_of_four_is_exact(expr, bits):
    """One marked item out of 4: one Grover round finds it every time (#23).

    The answer bit string is in the sorted variable order (x0 first)."""
    for _ in range(5):
        result = sat_quantum.solve({"boolexpr": expr})
        assert result["answer_bitstring"] == bits
    assert result["qasm"].count("gate_Phase_Oracle q[0],q[1];") == 1


def test_api_one_solution_of_four(client):
    """POST to /sat-quantum: (x0 & !x1) is always x0 = 1, x1 = 0 (#23)."""
    for _ in range(3):
        resp = client.post("/sat-quantum", json={"boolexpr": "(x0 & !x1)"})
        assert resp.status_code == 200
        assert resp.json["answer_bitstring"] == "10"
        assert resp.json["answer"] == "(x0:True,x1:False)"
