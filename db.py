import os
import json
from upstash_redis.asyncio import Redis

redis = None
url = os.getenv("UPSTASH_REDIS_REST_URL")
token = os.getenv("UPSTASH_REDIS_REST_TOKEN")

if url and token:
    redis = Redis(url=url, token=token)

async def init_db():
    pass

async def add_user(user_id):
    if redis:
        await redis.sadd("bot_users", str(user_id))

async def get_users_count():
    if redis:
        return await redis.scard("bot_users")
    return 0

async def get_all_users():
    if redis:
        return await redis.smembers("bot_users")
    return []

async def save_msg(user_id, role, content):
    if not redis: return
    key = f"chat:{user_id}"
    history_str = await redis.get(key)
    history = json.loads(history_str) if history_str else []
    history.append({"role": role, "content": content})
    if len(history) > 10:
        history = history[-10:]
    await redis.set(key, json.dumps(history, ensure_ascii=False))

async def get_history(user_id, limit=10):
    if not redis: return []
    key = f"chat:{user_id}"
    history_str = await redis.get(key)
    if not history_str: return []
    history = json.loads(history_str)
    return history[-limit:]

async def get_full_history(user_id, limit=50):
    if not redis: return []
    key = f"chat:{user_id}"
    history_str = await redis.get(key)
    if not history_str: return []
    history = json.loads(history_str)
    return history[-limit:]

async def clear_history(user_id):
    if redis:
        await redis.delete(f"chat:{user_id}")

async def set_bot_name(user_id, name):
    if redis:
        await redis.set(f"bot_name:{user_id}", name)

async def get_bot_name(user_id):
    if redis:
        name = await redis.get(f"bot_name:{user_id}")
        if name:
            return name.decode('utf-8') if isinstance(name, bytes) else name
    return None

# ---------- کش جستجو و اخبار ----------
async def set_cache(key: str, value: str, ex: int = 300):
    if redis:
        await redis.set(f"cache:{key}", value, ex=ex)

async def get_cache(key: str):
    if redis:
        val = await redis.get(f"cache:{key}")
        if val:
            return val.decode('utf-8') if isinstance(val, bytes) else val
    return None
