"""
seed_data.py  —  Populates the database with realistic demo data for testing.
Run once: python seed_data.py
"""
import random
from datetime import date, timedelta
from app import generate_unique_access_code, get_db, init_db, upsert_attendance

students = [
    ("Priya Sharma", "Class 9-A", "+91 98001 11111"),
    ("Arjun Mehta", "Class 9-A", "+91 98002 22222"),
    ("Sneha Gupta", "Class 9-B", "+91 98003 33333"),
    ("Rahul Verma", "Class 9-B", "+91 98004 44444"),
    ("Anjali Singh", "Class 9-A", "+91 98005 55555"),
    ("Rohan Das", "Class 9-C", "+91 98006 66666"),
    ("Kavya Nair", "Class 9-C", "+91 98007 77777"),
    ("Vivek Patel", "Class 9-B", "+91 98008 88888"),
]

def seed():
    init_db()
    conn = get_db()

    today = date.today()
    start = today - timedelta(days=60)

    for name, grade, contact in students:
        existing = conn.execute("SELECT id FROM students WHERE name=? AND grade=?", (name, grade)).fetchone()
        if not existing:
            code = generate_unique_access_code(conn)
            conn.execute(
                "INSERT INTO students (name, grade, contact, enrollment_date, access_code) VALUES (?,?,?,?,?)",
                (name, grade, contact, (start - timedelta(days=30)).isoformat(), code))
    conn.commit()

    sids = [r["id"] for r in conn.execute("SELECT id FROM students").fetchall()]

    # attendance patterns per student: (base_prob_present, trend)
    patterns = [0.95, 0.50, 0.80, 0.60, 0.90, 0.40, 0.75, 0.85]

    for sid, prob in zip(sids, patterns):
        for i in range(60):
            day = start + timedelta(days=i)
            if day.weekday() >= 5: continue  # skip weekends
            status = "Present" if random.random() < prob else "Absent"
            upsert_attendance(conn, sid, day.isoformat(), status, ignore=True)

    # performance: each student gets 20-40 logs with various trends
    rating_trends = [
        # (start_rating, direction)  direction=+1 improving, -1 declining, 0 flat
        (4, 0.3), (2, 0.5), (3, 0), (3, -0.4),
        (4, 0.2), (2, -0.2), (3, 0.1), (4, 0),
    ]

    comments = {
        5: ["Excellent work today!", "Outstanding performance.", "Truly impressive — keep it up!"],
        4: ["Good session today.", "Showing strong understanding.", "Very good effort."],
        3: ["Average performance today.", "Some areas need improvement.", "Decent but can do better."],
        2: ["Below expectations today.", "Needs more focus.", "Struggled today — needs support."],
        1: ["Very poor session.", "Significant difficulties observed.", "Urgent attention needed."],
    }

    for sid, (base, drift) in zip(sids, rating_trends):
        perf_days = sorted(random.sample(range(60), 25))
        for idx, i in enumerate(perf_days):
            day = start + timedelta(days=i)
            if day.weekday() >= 5: continue
            raw = base + drift * (idx / len(perf_days)) + random.uniform(-0.7, 0.7)
            rating = max(1, min(5, round(raw)))
            comment = random.choice(comments[rating])
            conn.execute("INSERT INTO performance (student_id, date, rating, comment) VALUES (?,?,?,?)",
                         (sid, day.isoformat(), rating, comment))

    # Fees
    fee_amounts = [1500, 2000, 1800, 1200, 2500, 1500, 2000, 1800]
    for sid, amt in zip(sids, fee_amounts):
        # 2 past payments + 1 upcoming
        conn.execute("INSERT INTO fees (student_id, amount, date, status, due_date) VALUES (?,?,?,?,?)",
                     (sid, amt, (today - timedelta(days=60)).isoformat(), "Paid", (today - timedelta(days=55)).isoformat()))
        conn.execute("INSERT INTO fees (student_id, amount, date, status, due_date) VALUES (?,?,?,?,?)",
                     (sid, amt, (today - timedelta(days=30)).isoformat(), "Paid", (today - timedelta(days=25)).isoformat()))
        status = "Paid" if random.random() > 0.4 else "Pending"
        conn.execute("INSERT INTO fees (student_id, amount, date, status, due_date) VALUES (?,?,?,?,?)",
                     (sid, amt, today.isoformat(), status, (today + timedelta(days=7)).isoformat()))

    conn.commit()
    conn.close()
    print(f"✅ Seeded {len(students)} students with 60 days of data.")

if __name__ == "__main__":
    seed()
