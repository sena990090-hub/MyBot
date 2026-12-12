import asyncio, os, time
from dotenv import load_dotenv
from aiogram import Bot, Dispatcher, F
from aiogram.types import Message
from aiogram.enums import ParseMode, ChatAction
import google.generativeai as genai
from aiohttp import web

from db import init_db, save_msg, get_history
from prompts import SYSTEM_PROMPT

load_dotenv()

genai.configure(api_key=os.getenv("OPENAI_API_KEY"))

model = genai.GenerativeModel(
    model_name="gemini-3.8-flash",
    system_instruction=SYSTEM_PROMPT,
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
    except Exception as e:
        history = [{"role": "user", "content": m.text}]

    contents = []
    for msg in history:
        if msg["role"] == "user":
            contents.append({"role": "user", "parts": [msg["content"]]})
        elif msg["role"] == "assistant":
            contents.append({"role": "model", "parts": [msg["content"]]})

    try:
        # درخواست استریم از هوش مصنوعی
        response = await model.generate_content_async(contents, stream=True)
        
        # ارسال یه پیام اولیه
        bot_msg = await m.answer("⏳ در حال نوشتن...")
        
        full_text = ""
        last_update_time = time.time()
        
        async for chunk in response:
            full_text += chunk.text
            # هر ۱ ثانیه متن رو آپدیت می‌کنیم تا تلگرام بلاک نشه
            if time.time() - last_update_time > 1.0:
                try:
                    await bot_msg.edit_text(full_text + " ✍️")
                    last_update_time = time.time()
                except Exception:
                    pass # اگه آپدیت سریع بود و تلگرام ارور داد، رد شو
        
        # ارسال نهایی متن کامل
        await bot_msg.edit_text(full_text)
        
        try:
            await save_msg(uid, "assistant", full_text)
        except Exception as e:
            print(f"DB Save Error: {e}")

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
