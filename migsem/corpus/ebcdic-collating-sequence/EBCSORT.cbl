       IDENTIFICATION DIVISION.
       PROGRAM-ID. EBCSORT.
       ENVIRONMENT DIVISION.
       CONFIGURATION SECTION.
       OBJECT-COMPUTER. MAINFRAME
           PROGRAM COLLATING SEQUENCE IS EBC.
       SPECIAL-NAMES.
           ALPHABET EBC IS EBCDIC.
       DATA DIVISION.
       WORKING-STORAGE SECTION.
       01 WS-DIGIT     PIC X VALUE "9".
       01 WS-UPPER     PIC X VALUE "Z".
       01 WS-LOWER     PIC X VALUE "a".
       PROCEDURE DIVISION.
           IF WS-DIGIT > WS-UPPER
               DISPLAY "9 > Z: TRUE"
           ELSE
               DISPLAY "9 > Z: FALSE"
           END-IF
           IF WS-LOWER < WS-UPPER
               DISPLAY "a < Z: TRUE"
           ELSE
               DISPLAY "a < Z: FALSE"
           END-IF
           STOP RUN.
