import asyncio, os, random
from dotenv import load_dotenv
from aiogram import Bot, Dispatcher, F
from aiogram.types import Message
from aiogram.enums import ParseMode, ChatAction
import google.generativeai as genai
from aiohttp import web

from db import init_db, save_msg, get_history
from prompts import SYSTEM_PROMPT

load_dotenv()

# اتصال مستقیم به هوش مصنوعی گوگل
genai.configure(api_key=os.getenv("OPENAI_API_KEY"))

# تنظیم مدل جدید و فعال گوگل (gemini-2.0-flash)
model = genai.GenerativeModel(
    model_name="gemini-2.0-flash",
    system_instruction=SYSTEM_PROMPT
)

bot = Bot(os.getenv("BOT_TOKEN"))
dp = Dispatcher()

# وب سرور کوچک برای اینکه Render رایگان راضی بشه
async def handle(request):
    return web.Response(text="Bot is running successfully!")

async def start_web_server():
    app = web.Application()
    app.router.add_get('/', handle)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, '0.0.0.0', int(os.getenv("PORT", 8080)))
    await site.start()

@dp.message(F.text == "/start")
async def start(m: Message):
    await m.answer("سلام! خوش اومدی 🌱 من دستیار باهوش سینا هستم. چطوری؟")

@dp.message(F.text)
async def chat(m: Message):
    uid = m.from_user.id
    await bot.send_chat_action(m.chat.id, ChatAction.TYPING)

    await save_msg(uid, "user", m.text)
    history = await get_history(uid)
    
    # تبدیل تاریخچه چت به فرمت مخصوص گوگل
    contents = []
    for msg in history:
        if msg["role"] == "user":
            contents.append({"role": "user", "parts": [msg["content"]]})
        elif msg["role"] == "assistant":
            contents.append({"role": "model", "parts": [msg["content"]]})

    try:
        # درخواست از گوگل
        response = await model.generate_content_async(contents)
        answer = response.text.strip()
        await save_msg(uid, "assistant", answer)

        await asyncio.sleep(random.uniform(0.8, 2.2))  # حس آدم‌مانند
        await m.answer(answer, parse_mode=ParseMode.HTML)
    except Exception as e:
        print(f"Error: {e}")
        await m.answer(f"خطای دقیق سیستم:\n{str(e)}") 

async def main():
    await init_db()
    asyncio.create_task(start_web_server())
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
