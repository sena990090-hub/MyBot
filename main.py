import asyncio, os, base64, aiohttp, time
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

# کش برای جلوگیری از درخواست‌های تکراری (هر ۱ دقیقه آپدیت میشه)
cache = {"usd": None, "gold": None, "btc": None, "last_update": 0}

async def handle(request):
    return web.Response(text="Bot is running successfully!")

# ================= توابع دریافت قیمت زنده =================
async def get_live_prices():
    global cache
    if time.time() - cache["last_update"] < 60:
        return cache["usd"], cache["gold"], cache["btc"]

    usd_toman = None
    gold_usd = None
    btc_usd = None

    async with aiohttp.ClientSession() as session:
        # ۱. قیمت دلار
        try:
            async with session.get("https://api.nobitex.ir/v2/orderbook/USDTIRT", timeout=3) as resp:
                if resp.status == 200:
                    data = await resp.json()
                    usd_toman = float(data['lastTradePrice']) / 10
        except:
            pass
        if not usd_toman:
            try:
                async with session.get("https://api.bitpin.ir/v1/market/ticker/?symbol=USDT_IRT", timeout=3) as resp:
                    if resp.status == 200:
                        data = await resp.json()
                        usd_toman = float(data[0]['price'])
            except:
                pass

        # ۲. قیمت انس طلا
        try:
            async with session.get("https://api.gold-api.com/price/XAU", timeout=3) as resp:
                if resp.status == 200:
                    data = await resp.json()
                    gold_usd = float(data['price'])
        except:
            pass

        # ۳. قیمت بیت‌کوین
        try:
            async with session.get("https://api.coinbase.com/v2/prices/BTC-USD/spot", timeout=3) as resp:
                if resp.status == 200:
                    data = await resp.json()
                    btc_usd = float(data['data']['amount'])
        except:
            pass

    cache["usd"] = usd_toman
    cache["gold"] = gold_usd
    cache["btc"] = btc_usd
    cache["last_update"] = time.time()
    
    return usd_toman, gold_usd, btc_usd

# ================= دستور استارت =================
@dp.message(F.text == "/start")
async def start(m: Message):
    await add_user(m.from_user.id)
    await m.answer("سلام! خوش اومدی 🌱 من دستیار باهوش سینا هستم.\nمن می‌تونم عکس ببینم، ویس گوش بدم، هوا رو بگم و قیمت‌های لحظه‌ای (دلار، طلا، بیت‌کوین) رو بهت بدم! چطوری؟")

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
        if not answer:
            answer = "متاسفانه نتونستم عکس رو تحلیل کنم."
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

# ================= منطق پردازش متن =================
async def process_text(m: Message, text: str):
    uid = m.from_user.id
    await bot.send_chat_action(m.chat.id, ChatAction.TYPING)

    # ۱. چک کردن هواشناسی (چون به API جدا نیاز داره)
    if "هوا" in text:
        words = text.replace("هوا", "").replace("چطوره", "").replace("؟", "").strip().split()
        city = words[-1] if words else "Tehran" 
        try:
            async with aiohttp.ClientSession() as session:
                async with session.get(f"https://wttr.in/{city}?format=%C+%t+%w&lang=fa", timeout=5) as response:
                    if response.status == 200:
                        weather = await response.text()
                        return await m.answer(f"🌤 **هوای {city}:**\n{weather}")
        except:
            return await m.answer("متاسفانه نتونستم اطلاعات هوای این شهر رو پیدا کنم.")

    # ۲. دریافت اطلاعات زنده بازار
    usd_toman, gold_usd, btc_usd = await get_live_prices()
    
    # تزریق اطلاعات به صورت یک دستورالعمل واحد (جلوگیری از خطای پیام خالی)
    live_data_prompt = f"""
    [اطلاعات لحظه‌ای بازار - همین الان دریافت شد]
    - قیمت دلار (تتر): {usd_toman if usd_toman else 'نامشخص'} تومان
    - قیمت انس طلا: {gold_usd if gold_usd else 'نامشخص'} دلار
    - قیمت بیت‌کوین: {btc_usd if btc_usd else 'نامشخص'} دلار
    
    راهنما: اگر کاربر درباره قیمت طلا پرسید، قیمت انس را تقسیم بر 31.1034768 کن تا قیمت یک گرم به دست آید. سپس آن را در قیمت دلار ضرب کن تا قیمت به تومان به دست آید. هر سوالی پرسید با این اطلاعات دقیق جواب بده.
    """
    
    combined_system = f"{SYSTEM_PROMPT}\n\n{live_data_prompt}"

    # ۳. چت عادی (با حافظه)
    try:
        await save_msg(uid, "user", text)
        history = await get_history(uid)
        if not history:
            history = [{"role": "user", "content": text}]
    except Exception:
        history = [{"role": "user", "content": text}]

    messages = [{"role": "system", "content": combined_system}] + history

    try:
        resp = await client.chat.completions.create(
            model="openai/gpt-oss-120b", 
            messages=messages,
            temperature=0.7,
            max_tokens=300,
        )
        answer = resp.choices[0].message.content
        
        # چک کردن خالی نبودن پیام
        if not answer or not answer.strip():
            answer = "متاسفانه الان متوجه نشدم، میشه دوباره بپرسی؟ 🙏"
        else:
            answer = answer.strip()
            
        try:
            await save_msg(uid, "assistant", answer)
        except Exception:
            pass
            
        # ارسال بدون فرمت HTML که کرش نکنه
        await m.answer(answer)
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
