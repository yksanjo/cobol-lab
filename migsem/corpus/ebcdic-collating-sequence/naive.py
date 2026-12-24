"""Naive translation of EBCSORT.cbl."""
# Character comparisons become native string comparisons (ASCII/Unicode).
digit, upper, lower = "9", "Z", "a"
print("9 > Z: " + ("TRUE" if digit > upper else "FALSE"))
print("a < Z: " + ("TRUE" if lower < upper else "FALSE"))
