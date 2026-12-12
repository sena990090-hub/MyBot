import asyncio, os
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

# تنظیمات مدل برای سرعت بالا
generation_config = {
    "temperature": 0.7,
    "max_output_tokens": 300, # جلوگیری از جواب‌های خیلی طولانی که زمان‌بره
}

model = genai.GenerativeModel(
    model_name="gemini-3.8-flash",
    system_instruction=SYSTEM_PROMPT,
    generation_config=generation_config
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
        print(f"DB Error: {e}")
        history = [{"role": "user", "content": m.text}]

    contents = []
    for msg in history:
        if msg["role"] == "user":
            contents.append({"role": "user", "parts": [msg["content"]]})
        elif msg["role"] == "assistant":
            contents.append({"role": "model", "parts": [msg["content"]]})

    try:
        response = await model.generate_content_async(contents)
        answer = response.text.strip()
        
        try:
            await save_msg(uid, "assistant", answer)
        except Exception as e:
            print(f"DB Save Error: {e}")

        await m.answer(answer, parse_mode=ParseMode.HTML)
    except Exception as e:
        print(f"AI Error: {e}")
        await m.answer(f"خطای هوش مصنوعی:\n{str(e)}") 

async def main():
    # ۱. اول وب‌سرور روشن میشه
    port = int(os.getenv("PORT", 8080))
    app = web.Application()
    app.router.add_get('/', handle)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, '0.0.0.0', port)
    await site.start()

    # ۲. بعد ربات تلگرام
    await init_db()
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
