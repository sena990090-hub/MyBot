import asyncio, os, base64, aiohttp, re
from dotenv import load_dotenv
from aiogram import Bot, Dispatcher, F
from aiogram.types import Message
from aiogram.enums import ParseMode, ChatAction
from openai import AsyncOpenAI
from aiohttp import web

from db import init_db, save_msg, get_history, add_user, get_users_count, get_all_users
from prompts import SYSTEM_PROMPT

load_dotenv()

client = AsyncOpenAI(
    api_key=os.getenv("GROQ_API_KEY"),
    base_url="https://api.groq.com/openai/v1"
)

bot = Bot(os.getenv("BOT_TOKEN"))
dp = Dispatcher()
ADMIN_ID = int(os.getenv("ADMIN_ID", "0"))

async def handle(request):
    return web.Response(text="Bot is running successfully!")

# ================= دستور استارت =================
@dp.message(F.text == "/start")
async def start(m: Message):
    await add_user(m.from_user.id)
    await m.answer("سلام! خوش اومدی 🌱 من دستیار باهوش سینا هستم.\nمن می‌تونم عکس ببینم، ویس گوش بدم، هوا رو بگم و قیمت‌ها رو (دلار و تومان) چک کنم! چطوری؟")

# ================= پنل ادمین =================
@dp.message(F.text == "/admin")
async def admin_panel(m: Message):
    if m.from_user.id != ADMIN_ID:
        return await m.answer("⛔️ شما دسترسی به پنل ادمین ندارید.")
    
    count = await get_users_count()
    users = await get_all_users()
    users_list = "\n".join([str(u) for u in list(users)[:10]])
    
    text = f"👨‍💻 **پنل مدیریت ربات**\n\n📊 **تعداد کل کاربران:** {count} نفر\n\n👥 **آیدی چند کاربر اخیر:**\n{users_list}\n\n... (بقیه در دیتابیس)"
    await m.answer(text)

# ================= تحلیل عکس (Vision) =================
@dp.message(F.photo)
async def handle_photo(m: Message):
    await bot.send_chat_action(m.chat.id, ChatAction.TYPING)
    
    file = await bot.get_file(m.photo[-1].file_id)
    file_path = f"/tmp/{m.photo[-1].file_id}.jpg"
    await bot.download_file(file.file_path, file_path)
    
    with open(file_path, "rb") as f:
        base64_image = base64.b64encode(f.read()).decode('utf-8')
    
    try:
        resp = await client.chat.completions.create(
            model="llama-3.2-11b-vision-preview", 
            messages=[
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": "این عکس رو به فارسی خیلی دقیق و کامل تحلیل کن. توش چیه؟"},
                        {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{base64_image}"}}
                    ]
                }
            ],
            max_tokens=500,
        )
        answer = resp.choices[0].message.content.strip()
        await m.answer(answer)
    except Exception as e:
        await m.answer(f"خطا در تحلیل عکس:\n{str(e)}")

# ================= پردازش ویس =================
@dp.message(F.voice)
async def handle_voice(m: Message):
    await bot.send_chat_action(m.chat.id, ChatAction.TYPING)
    
    file = await bot.get_file(m.voice.file_id)
    file_path = f"/tmp/{m.voice.file_id}.ogg"
    await bot.download_file(file.file_path, file_path)
    
    try:
        with open(file_path, "rb") as f:
            transcription = await client.audio.transcriptions.create(
                file=(file_path, f.read()),
                model="whisper-large-v3-turbo",
            )
        
        text = transcription.text
        await m.answer(f"🎙 **متن ویس شما:**\n{text}")
        
        await process_text(m, text)
        
    except Exception as e:
        await m.answer(f"خطا در پردازش ویس:\n{str(e)}")

# ================= توابع کمکی (هوا، قیمت، طلا، دلار) =================
async def get_weather(city):
    url = f"https://wttr.in/{city}?format=%C+%t+%w&lang=fa"
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(url, timeout=5) as response:
                if response.status == 200:
                    return await response.text()
    except Exception:
        pass
    return None

async def get_crypto_price(symbol):
    try:
        async with aiohttp.ClientSession() as session:
            url = f"https://api.coinbase.com/v2/prices/{symbol}-USD/spot"
            async with session.get(url, timeout=5) as response:
                if response.status == 200:
                    data = await response.json()
                    return float(data['data']['amount'])
    except Exception:
        pass
    return None

async def get_gold_price():
    try:
        async with aiohttp.ClientSession() as session:
            url = "https://api.gold-api.com/price/XAU"
            async with session.get(url, timeout=5) as response:
                if response.status == 200:
                    data = await response.json()
                    return float(data['price'])
    except Exception:
        pass
    return None

async def get_usd_to_toman():
    try:
        async with aiohttp.ClientSession() as session:
            # API نوبیتکس برای قیمت لحظه‌ای تتر (دلار)
            url = "https://api.nobitex.ir/v2/orderbook/USDTIRT"
            async with session.get(url, timeout=5) as response:
                if response.status == 200:
                    data = await response.json()
                    # قیمت به ریال برمی‌گرده، تقسیم بر ۱۰ می‌کنیم تا تومان بشه
                    return float(data['lastTradePrice']) / 10
    except Exception:
        pass
    return None

# ================= منطق پردازش متن =================
async def process_text(m: Message, text: str):
    uid = m.from_user.id
    await bot.send_chat_action(m.chat.id, ChatAction.TYPING)

    # ۱. چک کردن هواشناسی
    if "هوا" in text:
        words = text.replace("هوا", "").replace("چطوره", "").replace("؟", "").strip().split()
        city = words[-1] if words else "Tehran" 
        weather = await get_weather(city)
        if weather:
            return await m.answer(f"🌤 **هوای {city}:**\n{weather}")
        else:
            return await m.answer("متاسفانه نتونستم اطلاعات هوای این شهر رو پیدا کنم.")

    # ۲. چک کردن قیمت‌ها (با تبدیل به تومان)
    if "قیمت" in text or "بیت" in text or "دلار" in text or "اتریوم" in text or "طلا" in text:
        
        # گرفتن نرخ دلار به تومان
        usd_toman = await get_usd_to_toman()
        
        # قیمت طلا
        if "طلا" in text:
            price = await get_gold_price()
            if price:
                if "گرم" in text:
                    gram_price = price / 31.1034768
                    if usd_toman:
                        toman = gram_price * usd_toman
                        return await m.answer(f"🏆 **قیمت لحظه‌ای هر گرم طلا:**\n{gram_price:,.2f} دلار\n(معادل {toman:,.0f} تومان)")
                    return await m.answer(f"🏆 **قیمت لحظه‌ای هر گرم طلا:**\n{gram_price:,.2f} دلار")
                else:
                    if usd_toman:
                        toman = price * usd_toman
                        return await m.answer(f"🏆 **قیمت لحظه‌ای انس طلا:**\n{price:,.2f} دلار\n(معادل {toman:,.0f} تومان)")
                    return await m.answer(f"🏆 **قیمت لحظه‌ای انس طلا:**\n{price:,.2f} دلار")
                
        # قیمت بیت‌کوین
        elif "بیت" in text:
            price = await get_crypto_price("BTC")
            if price:
                if usd_toman:
                    toman = price * usd_toman
                    return await m.answer(f"💰 **قیمت بیت کوین:**\n{price:,.2f} دلار\n(معادل {toman:,.0f} تومان)")
                return await m.answer(f"💰 **قیمت بیت کوین:**\n{price:,.2f} دلار")
                
        # قیمت اتریوم
        elif "اتریوم" in text:
            price = await get_crypto_price("ETH")
            if price:
                if usd_toman:
                    toman = price * usd_toman
                    return await m.answer(f"💰 **قیمت اتریوم:**\n{price:,.2f} دلار\n(معادل {toman:,.0f} تومان)")
                return await m.answer(f"💰 **قیمت اتریوم:**\n{price:,.2f} دلار")
                
        # قیمت دلار
        elif "دلار" in text or "تتر" in text:
            if usd_toman:
                return await m.answer(f"💵 **قیمت لحظه‌ای دلار (تتر):**\n{usd_toman:,.0f} تومان")
            else:
                return await m.answer("متاسفانه الان نتونستم قیمت دلار رو بگیرم.")

    # ۳. چت عادی (با حافظه)
    try:
        await save_msg(uid, "user", text)
        history = await get_history(uid)
        if not history:
            history = [{"role": "user", "content": text}]
    except Exception:
        history = [{"role": "user", "content": text}]

    messages = [{"role": "system", "content": SYSTEM_PROMPT}] + history

    try:
        resp = await client.chat.completions.create(
            model="openai/gpt-oss-120b", 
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
        await m.answer(f"خطای هوش مصنوعی:\n{str(e)}")

# ================= دریافت پیام متنی =================
@dp.message(F.text)
async def handle_text(m: Message):
    await process_text(m, m.text)

# ================= اجرای ربات =================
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
