"""Naive translation of OVPUNCH.cbl."""
# The record field is written with str() and read back with int().
amt = -123
print(f"VALUE: {amt}")
print(f"BYTES: {amt:03d}")
amt = 123
print(f"BYTES: {amt:03d}")
