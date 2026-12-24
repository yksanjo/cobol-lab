"""Ledger realm: attacks shaped as transfer graphs, judged by money conservation.

The single-record attacker (attacker.py) asks "does the bank accept this one
record?". This realm asks a different question: "after a whole batch, does
the bank's ledger still add up?"

A batch is a directed multigraph over accounts - one edge per transaction.
Its shape (self-loops, cycles, fan-out past a balance, edges that overflow a
PIC field) is the attack. The verdict comes from comparing the bank against a
reference ledger that does the arithmetic correctly.

    topology.py   graph features and the motif label for a batch
    reference.py  the correct bank: running balances, all checks
    runner.py     run a COBOL binary on a batch, parse it, diff vs reference
    agent.py      the attacker loop, with an LLM backend or a virtual one
"""
