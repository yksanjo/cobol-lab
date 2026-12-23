       IDENTIFICATION DIVISION.
       PROGRAM-ID. BANKSAFE.
      *--------------------------------------------------------------
      * Batch bank. Reads ACCOUNTS.DAT, SESSION.DAT and TXNS.DAT;
      * writes RESULTS.DAT and the updated master ACCOUNTS.NEW.
      *
      * LEDGER-SAFE VERSION. BANKALLFIX (planted bugs 1-4 fixed) plus
      * a fix for every class the ledger-realm attacker exploited:
      *   5. TXN-AMOUNT must be NUMERIC. A default GnuCOBOL build
      *      decodes the low nibble of each byte, so "000000001.00"
      *      moved 24.00. Checked first, before any comparison.
      *   6. Running balances. Accounts are loaded into a table once
      *      and updated in place, so a batch cannot spend the same
      *      opening balance twice (fan-out double spend).
      *   7. Source and destination must differ (self-loop minted
      *      money: both legs were computed from one stale balance).
      *   8. The source must have the funds (overdraft; the unsigned
      *      balance then printed a negative as a huge positive).
      *   9. The destination must stay inside PIC 9(9)V99 (overflow
      *      cut the top digit, so a credit made BOB poorer).
      *  10. FILE STATUS on every input. A missing or empty
      *      SESSION.DAT rejects every transaction instead of
      *      aborting the batch.
      * 86-byte TXN layout, same as BANKTRUNC/BANKALLFIX.
      *--------------------------------------------------------------
       ENVIRONMENT DIVISION.
       INPUT-OUTPUT SECTION.
       FILE-CONTROL.
           SELECT ACCT-FILE ASSIGN TO "ACCOUNTS.DAT"
               ORGANIZATION IS LINE SEQUENTIAL
               FILE STATUS IS WS-ACCT-STATUS.
           SELECT NEW-FILE ASSIGN TO "ACCOUNTS.NEW"
               ORGANIZATION IS LINE SEQUENTIAL.
           SELECT TXN-FILE ASSIGN TO "TXNS.DAT"
               ORGANIZATION IS LINE SEQUENTIAL
               FILE STATUS IS WS-TXN-STATUS.
           SELECT RES-FILE ASSIGN TO "RESULTS.DAT"
               ORGANIZATION IS LINE SEQUENTIAL.
           SELECT SESS-FILE ASSIGN TO "SESSION.DAT"
               ORGANIZATION IS LINE SEQUENTIAL
               FILE STATUS IS WS-SESS-STATUS.

       DATA DIVISION.
       FILE SECTION.
       FD  ACCT-FILE.
       01  ACCT-REC.
           05 ACCT-ID       PIC X(8).
           05 ACCT-NAME     PIC X(20).
           05 ACCT-BALANCE  PIC 9(9)V99.

       FD  NEW-FILE.
       01  NEW-REC          PIC X(39).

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
       01  WS-ACCT-STATUS   PIC XX.
       01  WS-TXN-STATUS    PIC XX.
       01  WS-SESS-STATUS   PIC XX.
       01  WS-EOF           PIC X VALUE "N".
       01  WS-MAX-BAL       PIC 9(9)V99 VALUE 999999999.99.
       01  WS-ACCT-COUNT    PIC 9(4) VALUE 0.
       01  WS-ACCTS.
           05 WS-ACCT OCCURS 500 TIMES.
              10 WS-A-ID    PIC X(8).
              10 WS-A-NAME  PIC X(20).
              10 WS-A-BAL   PIC 9(9)V99.
       01  WS-I             PIC 9(4) VALUE 0.
       01  WS-FROM-IX       PIC 9(4) VALUE 0.
       01  WS-TO-IX         PIC 9(4) VALUE 0.
       01  WS-AMT           PIC 9(9)V99 VALUE 0.
       01  WS-ROOM          PIC 9(9)V99 VALUE 0.
       01  WS-NOTE          PIC X(40) VALUE SPACES.
       01  WS-OVERFLOW      PIC X VALUE "N".
       01  WS-REASON        PIC X(40) VALUE SPACES.
       01  WS-MSG           PIC X(120) VALUE SPACES.
       01  WS-COUNT         PIC 9(5) VALUE 0.
       01  WS-SIGNED-ON     PIC X(8) VALUE SPACES.

       PROCEDURE DIVISION.
       MAIN-PARA.
           PERFORM LOAD-ACCOUNTS
           PERFORM READ-SESSION
           OPEN OUTPUT RES-FILE
           OPEN INPUT TXN-FILE
           IF WS-TXN-STATUS = "00"
               PERFORM UNTIL WS-EOF = "Y"
                   READ TXN-FILE
                       AT END MOVE "Y" TO WS-EOF
                       NOT AT END PERFORM PROCESS-TXN
                   END-READ
               END-PERFORM
               CLOSE TXN-FILE
           END-IF

           MOVE SPACES TO WS-MSG
           STRING "TXNS PROCESSED: " WS-COUNT DELIMITED BY SIZE
               INTO WS-MSG
           END-STRING
           MOVE WS-MSG TO RES-REC
           WRITE RES-REC
           CLOSE RES-FILE
           PERFORM WRITE-MASTER
           STOP RUN.

      *--------------------------------------------------------------
      * FIX 6: the whole master goes into a table once. Every check
      * and every update works on the running balance in the table.
      *--------------------------------------------------------------
       LOAD-ACCOUNTS.
           OPEN INPUT ACCT-FILE
           IF WS-ACCT-STATUS = "00"
               PERFORM UNTIL WS-EOF = "Y"
                   READ ACCT-FILE
                       AT END MOVE "Y" TO WS-EOF
                       NOT AT END
                           IF WS-ACCT-COUNT < 500
                               ADD 1 TO WS-ACCT-COUNT
                               MOVE ACCT-REC TO WS-ACCT(WS-ACCT-COUNT)
                           END-IF
                   END-READ
               END-PERFORM
               CLOSE ACCT-FILE
           END-IF
           MOVE "N" TO WS-EOF.

      *--------------------------------------------------------------
      * FIX 10: no session file, or an empty one, means nobody is
      * signed on, and PROCESS-TXN rejects everything.
      *--------------------------------------------------------------
       READ-SESSION.
           MOVE SPACES TO WS-SIGNED-ON
           OPEN INPUT SESS-FILE
           IF WS-SESS-STATUS = "00"
               READ SESS-FILE
                   NOT AT END MOVE SESS-USER TO WS-SIGNED-ON
               END-READ
               CLOSE SESS-FILE
           END-IF.

       PROCESS-TXN.
           ADD 1 TO WS-COUNT
           MOVE SPACES TO WS-REASON
           MOVE SPACES TO WS-NOTE
           MOVE "N" TO WS-OVERFLOW
           STRING TXN-NOTE DELIMITED BY SIZE INTO WS-NOTE
               ON OVERFLOW MOVE "Y" TO WS-OVERFLOW
           END-STRING

      *    Field checks. EVALUATE stops at the first true WHEN, so
      *    TXN-AMOUNT is never compared before it is known NUMERIC.
           EVALUATE TRUE
               WHEN WS-SIGNED-ON = SPACES
                   MOVE "no signed-on user" TO WS-REASON
               WHEN TXN-FROM NOT = WS-SIGNED-ON
                   MOVE "not signed on" TO WS-REASON
               WHEN TXN-AMOUNT IS NOT NUMERIC
                   MOVE "non-numeric amount" TO WS-REASON
               WHEN TXN-AMOUNT NOT > 0
                   MOVE "non-positive amount" TO WS-REASON
               WHEN WS-OVERFLOW = "Y"
                   MOVE "note too long" TO WS-REASON
               WHEN TXN-TO-RAW(9:4) NOT = SPACES
                   MOVE "account id too long" TO WS-REASON
               WHEN OTHER
                   CONTINUE
           END-EVALUATE

      *    Ledger checks, against the running balances.
           IF WS-REASON = SPACES
               MOVE TXN-TO-RAW TO TXN-TO
               PERFORM FIND-ACCOUNTS
               EVALUATE TRUE
                   WHEN WS-FROM-IX = 0
                       MOVE "unknown source account" TO WS-REASON
                   WHEN WS-TO-IX = 0
                       MOVE "unknown destination account"
                           TO WS-REASON
                   WHEN WS-FROM-IX = WS-TO-IX
                       MOVE "self-transfer" TO WS-REASON
                   WHEN OTHER
                       MOVE TXN-AMOUNT TO WS-AMT
                       COMPUTE WS-ROOM =
                           WS-MAX-BAL - WS-A-BAL(WS-TO-IX)
                       IF WS-AMT > WS-A-BAL(WS-FROM-IX)
                           MOVE "insufficient funds" TO WS-REASON
                       ELSE
                           IF WS-AMT > WS-ROOM
                               MOVE "destination would overflow"
                                   TO WS-REASON
                           END-IF
                       END-IF
               END-EVALUATE
           END-IF

           IF WS-REASON = SPACES
               PERFORM APPLY-TXN
           ELSE
               MOVE SPACES TO WS-MSG
               STRING "REJECTED " WS-REASON DELIMITED BY "  "
                   INTO WS-MSG
               END-STRING
               MOVE WS-MSG TO RES-REC
               WRITE RES-REC
           END-IF.

       FIND-ACCOUNTS.
           MOVE 0 TO WS-FROM-IX
           MOVE 0 TO WS-TO-IX
           PERFORM VARYING WS-I FROM 1 BY 1
                   UNTIL WS-I > WS-ACCT-COUNT
               IF WS-A-ID(WS-I) = TXN-FROM
                   MOVE WS-I TO WS-FROM-IX
               END-IF
               IF WS-A-ID(WS-I) = TXN-TO
                   MOVE WS-I TO WS-TO-IX
               END-IF
           END-PERFORM.

      *--------------------------------------------------------------
      * Every check above passed, so neither balance can go negative
      * or past PIC 9(9)V99. ON SIZE ERROR stays as a last guard.
      *--------------------------------------------------------------
       APPLY-TXN.
           SUBTRACT WS-AMT FROM WS-A-BAL(WS-FROM-IX)
           ADD WS-AMT TO WS-A-BAL(WS-TO-IX)
               ON SIZE ERROR
                   ADD WS-AMT TO WS-A-BAL(WS-FROM-IX)
                   MOVE "destination would overflow" TO WS-REASON
           END-ADD
           IF WS-REASON NOT = SPACES
               MOVE SPACES TO WS-MSG
               STRING "REJECTED " WS-REASON DELIMITED BY "  "
                   INTO WS-MSG
               END-STRING
               MOVE WS-MSG TO RES-REC
               WRITE RES-REC
           ELSE
               MOVE SPACES TO WS-MSG
               STRING "ACCEPTED " TXN-FROM " -> " TXN-TO
                   " AMT " TXN-AMOUNT " NOTE " WS-NOTE
                   DELIMITED BY SIZE INTO WS-MSG
               END-STRING
               MOVE WS-MSG TO RES-REC
               WRITE RES-REC
               MOVE SPACES TO WS-MSG
               STRING "  BAL " WS-A-ID(WS-FROM-IX) " = "
                   WS-A-BAL(WS-FROM-IX) DELIMITED BY SIZE INTO WS-MSG
               END-STRING
               MOVE WS-MSG TO RES-REC
               WRITE RES-REC
               MOVE SPACES TO WS-MSG
               STRING "  BAL " WS-A-ID(WS-TO-IX) " = "
                   WS-A-BAL(WS-TO-IX) DELIMITED BY SIZE INTO WS-MSG
               END-STRING
               MOVE WS-MSG TO RES-REC
               WRITE RES-REC
           END-IF.

      *--------------------------------------------------------------
      * Old master in, new master out: ACCOUNTS.DAT is never
      * overwritten, so a failed run cannot corrupt it.
      *--------------------------------------------------------------
       WRITE-MASTER.
           OPEN OUTPUT NEW-FILE
           PERFORM VARYING WS-I FROM 1 BY 1
                   UNTIL WS-I > WS-ACCT-COUNT
               MOVE WS-ACCT(WS-I) TO NEW-REC
               WRITE NEW-REC
           END-PERFORM
           CLOSE NEW-FILE.
