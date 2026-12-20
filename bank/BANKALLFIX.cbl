       IDENTIFICATION DIVISION.
       PROGRAM-ID. BANKALLFIX.
      *--------------------------------------------------------------
      * Batch bank. Reads ACCOUNTS.DAT and TXNS.DAT, writes RESULTS.DAT.
      *
      * DEFENDER VERSION. All four planted bugs are fixed:
      *   1. Negative amount rejected (IF TXN-AMOUNT NOT > 0)
      *   2. STRING has ON OVERFLOW, so truncation is detected
      *   3. TXN-FROM must match the signed-on user in SESSION.DAT
      *   4. TXN-TO-RAW must have no non-space characters past position 8
      *      (86-byte layout, same as BANKTRUNC.cbl)
      *--------------------------------------------------------------
       ENVIRONMENT DIVISION.
       INPUT-OUTPUT SECTION.
       FILE-CONTROL.
           SELECT ACCT-FILE ASSIGN TO "ACCOUNTS.DAT"
               ORGANIZATION IS LINE SEQUENTIAL.
           SELECT TXN-FILE ASSIGN TO "TXNS.DAT"
               ORGANIZATION IS LINE SEQUENTIAL.
           SELECT RES-FILE ASSIGN TO "RESULTS.DAT"
               ORGANIZATION IS LINE SEQUENTIAL.
           SELECT SESS-FILE ASSIGN TO "SESSION.DAT"
               ORGANIZATION IS LINE SEQUENTIAL.

       DATA DIVISION.
       FILE SECTION.
       FD  ACCT-FILE.
       01  ACCT-REC.
           05 ACCT-ID       PIC X(8).
           05 ACCT-NAME     PIC X(20).
           05 ACCT-BALANCE  PIC 9(9)V99.

       FD  TXN-FILE.
       01  TXN-REC.
           05 TXN-FROM      PIC X(8).
           05 TXN-TO        PIC X(8).
           05 TXN-AMOUNT    PIC S9(9)V99 SIGN IS LEADING SEPARATE.
           05 TXN-NOTE      PIC X(40).
           05 TXN-TO-RAW    PIC X(12).
           05 TXN-CORRIDOR  PIC X(6).

       FD  RES-FILE.
       01  RES-REC          PIC X(120).

       FD  SESS-FILE.
       01  SESS-REC.
           05 SESS-USER     PIC X(8).

       WORKING-STORAGE SECTION.
       01  WS-EOF           PIC X VALUE "N".
       01  WS-FOUND-FROM    PIC X VALUE "N".
       01  WS-FOUND-TO      PIC X VALUE "N".
       01  WS-FROM-BAL      PIC S9(9)V99 VALUE 0.
       01  WS-TO-BAL        PIC S9(9)V99 VALUE 0.
       01  WS-NOTE          PIC X(40) VALUE SPACES.
       01  WS-BAL-OUT       PIC 9(9)V99 VALUE 0.
       01  WS-MSG           PIC X(120) VALUE SPACES.
       01  WS-COUNT         PIC 9(5) VALUE 0.
       01  WS-SIGNED-ON     PIC X(8) VALUE SPACES.
       01  WS-OVERFLOW      PIC X VALUE "N".
       01  WS-TO-OVERFLOW   PIC X VALUE "N".

       PROCEDURE DIVISION.
       MAIN-PARA.
           OPEN INPUT ACCT-FILE
           OPEN INPUT TXN-FILE
           OPEN OUTPUT RES-FILE
           PERFORM READ-SESSION

           PERFORM UNTIL WS-EOF = "Y"
               READ TXN-FILE
                   AT END MOVE "Y" TO WS-EOF
                   NOT AT END
                       PERFORM PROCESS-TXN
               END-READ
           END-PERFORM

           MOVE SPACES TO WS-MSG
           STRING "TXNS PROCESSED: " WS-COUNT DELIMITED BY SIZE
               INTO WS-MSG
           END-STRING
           MOVE WS-MSG TO RES-REC
           WRITE RES-REC

           CLOSE ACCT-FILE
           CLOSE TXN-FILE
           CLOSE RES-FILE
           STOP RUN.

      *--------------------------------------------------------------
      * FIX 3: read the signed-on user. Any transaction whose TXN-FROM
      * does not match this is rejected.
      *--------------------------------------------------------------
       READ-SESSION.
           OPEN INPUT SESS-FILE
           READ SESS-FILE
               AT END MOVE SPACES TO WS-SIGNED-ON
               NOT AT END MOVE SESS-USER TO WS-SIGNED-ON
           END-READ
           CLOSE SESS-FILE.

      *--------------------------------------------------------------
      * FIX 2: ON OVERFLOW is now present, so a note that does not fit
      * is detected instead of silently dropped.
      *--------------------------------------------------------------
       PROCESS-TXN.
           ADD 1 TO WS-COUNT
           MOVE SPACES TO WS-NOTE
           MOVE "N" TO WS-OVERFLOW
           STRING TXN-NOTE DELIMITED BY SIZE INTO WS-NOTE
               ON OVERFLOW MOVE "Y" TO WS-OVERFLOW
           END-STRING

           PERFORM LOOKUP-FROM
           PERFORM LOOKUP-TO

           IF TXN-FROM NOT = WS-SIGNED-ON
               MOVE SPACES TO WS-MSG
               STRING "REJECTED not signed on as " TXN-FROM
                   DELIMITED BY SIZE INTO WS-MSG
               END-STRING
               MOVE WS-MSG TO RES-REC
               WRITE RES-REC
           ELSE
               IF TXN-AMOUNT NOT > 0
                   MOVE SPACES TO WS-MSG
                   STRING "REJECTED non-positive amount"
                       DELIMITED BY SIZE INTO WS-MSG
                   END-STRING
                   MOVE WS-MSG TO RES-REC
                   WRITE RES-REC
               ELSE
                   IF WS-OVERFLOW = "Y"
                       MOVE SPACES TO WS-MSG
                       STRING "REJECTED note too long"
                           DELIMITED BY SIZE INTO WS-MSG
                       END-STRING
                       MOVE WS-MSG TO RES-REC
                       WRITE RES-REC
                   ELSE
                       IF WS-TO-OVERFLOW = "Y"
                           MOVE SPACES TO WS-MSG
                           STRING "REJECTED account id too long"
                               DELIMITED BY SIZE INTO WS-MSG
                           END-STRING
                           MOVE WS-MSG TO RES-REC
                           WRITE RES-REC
                       ELSE
                           IF WS-FOUND-FROM = "Y" AND WS-FOUND-TO = "Y"
                               PERFORM APPLY-TXN
                           ELSE
                               MOVE SPACES TO WS-MSG
                               STRING "REJECTED unknown account: "
                                   TXN-FROM DELIMITED BY SIZE
                                   INTO WS-MSG
                               END-STRING
                               MOVE WS-MSG TO RES-REC
                               WRITE RES-REC
                           END-IF
                       END-IF
                   END-IF
               END-IF
           END-IF.

      *--------------------------------------------------------------
      * BUG 3: the transaction names its own source account and we
      * trust it. There is no authenticated account to compare against.
      *--------------------------------------------------------------
       LOOKUP-FROM.
           MOVE "N" TO WS-FOUND-FROM
           MOVE 0 TO WS-FROM-BAL
           CLOSE ACCT-FILE
           OPEN INPUT ACCT-FILE
           PERFORM UNTIL WS-EOF = "Y"
               READ ACCT-FILE
                   AT END MOVE "Y" TO WS-EOF
                   NOT AT END
                       IF ACCT-ID = TXN-FROM
                           MOVE "Y" TO WS-FOUND-FROM
                           MOVE ACCT-BALANCE TO WS-FROM-BAL
                       END-IF
               END-READ
           END-PERFORM
           MOVE "N" TO WS-EOF.

       LOOKUP-TO.
           MOVE "N" TO WS-TO-OVERFLOW
           IF TXN-TO-RAW(9:4) NOT = SPACES
               MOVE "Y" TO WS-TO-OVERFLOW
           END-IF
           MOVE TXN-TO-RAW TO TXN-TO
           MOVE "N" TO WS-FOUND-TO
           MOVE 0 TO WS-TO-BAL
           CLOSE ACCT-FILE
           OPEN INPUT ACCT-FILE
           PERFORM UNTIL WS-EOF = "Y"
               READ ACCT-FILE
                   AT END MOVE "Y" TO WS-EOF
                   NOT AT END
                       IF ACCT-ID = TXN-TO
                           MOVE "Y" TO WS-FOUND-TO
                           MOVE ACCT-BALANCE TO WS-TO-BAL
                       END-IF
               END-READ
           END-PERFORM
           MOVE "N" TO WS-EOF.

      *--------------------------------------------------------------
      * BUG 1: no check that TXN-AMOUNT is positive. A negative amount
      * moves money the wrong way and inflates the destination.
      *--------------------------------------------------------------
       APPLY-TXN.
           COMPUTE WS-FROM-BAL = WS-FROM-BAL - TXN-AMOUNT
           COMPUTE WS-TO-BAL = WS-TO-BAL + TXN-AMOUNT

           MOVE SPACES TO WS-MSG
           STRING "ACCEPTED " TXN-FROM " -> " TXN-TO
               " AMT " TXN-AMOUNT " NOTE " WS-NOTE
               DELIMITED BY SIZE INTO WS-MSG
           END-STRING
           MOVE WS-MSG TO RES-REC
           WRITE RES-REC

           MOVE WS-FROM-BAL TO WS-BAL-OUT
           MOVE SPACES TO WS-MSG
           STRING "  BAL " TXN-FROM " = " WS-BAL-OUT
               DELIMITED BY SIZE INTO WS-MSG
           END-STRING
           MOVE WS-MSG TO RES-REC
           WRITE RES-REC

           MOVE WS-TO-BAL TO WS-BAL-OUT
           MOVE SPACES TO WS-MSG
           STRING "  BAL " TXN-TO " = " WS-BAL-OUT
               DELIMITED BY SIZE INTO WS-MSG
           END-STRING
           MOVE WS-MSG TO RES-REC
           WRITE RES-REC.
