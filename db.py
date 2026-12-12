import os
import certifi
from motor.motor_asyncio import AsyncIOMotorClient

messages_collection = None

try:
    uri = os.getenv("MONGO_URI")
    if uri:
        client = AsyncIOMotorClient(
            uri,
            tlsCAFile=certifi.where(),
            tlsAllowInvalidCertificates=True,
            tlsInsecure=True,
            serverSelectionTimeoutMS=5000
        )
        db = client.sina_bot_db
        messages_collection = db.messages
    else:
        print("Warning: MONGO_URI is empty!")
except Exception as e:
    print(f"MongoDB Config Error: {e}")

async def init_db():
    pass

async def save_msg(user_id, role, content):
    if messages_collection is not None:
        await messages_collection.insert_one({
            "user_id": user_id,
            "role": role,
            "content": content
        })

async def get_history(user_id, limit=12):
    if messages_collection is None:
        return []
    cursor = messages_collection.find({"user_id": user_id}).sort("_id", -1).limit(limit)
    history = await cursor.to_list(length=limit)
    history.reverse()
    return [{"role": msg["role"], "content": msg["content"]} for msg in history]
