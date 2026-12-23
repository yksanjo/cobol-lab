"""Naive translation of SPACEPAD.cbl."""
# PIC X(6) VALUE "ABC" becomes a fixed-width string padded to 6.
code = "ABC".ljust(6)
short = "ABC".ljust(3)
print("FIELD = LITERAL: " + ("TRUE" if code == "ABC" else "FALSE"))
print("X(6) = X(3):     " + ("TRUE" if code == short else "FALSE"))
