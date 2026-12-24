       IDENTIFICATION DIVISION.
       PROGRAM-ID. INTPREC.
       DATA DIVISION.
       WORKING-STORAGE SECTION.
       01 WS-A         PIC 9(3)V99 VALUE 100.
       01 WS-B         PIC 9(3)V99 VALUE 3.
       01 WS-C         PIC 9(3)V99 VALUE 3.
       01 WS-X         PIC 9(3)V99.
       01 WS-Y         PIC 9(3)V99.
       01 WS-Q         PIC 9(3)V99.
       01 WS-OUT       PIC ZZ9.99.
       PROCEDURE DIVISION.
           COMPUTE WS-X = WS-A / WS-B * WS-C
           COMPUTE WS-Y = WS-A * WS-C / WS-B
           DIVIDE WS-A BY WS-B GIVING WS-Q
           MULTIPLY WS-C BY WS-Q
           MOVE WS-X TO WS-OUT
           DISPLAY "A / B * C: " WS-OUT
           MOVE WS-Y TO WS-OUT
           DISPLAY "A * C / B: " WS-OUT
           MOVE WS-Q TO WS-OUT
           DISPLAY "TWO STEPS: " WS-OUT
           STOP RUN.
