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

model = genai.GenerativeModel(
    model_name="gemini-3.8-flash",
    system_instruction=SYSTEM_PROMPT
)

bot = Bot(os.getenv("BOT_TOKEN"))
dp = Dispatcher()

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
    
    contents = []
    for msg in history:
        if msg["role"] == "user":
            contents.append({"role": "user", "parts": [msg["content"]]})
        elif msg["role"] == "assistant":
            contents.append({"role": "model", "parts": [msg["content"]]})

    try:
        response = await model.generate_content_async(contents)
        answer = response.text.strip()
        await save_msg(uid, "assistant", answer)

        # دیگه خبری از asyncio.sleep نیست تا فوری جواب بده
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
