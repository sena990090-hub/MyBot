import os
from motor.motor_asyncio import AsyncIOMotorClient

# اتصال به دیتابیس ابری مونگو
client = AsyncIOMotorClient(os.getenv("MONGO_URI"))
db = client.sina_bot_db
messages_collection = db.messages

async def init_db():
    pass # دیتابیس مونگو خودش کارش رو انجام میده، نیازی به ساخت جدول نیست

async def save_msg(user_id, role, content):
    await messages_collection.insert_one({
        "user_id": user_id,
        "role": role,
        "content": content
    })

async def get_history(user_id, limit=12):
    # گرفتن آخرین پیام‌ها (نزولی) و برگردوندن به ترتیب قدیم به جدید
    cursor = messages_collection.find({"user_id": user_id}).sort("_id", -1).limit(limit)
    history = await cursor.to_list(length=limit)
    history.reverse()
    
    return [{"role": msg["role"], "content": msg["content"]} for msg in history]
