       IDENTIFICATION DIVISION.
       PROGRAM-ID. NDNUM.
       DATA DIVISION.
       WORKING-STORAGE SECTION.
       01 WS-RAW       PIC X(12).
       01 WS-AMT REDEFINES WS-RAW
                       PIC S9(9)V99 SIGN IS LEADING SEPARATE.
       01 WS-BAL       PIC S9(9)V99 VALUE 10000.00.
       01 WS-OUT       PIC -9(9).99.
       PROCEDURE DIVISION.
      * the bytes a READ would put there: a human reads "1.00"
           MOVE "000000001.00" TO WS-RAW
           COMPUTE WS-BAL = WS-BAL - WS-AMT
           MOVE WS-BAL TO WS-OUT
           DISPLAY "RAW: " WS-RAW
           DISPLAY "BAL: " WS-OUT
           STOP RUN.
