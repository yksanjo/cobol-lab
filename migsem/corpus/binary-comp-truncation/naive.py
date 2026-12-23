"""Naive translation of BINTRUNC.cbl."""
# PIC 9(4) COMP becomes a Python int (or a Java int/short): no truncation.
ctr = 9999
ctr += 1
big = 12345
print(f"9999 + 1: {ctr:05d}")
print(f"12345:    {big:05d}")
