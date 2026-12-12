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
