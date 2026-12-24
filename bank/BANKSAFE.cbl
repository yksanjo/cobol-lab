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
      *  11. The master is validated on load. Too many accounts, a
      *      duplicate or blank ID, a balance that is not NUMERIC
      *      or a malformed line stops the batch. Account 501 used
      *      to vanish from the new master with return code 0.
      *  12. One input line is one transaction. GnuCOBOL 3.2 hands
      *      the tail of an overlong line to the next READ, so one
      *      line could carry a second, hidden transfer.
      *  13. A line with a control character is rejected. It used to
      *      crash the batch when its note was written back out.
      *  14. ABORT-BATCH: return code 16 and no ACCOUNTS.NEW, so the
      *      new master exists only if the batch completed.
      *  15. Both outputs are read back. GnuCOBOL 3.2 returns status
      *      00 from CLOSE even if the last flush failed, so a full
      *      disk cut the files short with return code 0.
      * 86-byte TXN layout, same as BANKTRUNC/BANKALLFIX.
      *--------------------------------------------------------------
       ENVIRONMENT DIVISION.
       INPUT-OUTPUT SECTION.
       FILE-CONTROL.
           SELECT ACCT-FILE ASSIGN TO "ACCOUNTS.DAT"
               ORGANIZATION IS LINE SEQUENTIAL
               FILE STATUS IS WS-ACCT-STATUS.
           SELECT NEW-FILE ASSIGN TO "ACCOUNTS.NEW"
               ORGANIZATION IS LINE SEQUENTIAL
               FILE STATUS IS WS-NEW-STATUS.
           SELECT TXN-FILE ASSIGN TO "TXNS.DAT"
               ORGANIZATION IS LINE SEQUENTIAL
               FILE STATUS IS WS-TXN-STATUS.
           SELECT RES-FILE ASSIGN TO "RESULTS.DAT"
               ORGANIZATION IS LINE SEQUENTIAL
               FILE STATUS IS WS-RES-STATUS.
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
      *--------------------------------------------------------------
      * READ statuses on a LINE SEQUENTIAL file (GnuCOBOL 3.2):
      *   04  line too long, tail discarded (COB_LS_SPLIT=0)
      *   06  line too long, tail comes with the next READ (default)
      *   09  the line holds a control character
      *--------------------------------------------------------------
       01  WS-ACCT-STATUS   PIC XX.
       01  WS-TXN-STATUS    PIC XX.
           88 TXN-TAIL-FOLLOWS  VALUE "06".
       01  WS-SESS-STATUS   PIC XX.
       01  WS-RES-STATUS    PIC XX.
       01  WS-NEW-STATUS    PIC XX.
      *    N = never opened, Y = open, C = written and closed
       01  WS-RES-OPEN      PIC X VALUE "N".
       01  WS-ABORT-REASON  PIC X(60) VALUE SPACES.
       01  WS-LINE          PIC 9(9) VALUE 0.
       01  WS-RES-LINES     PIC 9(9) VALUE 0.
       01  WS-CHECK-LINES   PIC 9(9) VALUE 0.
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
       01  WS-COUNT         PIC 9(9) VALUE 0.
       01  WS-SIGNED-ON     PIC X(8) VALUE SPACES.

       PROCEDURE DIVISION.
       MAIN-PARA.
      *    Remove the last run's output first: a new master that is
      *    there after this run was written by this run.
           DELETE FILE NEW-FILE
           OPEN OUTPUT RES-FILE
           IF WS-RES-STATUS NOT = "00"
               MOVE "cannot open RESULTS.DAT" TO WS-ABORT-REASON
               PERFORM ABORT-BATCH
           END-IF
           MOVE "Y" TO WS-RES-OPEN
           PERFORM LOAD-ACCOUNTS
           PERFORM READ-SESSION
           PERFORM PROCESS-ALL-TXNS

           MOVE SPACES TO WS-MSG
           STRING "TXNS PROCESSED: " WS-COUNT DELIMITED BY SIZE
               INTO WS-MSG
           END-STRING
           PERFORM WRITE-RESULT
      *    The results must be safely out before a master appears.
           CLOSE RES-FILE
           MOVE "C" TO WS-RES-OPEN
           PERFORM VERIFY-RESULTS
           PERFORM WRITE-MASTER
           PERFORM VERIFY-MASTER
           STOP RUN.

      *--------------------------------------------------------------
      * FIX 6: the whole master goes into a table once. Every check
      * and every update works on the running balance in the table.
      * FIX 11: a master that cannot be trusted stops the batch.
      *--------------------------------------------------------------
       LOAD-ACCOUNTS.
           OPEN INPUT ACCT-FILE
           IF WS-ACCT-STATUS NOT = "00"
               MOVE "cannot open ACCOUNTS.DAT" TO WS-ABORT-REASON
               PERFORM ABORT-BATCH
           END-IF
           PERFORM UNTIL WS-EOF = "Y"
               READ ACCT-FILE
                   AT END MOVE "Y" TO WS-EOF
                   NOT AT END CONTINUE
               END-READ
               IF WS-EOF = "N"
                   ADD 1 TO WS-LINE
                   PERFORM ADD-ACCOUNT
               END-IF
           END-PERFORM
           CLOSE ACCT-FILE
           IF WS-ACCT-COUNT = 0
               MOVE "no accounts in ACCOUNTS.DAT" TO WS-ABORT-REASON
               PERFORM ABORT-BATCH
           END-IF
           MOVE 0 TO WS-LINE
           MOVE "N" TO WS-EOF.

       ADD-ACCOUNT.
           EVALUATE TRUE
               WHEN WS-ACCT-STATUS NOT = "00"
                   MOVE "bad account record" TO WS-ABORT-REASON
               WHEN ACCT-ID = SPACES
                   MOVE "blank account id" TO WS-ABORT-REASON
               WHEN ACCT-BALANCE IS NOT NUMERIC
                   MOVE "balance not numeric" TO WS-ABORT-REASON
               WHEN WS-ACCT-COUNT = 500
                   MOVE "too many accounts" TO WS-ABORT-REASON
               WHEN OTHER
                   PERFORM VARYING WS-I FROM 1 BY 1
                           UNTIL WS-I > WS-ACCT-COUNT
                       IF WS-A-ID(WS-I) = ACCT-ID
                           MOVE "duplicate account id"
                               TO WS-ABORT-REASON
                       END-IF
                   END-PERFORM
           END-EVALUATE
           IF WS-ABORT-REASON NOT = SPACES
               PERFORM ABORT-BATCH
           END-IF
           ADD 1 TO WS-ACCT-COUNT
           MOVE ACCT-REC TO WS-ACCT(WS-ACCT-COUNT).

      *--------------------------------------------------------------
      * FIX 10: no session file, or an empty one, means nobody is
      * signed on, and PROCESS-TXN rejects everything. So does a
      * line that is not exactly one user ID: only status 00 counts.
      *--------------------------------------------------------------
       READ-SESSION.
           MOVE SPACES TO WS-SIGNED-ON
           OPEN INPUT SESS-FILE
           IF WS-SESS-STATUS = "00"
               READ SESS-FILE
                   AT END CONTINUE
               END-READ
               IF WS-SESS-STATUS = "00"
                   MOVE SESS-USER TO WS-SIGNED-ON
               END-IF
               CLOSE SESS-FILE
           END-IF.

      *--------------------------------------------------------------
      * An empty TXNS.DAT is a quiet day; a missing one is an error.
      *--------------------------------------------------------------
       PROCESS-ALL-TXNS.
           OPEN INPUT TXN-FILE
           IF WS-TXN-STATUS NOT = "00"
               MOVE "cannot open TXNS.DAT" TO WS-ABORT-REASON
               PERFORM ABORT-BATCH
           END-IF
           PERFORM READ-TXN
           PERFORM UNTIL WS-EOF = "Y"
               ADD 1 TO WS-LINE
               EVALUATE WS-TXN-STATUS
                   WHEN "00"
                       PERFORM PROCESS-TXN
                   WHEN "04"
                   WHEN "06"
                       MOVE "record too long" TO WS-REASON
                       PERFORM REJECT-LINE
                   WHEN "09"
                       MOVE "invalid character in record"
                           TO WS-REASON
                       PERFORM REJECT-LINE
                   WHEN OTHER
                       MOVE "cannot read TXNS.DAT"
                           TO WS-ABORT-REASON
                       PERFORM ABORT-BATCH
               END-EVALUATE
               PERFORM READ-TXN
           END-PERFORM
           CLOSE TXN-FILE
           MOVE 0 TO WS-LINE.

       READ-TXN.
           READ TXN-FILE
               AT END MOVE "Y" TO WS-EOF
               NOT AT END CONTINUE
           END-READ.

      *--------------------------------------------------------------
      * FIX 12, 13: reject the whole line. The tail of an overlong
      * line is read and dropped, never treated as a transaction.
      *--------------------------------------------------------------
       REJECT-LINE.
           ADD 1 TO WS-COUNT
           PERFORM WRITE-REJECT
           PERFORM UNTIL WS-EOF = "Y" OR NOT TXN-TAIL-FOLLOWS
               PERFORM READ-TXN
           END-PERFORM.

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
               PERFORM WRITE-REJECT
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
               PERFORM WRITE-REJECT
           ELSE
               MOVE SPACES TO WS-MSG
               STRING "ACCEPTED " TXN-FROM " -> " TXN-TO
                   " AMT " TXN-AMOUNT " NOTE " WS-NOTE
                   DELIMITED BY SIZE INTO WS-MSG
               END-STRING
               PERFORM WRITE-RESULT
               MOVE SPACES TO WS-MSG
               STRING "  BAL " WS-A-ID(WS-FROM-IX) " = "
                   WS-A-BAL(WS-FROM-IX) DELIMITED BY SIZE INTO WS-MSG
               END-STRING
               PERFORM WRITE-RESULT
               MOVE SPACES TO WS-MSG
               STRING "  BAL " WS-A-ID(WS-TO-IX) " = "
                   WS-A-BAL(WS-TO-IX) DELIMITED BY SIZE INTO WS-MSG
               END-STRING
               PERFORM WRITE-RESULT
           END-IF.

      *--------------------------------------------------------------
      * Old master in, new master out: ACCOUNTS.DAT is never
      * overwritten, so a failed run cannot corrupt it.
      *--------------------------------------------------------------
       WRITE-MASTER.
           OPEN OUTPUT NEW-FILE
           IF WS-NEW-STATUS NOT = "00"
               MOVE "cannot open ACCOUNTS.NEW" TO WS-ABORT-REASON
               PERFORM ABORT-BATCH
           END-IF
           PERFORM VARYING WS-I FROM 1 BY 1
                   UNTIL WS-I > WS-ACCT-COUNT
               MOVE WS-ACCT(WS-I) TO NEW-REC
               WRITE NEW-REC
               IF WS-NEW-STATUS NOT = "00"
                   MOVE "cannot write ACCOUNTS.NEW"
                       TO WS-ABORT-REASON
                   PERFORM ABORT-BATCH
               END-IF
           END-PERFORM
           CLOSE NEW-FILE.

      *--------------------------------------------------------------
      * FIX 15: the results are complete if every line is there and
      * the last one is the trailer, which is still in WS-MSG.
      *--------------------------------------------------------------
       VERIFY-RESULTS.
           OPEN INPUT RES-FILE
           PERFORM UNTIL WS-RES-STATUS NOT = "00"
               READ RES-FILE
                   AT END CONTINUE
                   NOT AT END ADD 1 TO WS-CHECK-LINES
               END-READ
               IF WS-RES-STATUS = "00"
                       AND WS-CHECK-LINES = WS-RES-LINES
                       AND RES-REC NOT = WS-MSG
                   MOVE "cannot write RESULTS.DAT"
                       TO WS-ABORT-REASON
               END-IF
           END-PERFORM
           IF WS-RES-STATUS NOT = "10"
                   OR WS-CHECK-LINES NOT = WS-RES-LINES
               MOVE "cannot write RESULTS.DAT" TO WS-ABORT-REASON
           END-IF
           CLOSE RES-FILE
           IF WS-ABORT-REASON NOT = SPACES
               PERFORM ABORT-BATCH
           END-IF.

      *--------------------------------------------------------------
      * FIX 15: the new master must match the table, line by line.
      *--------------------------------------------------------------
       VERIFY-MASTER.
      *    A failed OPEN is caught by the first pass of the loop:
      *    there is always at least one account.
           OPEN INPUT NEW-FILE
           PERFORM VARYING WS-I FROM 1 BY 1
                   UNTIL WS-I > WS-ACCT-COUNT
                   OR WS-ABORT-REASON NOT = SPACES
               IF WS-NEW-STATUS = "00"
                   READ NEW-FILE
                       AT END CONTINUE
                   END-READ
               END-IF
               IF WS-NEW-STATUS NOT = "00"
                       OR NEW-REC NOT = WS-ACCT(WS-I)
                   MOVE "cannot write ACCOUNTS.NEW"
                       TO WS-ABORT-REASON
               END-IF
           END-PERFORM
           CLOSE NEW-FILE
           IF WS-ABORT-REASON NOT = SPACES
               PERFORM ABORT-BATCH
           END-IF.

       WRITE-REJECT.
           MOVE SPACES TO WS-MSG
           STRING "REJECTED " WS-REASON DELIMITED BY "  "
               INTO WS-MSG
           END-STRING
           PERFORM WRITE-RESULT.

       WRITE-RESULT.
           MOVE WS-MSG TO RES-REC
           WRITE RES-REC
           IF WS-RES-STATUS NOT = "00"
               MOVE "cannot write RESULTS.DAT" TO WS-ABORT-REASON
               PERFORM ABORT-BATCH
           END-IF
           ADD 1 TO WS-RES-LINES.

      *--------------------------------------------------------------
      * FIX 14: does not return. The reason goes to stderr and to
      * RESULTS.DAT, reopened if it was already complete. That
      * WRITE is not checked: the batch is already failing.
      * ACCOUNTS.NEW may be half written, so it is removed.
      *--------------------------------------------------------------
       ABORT-BATCH.
           MOVE SPACES TO WS-MSG
           STRING "BATCH ABORTED " DELIMITED BY SIZE
               WS-ABORT-REASON DELIMITED BY "  "
               INTO WS-MSG
           END-STRING
           IF WS-RES-OPEN = "C"
               OPEN EXTEND RES-FILE
               IF WS-RES-STATUS = "00"
                   MOVE "Y" TO WS-RES-OPEN
               END-IF
           END-IF
           IF WS-RES-OPEN = "Y"
               MOVE WS-MSG TO RES-REC
               WRITE RES-REC
               CLOSE RES-FILE
           END-IF
           IF WS-LINE > 0
               DISPLAY FUNCTION TRIM(WS-MSG) " (line " WS-LINE ")"
                   UPON STDERR
           ELSE
               DISPLAY FUNCTION TRIM(WS-MSG) UPON STDERR
           END-IF
           CLOSE NEW-FILE
           DELETE FILE NEW-FILE
           MOVE 16 TO RETURN-CODE
           STOP RUN.
