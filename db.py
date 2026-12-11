import aiosqlite

DB = "memory.db"

async def init_db():
    async with aiosqlite.connect(DB) as db:
        await db.execute("""
        CREATE TABLE IF NOT EXISTS messages(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            role TEXT,
            content TEXT
        )""")
        await db.commit()

async def save_msg(user_id, role, content):
    async with aiosqlite.connect(DB) as db:
        await db.execute(
            "INSERT INTO messages(user_id, role, content) VALUES(?,?,?)",
            (user_id, role, content)
        )
        await db.commit()

async def get_history(user_id, limit=12):
    async with aiosqlite.connect(DB) as db:
        cur = await db.execute(
            "SELECT role, content FROM messages WHERE user_id=? ORDER BY id DESC LIMIT ?",
            (user_id, limit)
        )
        rows = await cur.fetchall()
    return [{"role": r, "content": c} for r, c in reversed(rows)]
