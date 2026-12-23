       IDENTIFICATION DIVISION.
       PROGRAM-ID. SPACEPAD.
       DATA DIVISION.
       WORKING-STORAGE SECTION.
       01 WS-CODE      PIC X(6) VALUE "ABC".
       01 WS-SHORT     PIC X(3) VALUE "ABC".
       PROCEDURE DIVISION.
           IF WS-CODE = "ABC"
               DISPLAY "FIELD = LITERAL: TRUE"
           ELSE
               DISPLAY "FIELD = LITERAL: FALSE"
           END-IF
           IF WS-CODE = WS-SHORT
               DISPLAY "X(6) = X(3):     TRUE"
           ELSE
               DISPLAY "X(6) = X(3):     FALSE"
           END-IF
           STOP RUN.
