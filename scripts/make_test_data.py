"""Generate the synthetic bank_test dataset (fake, messy, bank-style) into datasets/bank_test/raw/.
Same seed -> byte-identical files every time, so golden.json and the expected numbers in SETUP_WINDOWS.md match.
Run it yourself (not through the agent):  python scripts/make_test_data.py
All names, emails, numbers and accounts are invented.
"""
import csv
import sys
from pathlib import Path

import numpy as np

OUT = Path(__file__).resolve().parent.parent / "datasets" / "bank_test" / "raw"
FIRST = ["Priya", "Rahul", "Amit", "Sneha", "Oliver", "Emma", "Jack", "Sophie", "Arjun", "Isla", "René", "Zoë"]
LAST = ["Sharma", "Patel", "Smith", "Jones", "Taylor", "Brown", "Singh", "Wilson", "Müller", "O'Brien"]
MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def main(out=OUT):
    out.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(7)

    # customers: comma, quoted names with commas, leading-zero ids, dd/mm/yyyy, PII
    n_c = 50_000
    cust = [f"{i:06d}" for i in rng.choice(np.arange(1, 999_999), n_c, replace=False)]
    with open(out / "customers.txt", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["CUST_NO", "Customer_Name", "Email", "Mobile", "DOB", "Branch_Code", "Segment", "Join_Date"])
        for i, c in enumerate(cust):
            fn, ln = rng.choice(FIRST), rng.choice(LAST)
            dob = f"{rng.integers(1, 29):02d}/{rng.integers(1, 13):02d}/{rng.integers(1950, 2004)}"
            jd = f"{rng.integers(1, 29):02d}/{rng.integers(1, 13):02d}/{rng.integers(2010, 2026)}"
            w.writerow([c, f"{ln}, {fn}", f"{fn.lower()}.{ln.lower()}{i}@mail.com", f"+44 7{rng.integers(100000000, 999999999)}",
                        dob, int(rng.integers(101, 161)), rng.choice(["RETAIL", "PREMIER", "BUSINESS", "WEALTH"]), jd])

    # accounts: pipe, 10-digit leading-zero account numbers, dd-Mon-yyyy, currency, sort code (PII)
    n_a = 80_000
    acct = [f"{i:010d}" for i in rng.choice(np.arange(1, 9_999_999), n_a, replace=False)]
    a_cust = rng.choice(cust, n_a)
    a_ccy = rng.choice(["GBP", "USD", "EUR"], n_a, p=[0.8, 0.12, 0.08])
    a_prod = rng.choice(["CURRENT", "SAVINGS", "ISA", "LOAN", "CREDIT_CARD"], n_a, p=[0.45, 0.25, 0.1, 0.1, 0.1])
    with open(out / "accounts.txt", "w", newline="", encoding="utf-8") as f:
        f.write("ACCT_NO|CUST_NO|Product_Type|Open_Date|Currency|Sort_Code|Acct_Status\n")
        for a, c, p, ccy in zip(acct, a_cust, a_prod, a_ccy):
            od = f"{rng.integers(1, 29):02d}-{MON[rng.integers(0, 12)]}-{rng.integers(2012, 2025)}"
            f.write(f"{a}|{c}|{p}|{od}|{ccy}|{rng.integers(10, 99)}-{rng.integers(10, 99)}-{rng.integers(10, 99)}|"
                    f"{rng.choice(['OPEN', 'OPEN', 'OPEN', 'DORMANT', 'CLOSED'])}\n")

    # balances: monthly snapshot files (tab), month-end dd/mm/yyyy, money as text with commas
    base = rng.lognormal(8, 1.3, n_a) * np.where(a_prod == "LOAN", -1, 1)
    for m in range(1, 13):
        last = [31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31][m - 1]
        bal = base * (1 + 0.01 * m) * rng.normal(1, 0.03, n_a)
        with open(out / f"balances_2025{m:02d}.txt", "w", newline="", encoding="utf-8") as f:
            f.write("ACCT_NO\tBalance_Date\tClosing_Balance\tCurrency\n")
            for a, b, ccy in zip(acct, bal, a_ccy):
                f.write(f"{a}\t{last}/{m:02d}/2025\t{b:,.2f}\t{ccy}\n")

    # transactions: monthly files (comma), dd/mm/yyyy HH:MM, amounts as quoted text, trailer row, July in latin-1
    txn_id = 0
    for m in range(1, 13):
        n = int(30_000 * (1 + m / 20))
        days = rng.integers(1, 29, n)
        idx = rng.integers(0, n_a, n)
        amt = np.round(rng.lognormal(3.5, 1.1, n), 2) * np.where(rng.random(n) < 0.85, -1, 1)
        enc = "latin-1" if m == 7 else "utf-8"
        with open(out / f"transactions_2025_{m:02d}.txt", "w", newline="", encoding=enc) as f:
            w = csv.writer(f)
            w.writerow(["TXN_ID", "ACCT_NO", "Txn_Date", "Amount", "Currency", "Channel", "Merchant_Category", "Description"])
            for j in range(n):
                txn_id += 1
                w.writerow([f"T{txn_id:09d}", acct[idx[j]], f"{days[j]:02d}/{m:02d}/2025 {rng.integers(0, 24):02d}:{rng.integers(0, 60):02d}",
                            f"{amt[j]:,.2f}", a_ccy[idx[j]], rng.choice(["CARD", "ONLINE", "BRANCH", "ATM", "DD"]),
                            rng.choice(["GROCERY", "TRAVEL", "UTILITIES", "DINING", "RETAIL", "SALARY"]),
                            rng.choice(["Café Nero", "Tesco", "Amazon", "TfL", "Salary", "Pret"])])
            f.write(f"TRAILER,RECORDS={n}\n")
    print(f"done: 26 files, {txn_id:,} transactions -> {out}")


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else OUT)
