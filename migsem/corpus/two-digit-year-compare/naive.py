"""Naive translation of YY2K.cbl."""
# Dates parsed with the language's date type, then compared.
from datetime import datetime
old = datetime.strptime("991231", "%y%m%d")
new = datetime.strptime("000101", "%y%m%d")
print("000101 AFTER 991231:  " + ("TRUE" if new > old else "FALSE"))
print("WINDOW 1960+50 000101: " + new.strftime("%Y%m%d"))
