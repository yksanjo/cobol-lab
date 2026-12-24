"""Naive translation of INTPREC.cbl."""
# COMPUTE becomes float arithmetic, formatted to 2 decimals at the end.
a, b, c = 100.0, 3.0, 3.0
x = a / b * c
y = a * c / b
q = a / b
q = q * c
print(f"A / B * C: {x:6.2f}")
print(f"A * C / B: {y:6.2f}")
print(f"TWO STEPS: {q:6.2f}")
