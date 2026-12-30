"""Tests for the SAT quantum solver."""

import itertools
import math
import re

import pytest
from qiskit.circuit.library.phase_oracle import PhaseOracleGate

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

# The five solutions of LONG_EXPR, x1 first.
SOLUTIONS = {"0000", "0001", "0111", "1010", "1110"}


@pytest.fixture
def client():
    """Flask test client fixture."""
    flask_app.config["TESTING"] = True
    with flask_app.test_client() as c:
        yield c


def test_direct():
    """Solve directly and check that the answer is a valid satisfying assignment."""
    result = sat_quantum.solve({"boolexpr": LONG_EXPR})
    assert result["answer_bitstring"] in SOLUTIONS


def test_api(client):
    """POST to /sat-quantum and check that the answer is a valid satisfying assignment."""
    resp = client.post("/sat-quantum", json={"boolexpr": LONG_EXPR})
    assert resp.status_code == 200
    assert resp.json["answer_bitstring"] in SOLUTIONS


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


@pytest.mark.parametrize(
    "items, marked, rounds",
    [
        (4, 1, 1),
        (8, 1, 2),
        (16, 1, 3),
        (8, 2, 1),
        (4, 2, 1),
        (4, 3, 0),
        (8, 4, 1),
        (8, 5, 0),
        (64, 4, 3),
        (4, 0, 0),
        (4, 4, 0),
        (2, 2, 0),
    ],
)
def test_grover_rounds_use_the_number_marked(items, marked, rounds):
    """floor(pi/4 * sqrt(N/M)), at least 1; none when M is 0 or over N/2 (#24)."""
    assert sat_quantum.grover_rounds(items, marked) == rounds


def oracle_calls(qasm):
    """How many times the circuit calls the oracle (one per Grover round)."""
    return sum(
        1 for line in qasm.splitlines() if line.startswith("gate_Phase_Oracle q[")
    )


def test_two_marked_of_eight_takes_one_round():
    """Unstructured Search (0,1,0,0,0,0,1,0): items 1 and 6 of 8 are marked.

    One round takes them to 100%; two rounds (the old count) mostly miss (#24).
    Each term names x0 first, so item 1 is 100 and item 6 is 011."""
    expr = "(x0 & !x1 & !x2) | (!x0 & x1 & x2)"
    for _ in range(5):
        result = sat_quantum.solve({"boolexpr": expr})
        assert result["answer_bitstring"] in {"100", "011"}
        assert oracle_calls(result["qasm"]) == 1


def test_two_marked_of_four_takes_one_round():
    """Unstructured Search (0,1,1,0): 2 of 4 marked, 1 round, about 50% (#24)."""
    result = sat_quantum.solve({"boolexpr": "(x0 & !x1) | (!x0 & x1)"})
    assert oracle_calls(result["qasm"]) == 1


def test_count_solutions():
    """M is counted from the expression's truth table (#24)."""
    for expr, count in [
        ("(x0 & ~x1)", 1),
        ("(x0 & ~x1) | (~x0 & x1)", 2),
        ("(x0 | x1)", 3),
        ("(x0 | ~x0)", 2),
        ("(x0 & ~x0)", 0),
        (LONG_EXPR.replace("!", "~"), 5),
    ]:
        names = sorted(set(re.findall(r"[A-Za-z0-9_]+", expr)))
        oracle = PhaseOracleGate(expr, var_order=names)
        assert sat_quantum.count_solutions(oracle.boolean_expression) == count


@pytest.mark.parametrize("expr", ["(x0 | !x0)", "(x0 & !x0)"])
def test_everything_or_nothing_marked_runs_no_round(expr):
    """No round helps when every assignment or none satisfies: just measure (#24)."""
    result = sat_quantum.solve({"boolexpr": expr})
    assert oracle_calls(result["qasm"]) == 0
    assert result["answer_bitstring"] in {"0", "1"}


def test_rounds_never_make_a_hit_less_likely():
    """For every M of N, the rounds chosen do at least as well as guessing."""
    for n in range(1, 9):
        items = 2**n
        for marked in range(1, items + 1):
            angle = math.asin(math.sqrt(marked / items))
            rounds = sat_quantum.grover_rounds(items, marked)
            hit = math.sin((2 * rounds + 1) * angle) ** 2
            assert hit >= marked / items - 1e-9, (items, marked, rounds)


def test_every_formula_on_three_variables_gets_a_solution():
    """All 255 satisfiable truth tables on 3 variables, 1 to 8 solutions."""
    rows = ["".join(bits) for bits in itertools.product("01", repeat=3)]
    for table in range(1, 256):
        marked = {row for i, row in enumerate(rows) if table >> i & 1}
        terms = [
            "("
            + " & ".join(f"x{v}" if b == "1" else f"!x{v}" for v, b in enumerate(row))
            + ")"
            for row in sorted(marked)
        ]
        result = sat_quantum.solve({"boolexpr": " | ".join(terms)})
        assert result["answer_bitstring"] in marked, terms


def test_pick_answer_prefers_a_solution_over_a_more_frequent_miss():
    """The most frequent outcome that satisfies wins; with none, the most frequent."""
    expr = PhaseOracleGate("x0 & ~x1", var_order=["x0", "x1"]).boolean_expression
    # Qiskit writes x1 first, so "01" is x0 = 1, x1 = 0.
    assert sat_quantum.pick_answer({"11": 600, "01": 424}, expr) == "10"
    assert sat_quantum.pick_answer({"10": 600, "11": 424}, expr) == "01"
