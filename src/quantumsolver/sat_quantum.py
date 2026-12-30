#!/usr/bin/env python3

"""This is a quantum solver for the SAT problem. It accepts a boolean
expression and finds a set of subsitutions for the variables that
produces a true result of the expression using Grover's algorithm.
"""

import argparse
import itertools
import math
import re

import requests
from qiskit import QuantumCircuit, qasm2
from qiskit.circuit.library import grover_operator
from qiskit.circuit.library.phase_oracle import PhaseOracleGate
from qiskit.primitives import StatevectorSampler


def grover_rounds(items, marked):
    """The number of Grover rounds for `marked` solutions of `items`.

    floor(pi/4 * sqrt(N/M)), at least 1. Rounding up overshoots: on 2 qubits
    with one solution it gives 2 rounds, which spins it back to a 25% chance
    (#23). Ignoring M overshoots too: 2 of 8 marked need 1 round, not 2 (#24).
    With nothing marked no round helps, so none is run. With more than half
    marked a round makes a hit less likely (3 of 4 marked: from 75% to 0%), so
    none is run either.
    """
    if marked == 0 or 2 * marked > items:
        return 0
    return max(1, math.floor(math.pi / 4 * math.sqrt(items / marked)))


def count_solutions(expression):
    """The number of assignments that satisfy a qiskit BooleanExpression."""
    return sum(
        1
        for assignment in itertools.product((False, True), repeat=expression.num_bits)
        if expression.simulate(assignment)
    )


def pick_answer(counts, expression):
    """The answer to give for the measured `counts` (qiskit bit string -> shots).

    The outcome measured most often that satisfies `expression`, or simply the
    one measured most often when none does. Grover's algorithm only makes a
    solution likely, so its answer is checked before it is trusted.

    Qiskit bit strings are big-endian (qubit n-1 leftmost). The answer is
    reversed, so index 0 is qubit 0, the first variable.
    """
    outcomes = [bits[::-1] for bits in sorted(counts, key=counts.get, reverse=True)]
    return next((bits for bits in outcomes if expression.simulate(bits)), outcomes[0])


def solve(data):
    """Solve a SAT expression using a quantum circuit"""

    # Redux's expressions are -almost- completely compatible,
    # just substitute '!' for '~'.
    expr = data["boolexpr"].replace("!", "~")

    # Extract variable names sorted lexicographically so results can be
    # paired with variable names correctly at the end.
    expr_vars = sorted(list(set(re.findall(r"[A-Za-z0-9_]+", expr))))

    oracle = PhaseOracleGate(expr, var_order=expr_vars)
    n_qubits = oracle.num_qubits

    # Wrap oracle gate in a circuit for grover_operator (function API, no
    # deprecated GroverOperator class).
    oracle_circuit = QuantumCircuit(n_qubits)
    oracle_circuit.append(oracle, range(n_qubits))
    grover_op = grover_operator(oracle_circuit)

    # How many of the N assignments satisfy the expression, counted classically
    # from its truth table (the oracle's synthesis walks the same table).
    marked = count_solutions(oracle.boolean_expression)
    iterations = grover_rounds(2**n_qubits, marked)

    circuit = QuantumCircuit(n_qubits, n_qubits)
    circuit.h(range(n_qubits))
    for _ in range(iterations):
        circuit.compose(grover_op, inplace=True)
    circuit.measure(range(n_qubits), range(n_qubits))

    counts = StatevectorSampler().run([circuit]).result()[0].data.c.get_counts()

    best_guess = pick_answer(counts, oracle.boolean_expression)
    r = [f"{expr_vars[i]}:{best_guess[i] == '1'}" for i in range(len(expr_vars))]
    r = f"({','.join(r)})"
    return {
        "answer": r,
        "answer_bitstring": best_guess,
        "qasm": qasm2.dumps(circuit),
    }


def tryit(url, expr, expected_set, show_circuits=False):
    """Helper function to test the solver."""

    data = {"boolexpr": expr}
    if url is None:
        solution = solve(data)
    else:
        req = requests.post(url, json=data, timeout=5)
        solution = req.json()

    answer = solution["answer_bitstring"]
    assert (
        answer in expected_set
    ), f"Failed for data={data}, {answer} not in {expected_set}"

    if show_circuits and "qasm" in solution:
        print(f"// Deutsch-Jozsa circuit for input {data}:")
        print(solution["qasm"])


def main():
    """Main function to run the tests locally or on a server."""
    parser = argparse.ArgumentParser(description="Deutsch Classical Solver")
    parser.add_argument(
        "--baseurl",
        type=str,
        default=None,
        help="Base URL for the solver to test against.",
    )
    parser.add_argument(
        "--endpoint",
        type=str,
        default="sat-quantum",
        help="Endpoint for the solver.",
    )
    parser.add_argument(
        "--show-circuits",
        action="store_true",
        help="Show the generated quantum circuits.",
    )

    args = parser.parse_args()
    url = None
    if parser.parse_args().baseurl is not None:
        url = f"{args.baseurl}/{args.endpoint}"

    longexpr = (
        "(x1 | !x2 | x3)",
        "(!x1 | x3 | x1)",
        "(x2 | !x3 | x1)",
        "(!x3 | x4 | !x2 | x1)",
        "(!x4 | !x1)",
        "(x4 | x3 | !x1)",
    )
    tryit(
        url,
        " & ".join(longexpr),
        {"0000", "0001", "0111", "1010", "1110"},
        args.show_circuits,
    )

    if url is None:
        url = "local"
    print(f"All tests passed ({url})")


if __name__ == "__main__":
    main()
