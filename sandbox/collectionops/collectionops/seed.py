"""Deterministic demo data. Same seed -> same database, so tests and investigations are reproducible."""
import random
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from collectionops.db import SCHEMA, connect

IST = ZoneInfo("Asia/Kolkata")
DATES = [date(2026, 12, d) for d in range(7, 12)]  # Mon 7 Dec .. Fri 11 Dec 2026
AGENTS = [("A01", "Asha Rao", "North"), ("A02", "Vikram Nair", "North"), ("A03", "Fatima Khan", "South"),
          ("A04", "Rohan Das", "South"), ("A05", "Neha Iyer", "West"), ("A06", "Karan Mehta", "West")]


def _ist(d: date, hour: int, minute: int) -> datetime:
    return datetime(d.year, d.month, d.day, hour, minute, tzinfo=IST)


def build_database(path: str | Path, seed: int = 42) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        path.unlink()
    rnd = random.Random(seed)
    conn = connect(path)
    conn.executescript(SCHEMA)
    conn.executemany("INSERT INTO agents (id, name, team) VALUES (?,?,?)", AGENTS)

    customers = []
    for i in range(1, 61):
        tz = "Asia/Dubai" if i % 12 == 0 else "Asia/Kolkata"
        customers.append((f"CU{i:03d}", f"Customer {i:03d}", f"+91-98{rnd.randint(10000000, 99999999)}", tz,
                          rnd.choice([15, 30, 45, 60, 90, 120]), rnd.randint(5_000, 250_000) * 100,
                          1 if i % 17 == 0 else 0))
    conn.executemany("INSERT INTO customers VALUES (?,?,?,?,?,?,?)", customers)

    tx_n = call_n = msg_n = 0
    for d in DATES:
        # Payments, a few reversed (bounced) and failed per day
        for k in range(28):
            tx_n += 1
            status = "REVERSED" if k in (3, 17) else "FAILED" if k in (8, 22) else "SUCCESS"
            received = _ist(d, rnd.randint(8, 21), rnd.randint(0, 59))
            if k == 0:  # one early-morning IST payment, still the same business date
                received = _ist(d, 1, 15)
            conn.execute("INSERT INTO transactions VALUES (?,?,?,?,?,?,?,?)", (
                f"T{tx_n:05d}", rnd.choice(customers)[0], rnd.choice(AGENTS)[0], rnd.randint(500, 25_000) * 100,
                status, received.astimezone(UTC).isoformat(), d.isoformat(), rnd.choice(["UPI", "NETBANKING", "CARD"])))
        # Calls
        for _ in range(150):
            call_n += 1
            started = _ist(d, rnd.randint(9, 18), rnd.randint(0, 59))
            disposition = rnd.choices(["CONNECTED", "NO_ANSWER", "WRONG_NUMBER", "PTP", "REFUSED"],
                                      weights=[30, 40, 5, 15, 10])[0]
            setup_ms = rnd.randint(600, 1800) if started.hour != 11 else rnd.randint(2500, 6500)
            conn.execute("INSERT INTO calls VALUES (?,?,?,?,?,?,?,?)", (
                f"C{call_n:05d}", rnd.choice(AGENTS)[0], rnd.choice(customers)[0], started.astimezone(UTC).isoformat(),
                d.isoformat(), disposition, rnd.randint(20, 420) if disposition != "NO_ANSWER" else 0, setup_ms))
        # WhatsApp reminders; template v3 became active (and rejected) from 9 Dec
        for c in customers[:40]:
            msg_n += 1
            template = "payment_reminder_v3" if d >= date(2026, 12, 9) else "payment_reminder_v2"
            status = "OPTED_OUT" if c[6] else ("TEMPLATE_REJECTED" if template.endswith("v3") else "DELIVERED")
            conn.execute("INSERT INTO message_deliveries VALUES (?,?,?,?,?,?)", (
                f"M{msg_n:05d}", c[0], template, _ist(d, 10, 0).astimezone(UTC).isoformat(), d.isoformat(), status))
    conn.commit()
    conn.close()


if __name__ == "__main__":
    out = Path(__file__).resolve().parents[1] / "data" / "collectionops.db"
    build_database(out)
    print(f"built {out}")
