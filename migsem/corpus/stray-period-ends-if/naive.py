"""Naive translation of STRAYDOT.cbl."""
# Statements nested by indentation, as the source is laid out.
bal, fee = 500, 0
if bal < 100:
    print("LOW BALANCE")
    fee = 25
print(f"FEE: {fee:03d}")
