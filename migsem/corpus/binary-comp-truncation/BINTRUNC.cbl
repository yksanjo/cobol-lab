       IDENTIFICATION DIVISION.
       PROGRAM-ID. BINTRUNC.
       DATA DIVISION.
       WORKING-STORAGE SECTION.
       01 WS-CTR       PIC 9(4) COMP VALUE 9999.
       01 WS-BIG       PIC 9(4) COMP.
       01 WS-OUT       PIC 9(5).
       PROCEDURE DIVISION.
           ADD 1 TO WS-CTR
           COMPUTE WS-BIG = 12345
           MOVE WS-CTR TO WS-OUT
           DISPLAY "9999 + 1: " WS-OUT
           MOVE WS-BIG TO WS-OUT
           DISPLAY "12345:    " WS-OUT
           STOP RUN.
