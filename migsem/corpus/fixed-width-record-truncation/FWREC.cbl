       IDENTIFICATION DIVISION.
       PROGRAM-ID. FWREC.
       ENVIRONMENT DIVISION.
       INPUT-OUTPUT SECTION.
       FILE-CONTROL.
           SELECT TXN-FILE ASSIGN TO "input/txn.dat"
               ORGANIZATION IS LINE SEQUENTIAL
               FILE STATUS IS WS-FS.
       DATA DIVISION.
       FILE SECTION.
       FD  TXN-FILE.
       01  TXN-REC.
           05  TXN-ID          PIC X(4).
           05  TXN-AMT         PIC 9(6).
       WORKING-STORAGE SECTION.
       01  WS-FS               PIC XX.
       PROCEDURE DIVISION.
       MAIN-PARA.
           OPEN INPUT TXN-FILE
           READ TXN-FILE
               AT END DISPLAY "EOF"
           END-READ
           DISPLAY "ID: " TXN-ID " AMT: " TXN-AMT " STATUS: " WS-FS
           CLOSE TXN-FILE
           STOP RUN.
