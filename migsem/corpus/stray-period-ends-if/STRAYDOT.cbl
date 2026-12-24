       IDENTIFICATION DIVISION.
       PROGRAM-ID. STRAYDOT.
       DATA DIVISION.
       WORKING-STORAGE SECTION.
       01 WS-BAL       PIC 9(5) VALUE 500.
       01 WS-FEE       PIC 9(3) VALUE 0.
       PROCEDURE DIVISION.
       MAIN-PARA.
           IF WS-BAL < 100
               DISPLAY "LOW BALANCE".
               MOVE 25 TO WS-FEE
           DISPLAY "FEE: " WS-FEE
           STOP RUN.
