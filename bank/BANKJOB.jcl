//LABBANK  JOB (LAB),'BANK LAB',
//             CLASS=A,MSGCLASS=X,NOTIFY=&SYSUID
//*--------------------------------------------------------------------
//* LAB.BANK - sandbox job. NOT a real bank. Fake datasets, fake data.
//*
//* One job, one step, three DD statements. No PARM: BANK.cbl does not
//* read one, so passing PARM= would test nothing.
//*
//* This JCL is SCANNED, NOT EXECUTED. It has never run on z/OS.
//*--------------------------------------------------------------------
//BANKRUN  EXEC PGM=BANK
//ACCTFILE DD DSN=LAB.BANK.ACCOUNTS,DISP=SHR
//TXNFILE  DD DSN=LAB.BANK.TXNS,DISP=SHR
//RESFILE  DD DSN=LAB.BANK.RESULTS,
//             DISP=(NEW,CATLG,DELETE),
//             SPACE=(TRK,(1,1)),
//             DCB=(RECFM=FB,LRECL=120,BLKSIZE=0)
//
