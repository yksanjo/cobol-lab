#!/usr/bin/env python3
"""Generate COL72.cbl with exact fixed-format columns.

Hazard: in fixed-format COBOL, columns 73-80 are the identification area
and are ignored by the compiler.  A digit placed there looks like part of
the code to a human reader but never runs.

The procedure line is built as:
    cols  1- 6 : sequence number area (spaces)
    cols  7-11 : indicator area (spaces)
    cols 12-72 : Area A/B source text, space padded
    cols 73-80 : identification area -> the single character "0"
"""

TARGET = "COMPUTE WS-TOTAL = 100 + 1"
START_COL = 12          # 1-based column where the statement begins
CODE_END = 72           # last column the compiler reads
ID_COL = 73             # first ignored column


def fixed_line(text, start_col=START_COL, code_end=CODE_END, ident=""):
    """Place `text` at `start_col`, pad with spaces to `code_end`, then `ident`."""
    prefix = " " * (start_col - 1)
    body = prefix + text
    if len(body) > code_end:
        raise ValueError("source text overflows column %d" % code_end)
    line = body.ljust(code_end) + ident
    return line


def main():
    lines = [
        fixed_line("IDENTIFICATION DIVISION."),
        fixed_line("PROGRAM-ID. COL72."),
        fixed_line("DATA DIVISION."),
        fixed_line("WORKING-STORAGE SECTION."),
        fixed_line("01 WS-TOTAL PIC 9(3)."),
        fixed_line("PROCEDURE DIVISION."),
        # The hazard line: "0" sits in column 73, outside the source area.
        fixed_line(TARGET, ident="0"),
        fixed_line('DISPLAY "TOTAL: " WS-TOTAL.'),
        fixed_line("STOP RUN."),
    ]

    hazard = lines[6]

    # --- assertions on the generated hazard line -------------------------
    assert hazard[ID_COL - 1] == "0", (
        "column 73 must be '0', got %r" % hazard[ID_COL - 1]
    )
    assert hazard[START_COL - 1:CODE_END] == TARGET.ljust(CODE_END - START_COL + 1), (
        "columns 12-72 must hold the statement, space padded"
    )
    # Columns 12-72 must contain no "0" after the final "1" of "100 + 1".
    code_area = hazard[START_COL - 1:CODE_END]
    tail = code_area[code_area.rindex("1") + 1:]
    assert "0" not in tail, "found a '0' in columns 12-72 after the '1': %r" % tail
    # A reader who reads column 73 as code sees "100 + 10".
    assert (code_area.rstrip() + hazard[ID_COL - 1]).endswith("100 + 10"), (
        "reader-visible text should end in '100 + 10'"
    )

    with open("COL72.cbl", "w", newline="\n") as fh:
        fh.write("\n".join(lines) + "\n")

    print("wrote COL72.cbl")
    print("hazard line (cols 12-72 | 73-80): %r | %r"
          % (hazard[START_COL - 1:CODE_END], hazard[CODE_END:]))


if __name__ == "__main__":
    main()
