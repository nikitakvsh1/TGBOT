import sqlite3

DB_NAME = "sentences.db"

sentences = [
    "Предложение 1",
    "Предложение 2",
    "Предложение 3",
    # ... сюда можно вставить до 100 предложений ...
    "Предложение 100"
]

def fill_db():
    conn = sqlite3.connect(DB_NAME)
    cur = conn.cursor()
    cur.executemany("INSERT INTO sentences (text) VALUES (?)", [(s,) for s in sentences])
    conn.commit()
    conn.close()
    print(f"✅ В базу добавлено {len(sentences)} предложений.")

if __name__ == "__main__":
    fill_db()