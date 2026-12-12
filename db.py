import os
import certifi
import dns.resolver
from motor.motor_asyncio import AsyncIOMotorClient

# ترفند عبور از فایروال Render با استفاده از DNS گوگل
dns.resolver.default_resolver = dns.resolver.Resolver(configure=False)
dns.resolver.default_resolver.nameservers = ['8.8.8.8']

messages_collection = None

async def init_db():
    global messages_collection
    uri = os.getenv("MONGO_URI")
    if not uri:
        print("ERROR: MONGO_URI is missing in Environment Variables!")
        return
    
    try:
        client = AsyncIOMotorClient(
            uri,
            tlsCAFile=certifi.where(),
            tlsAllowInvalidCertificates=True,
            serverSelectionTimeoutMS=5000
        )
        
        # پینگ کردن دیتابیس برای تست اتصال
        await client.admin.command('ping')
        db = client.sina_bot_db
        messages_collection = db.messages
        print("SUCCESS: Connected to MongoDB successfully!")
    except Exception as e:
        print(f"ERROR: Failed to connect to MongoDB: {e}")

async def save_msg(user_id, role, content):
    if messages_collection is not None:
        await messages_collection.insert_one({
            "user_id": user_id,
            "role": role,
            "content": content
        })

async def get_history(user_id, limit=10):
    if messages_collection is None:
        return []
    cursor = messages_collection.find({"user_id": user_id}).sort("_id", -1).limit(limit)
    history = await cursor.to_list(length=limit)
    history.reverse()
    return [{"role": msg["role"], "content": msg["content"]} for msg in history]
