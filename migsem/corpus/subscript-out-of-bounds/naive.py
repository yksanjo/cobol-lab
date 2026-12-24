"""Naive translation of SUBOOB.cbl."""
# OCCURS 3 becomes a list of 3; the next field is a separate variable.
fee = [10, 10, 10]
limit = 500
i = 4
fee[i - 1] = 999
print(f"LIMIT: {limit:03d}")
