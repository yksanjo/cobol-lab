       IDENTIFICATION DIVISION.
       PROGRAM-ID. ROUNDNEG.
       DATA DIVISION.
       WORKING-STORAGE SECTION.
       01 WS-NEG       PIC S9V9  VALUE -2.5.
       01 WS-POS       PIC S9V9  VALUE 2.5.
       01 WS-RATE      PIC 9V999 VALUE 0.125.
       01 WS-R1        PIC S9.
       01 WS-R2        PIC S9.
       01 WS-R3        PIC 9V99.
       01 WS-T1        PIC S9.
       01 WS-O1        PIC -9.
       01 WS-O3        PIC 9.99.
       PROCEDURE DIVISION.
           COMPUTE WS-R1 ROUNDED = WS-NEG
           COMPUTE WS-R2 ROUNDED = WS-POS
           COMPUTE WS-R3 ROUNDED = WS-RATE
           COMPUTE WS-T1 = WS-NEG
           MOVE WS-R1 TO WS-O1
           DISPLAY "ROUNDED -2.5:  " WS-O1
           MOVE WS-R2 TO WS-O1
           DISPLAY "ROUNDED  2.5:  " WS-O1
           MOVE WS-R3 TO WS-O3
           DISPLAY "ROUNDED 0.125: " WS-O3
           MOVE WS-T1 TO WS-O1
           DISPLAY "PLAIN   -2.5:  " WS-O1
           STOP RUN.
