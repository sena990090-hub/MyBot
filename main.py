import asyncio, os
from dotenv import load_dotenv
from aiogram import Bot, Dispatcher, F
from aiogram.types import Message
from aiogram.enums import ParseMode, ChatAction
from openai import AsyncOpenAI
from aiohttp import web

from db import init_db, save_msg, get_history
from prompts import SYSTEM_PROMPT

load_dotenv()

# اتصال به Groq با استفاده از کتابخانه OpenAI
client = AsyncOpenAI(
    api_key=os.getenv("GROQ_API_KEY"),
    base_url="https://api.groq.com/openai/v1"
)

bot = Bot(os.getenv("BOT_TOKEN"))
dp = Dispatcher()

async def handle(request):
    return web.Response(text="Bot is running successfully!")

@dp.message(F.text == "/start")
async def start(m: Message):
    await m.answer("سلام! خوش اومدی 🌱 من دستیار باهوش سینا هستم. چطوری؟")

@dp.message(F.text)
async def chat(m: Message):
    uid = m.from_user.id
    await bot.send_chat_action(m.chat.id, ChatAction.TYPING)

    try:
        await save_msg(uid, "user", m.text)
        history = await get_history(uid)
        if not history:
            history = [{"role": "user", "content": m.text}]
    except Exception:
        history = [{"role": "user", "content": m.text}]

    messages = [{"role": "system", "content": SYSTEM_PROMPT}] + history

    try:
        resp = await client.chat.completions.create(
            model="llama-3.3-70b-versatile",  # مدل بسیار سریع و باهوش
            messages=messages,
            temperature=0.7,
            max_tokens=300,
        )
        answer = resp.choices[0].message.content.strip()
        
        try:
            await save_msg(uid, "assistant", answer)
        except Exception:
            pass

        await m.answer(answer, parse_mode=ParseMode.HTML)
    except Exception as e:
        print(f"AI Error: {e}")
        await m.answer(f"خطای هوش مصنوعی:\n{str(e)}") 

async def main():
    port = int(os.getenv("PORT", 8080))
    app = web.Application()
    app.router.add_get('/', handle)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, '0.0.0.0', port)
    await site.start()

    await init_db()
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
