import asyncio, os, base64, aiohttp, time, re
from dotenv import load_dotenv
from aiogram import Bot, Dispatcher, F
from aiogram.types import Message, FSInputFile, BotCommand, BotCommandScopeDefault, BotCommandScopeChat
from aiogram.enums import ParseMode, ChatAction
from openai import AsyncOpenAI
from aiohttp import web
import edge_tts
from pydub import AudioSegment
import imageio_ffmpeg

from db import init_db, save_msg, get_history, add_user, get_users_count, get_all_users, set_bot_name, get_bot_name
from prompts import SYSTEM_PROMPT

load_dotenv()

# تنظیم مسیر ffmpeg برای تبدیل صدا
AudioSegment.converter = imageio_ffmpeg.get_ffmpeg_exe()

client = AsyncOpenAI(
    api_key=os.getenv("GROQ_API_KEY"),
    base_url="https://api.groq.com/openai/v1"
)

bot = Bot(os.getenv("BOT_TOKEN"))
dp = Dispatcher()
ADMIN_ID = int(os.getenv("ADMIN_ID", "0"))

cache = {"usd": None, "gold": None, "btc": None, "last_update": 0}

async def handle(request):
    return web.Response(text="Bot is running successfully!")

# ================= تنظیم منوی تلگرام =================
async def set_commands(bot: Bot):
    commands_default = [BotCommand(command="start", description="شروع مجدد ربات 🌱")]
    await bot.set_my_commands(commands=commands_default, scope=BotCommandScopeDefault())

    if ADMIN_ID != 0:
        try:
            commands_admin = [
                BotCommand(command="start", description="شروع مجدد ربات 🌱"),
                BotCommand(command="admin", description="👨‍💻 پنل مدیریت")
            ]
            await bot.set_my_commands(commands=commands_admin, scope=BotCommandScopeChat(chat_id=ADMIN_ID))
        except Exception as e:
            print(f"Could not set admin menu: {e}")

# ================= تابع تبدیل اعداد فارسی =================
def clean_text(text):
    persian_digits = "۰۱۲۳۴۵۶۷۸۹"
    english_digits = "0123456789"
    trans_table = str.maketrans(persian_digits, english_digits)
    text = text.translate(trans_table)
    words = {"یک": "1", "دو": "2", "سه": "3", "چهار": "4", "پنج": "5", "شش": "6", "هفت": "7", "هشت": "8", "نه": "9", "ده": "10"}
    for word, digit in words.items():
        text = text.replace(word, digit)
    return text

# ================= توابع دریافت قیمت زنده =================
async def get_live_prices():
    global cache
    if time.time() - cache["last_update"] < 60:
        return cache["usd"], cache["gold"], cache["btc"]

    usd_toman, gold_usd, btc_usd = None, None, None

    async with aiohttp.ClientSession() as session:
        try:
            async with session.get("https://api.nobitex.ir/v2/orderbook/USDTIRT", timeout=3) as resp:
                if resp.status == 200:
                    data = await resp.json()
                    usd_toman = float(data['lastTradePrice']) / 10
        except: pass
        if not usd_toman:
            try:
                async with session.get("https://api.bitpin.ir/v1/market/ticker/?symbol=USDT_IRT", timeout=3) as resp:
                    if resp.status == 200:
                        data = await resp.json()
                        usd_toman = float(data[0]['price'])
            except: pass
        if not usd_toman:
            try:
                async with session.get("https://api.wallex.ir/v1/markets/USDTIRT", timeout=3) as resp:
                    if resp.status == 200:
                        data = await resp.json()
                        usd_toman = float(data['result']['stats']['lastPrice'])
            except: pass

        try:
            async with session.get("https://api.gold-api.com/price/XAU", timeout=3) as resp:
                if resp.status == 200:
                    data = await resp.json()
                    gold_usd = float(data['price'])
        except: pass

        try:
            async with session.get("https://api.coinbase.com/v2/prices/BTC-USD/spot", timeout=3) as resp:
                if resp.status == 200:
                    data = await resp.json()
                    btc_usd = float(data['data']['amount'])
        except: pass

    cache["usd"], cache["gold"], cache["btc"] = usd_toman, gold_usd, btc_usd
    cache["last_update"] = time.time()
    
    return usd_toman, gold_usd, btc_usd

# ================= دستور استارت =================
@dp.message(F.text == "/start")
async def start(m: Message):
    await add_user(m.from_user.id)
    name = await get_bot_name(m.from_user.id)
    bot_name = name if name else "دستیار باهوش سینا"
    await m.answer(f"سلام! خوش اومدی 🌱 من {bot_name} هستم.\nمن می‌تونم عکس ببینم، ویس گوش بدم (و حتی ویس بفرستم!)، هوا رو بگم و قیمت‌های لحظه‌ای رو بهت بدم! چطوری؟")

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
    try:
        file = await bot.get_file(m.photo[-1].file_id)
        file_path = f"/tmp/{m.photo[-1].file_id}.jpg"
        await bot.download_file(file.file_path, file_path)
        
        with open(file_path, "rb") as f:
            base64_image = base64.b64encode(f.read()).decode('utf-8')
        
        resp = await client.chat.completions.create(
            model="qwen/qwen3.8-27b", 
            messages=[{"role": "user", "content": [
                {"type": "text", "text": "این عکس رو به فارسی تحلیل کن. توش چیه؟"},
                {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{base64_image}"}}
            ]}],
            max_tokens=500,
        )
        answer = resp.choices[0].message.content.strip()
        await m.answer(answer if answer else "متاسفانه نتونستم عکس رو تحلیل کنم.")
    except Exception as e:
        await m.answer(f"خطا در تحلیل عکس:\n{str(e)}")

# ================= پردازش ویس دریافتی =================
@dp.message(F.voice)
async def handle_voice(m: Message):
    await bot.send_chat_action(m.chat.id, ChatAction.TYPING)
    try:
        file = await bot.get_file(m.voice.file_id)
        file_path = f"/tmp/{m.voice.file_id}.ogg"
        await bot.download_file(file.file_path, file_path)
        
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

    # ۱. چک کردن هواشناسی
    if "هوا" in text:
        words = text.replace("هوا", "").replace("چطوره", "").replace("؟", "").strip().split()
        city = words[-1] if words else "Tehran" 
        try:
            async with aiohttp.ClientSession() as session:
                async with session.get(f"https://wttr.in/{city}?format=%C+%t+%w&lang=fa", timeout=5) as response:
                    if response.status == 200:
                        weather = await response.text()
                        return await m.answer(f"🌤 **هوای {city}:**\n{weather}")
        except: pass
        return await m.answer("متاسفانه نتونستم اطلاعات هوای این شهر رو پیدا کنم.")

    # ۲. دریافت اطلاعات زنده بازار
    usd, gold, btc = await get_live_prices()
    
    # ۳. محاسبات دقیق قیمت‌ها
    clean_query = clean_text(text)
    if any(k in clean_query for k in ["قیمت", "چنده", "چقدر", "دلار", "طلا", "بیت", "تتر", "تومان"]):
        if "بیت" in clean_query and btc:
            match = re.search(r'(\d+)\s*(?:تا\s*)?(?:بیت)', clean_query)
            qty = float(match.group(1)) if match else 1.0
            msg = f"💰 **قیمت {qty:g} بیت کوین:**\n{btc * qty:,.2f} دلار"
            if usd: msg += f"\n(معادل {btc * qty * usd:,.0f} تومان)"
            return await m.answer(msg)
        if "طلا" in clean_query and gold:
            gram_price = gold / 31.1034768
            match = re.search(r'(\d+)\s*(?:تا\s*)?گرم', clean_query)
            if match or "گرم" in clean_query:
                qty = float(match.group(1)) if match else 1.0
                total_usd = gram_price * qty
                msg = f"🏆 **قیمت {qty:g} گرم طلا:**\n{total_usd:,.2f} دلار"
                if usd: msg += f"\n(معادل {total_usd * usd:,.0f} تومان)"
                return await m.answer(msg)
            else:
                msg = f"🏆 **قیمت انس طلا:**\n{gold:,.2f} دلار"
                if usd: msg += f"\n(معادل {gold * usd:,.0f} تومان)"
                return await m.answer(msg)
        if ("دلار" in clean_query or "تتر" in clean_query) and usd:
            return await m.answer(f"💵 **قیمت دلار:**\n{usd:,.0f} تومان")

    # ۴. چت عادی (با حافظه)
    try:
        await save_msg(uid, "user", text)
        history = await get_history(uid)
        if not history: history = [{"role": "user", "content": text}]
    except: history = [{"role": "user", "content": text}]

    custom_name = await get_bot_name(uid)
    name_instruction = f"\n[نام فعلی تو برای این کاربر {custom_name} است. خودت را با این نام معرفی کن.]" if custom_name else ""

    live_info = f"\n[اطلاعات لحظه‌ای: دلار={usd} تومان، انس طلا={gold} دلار، بیت‌کوین={btc} دلار]"
    combined_system = SYSTEM_PROMPT + name_instruction + live_info

    messages = [{"role": "system", "content": combined_system}] + history

    try:
        resp = await client.chat.completions.create(
            model="openai/gpt-oss-120b", 
            messages=messages,
            temperature=0.7,
            max_tokens=300,
        )
        answer = resp.choices[0].message.content
        if not answer or not answer.strip():
            answer = "متاسفانه الان متوجه نشدم، میشه دقیق‌تر بپرسی؟ 🙏"
        else:
            answer = answer.strip()
            
        # ۵. بررسی ترفند تغییر نام
        name_match = re.search(r'\[SET_NAME:\s*(.*?)\]', answer)
        if name_match:
            new_name = name_match.group(1).strip()
            await set_bot_name(uid, new_name)
            answer = re.sub(r'\[SET_NAME:.*?\]', '', answer).strip()

        try: await save_msg(uid, "assistant", answer)
        except: pass

        # ۶. قابلیت ارسال ویس واقعی (به صورت دایره‌ای تلگرام)
        if any(w in text for w in ["ویس", "صدا", "بخون"]):
            await bot.send_chat_action(m.chat.id, ChatAction.RECORD_VOICE)
            try:
                voice_model = "fa-IR-FaridNeural"
                if any(w in text for w in ["زن", "دختر", "زنانه", "دخترونه", "مامان"]):
                    voice_model = "fa-IR-DilaraNeural"
                
                # ساخت فایل MP3
                communicate = edge_tts.Communicate(answer, voice_model)
                mp3_path = f"/tmp/voice_{uid}.mp3"
                await communicate.save(mp3_path)
                
                # تبدیل به OGG Opus برای اینکه در تلگرام دایره‌ای بشه
                ogg_path = f"/tmp/voice_{uid}.ogg"
                audio = AudioSegment.from_file(mp3_path, format="mp3")
                audio.export(ogg_path, format="ogg", codec="libopus")
                
                # ارسال به عنوان ویس (نه فایل صوتی)
                voice_file = FSInputFile(ogg_path)
                await m.answer_voice(voice_file, caption="🎙 این هم ویس درخواستی شما!")
                return
            except Exception as e:
                print(f"TTS Error: {e}")
                
        await m.answer(answer)
    except Exception as e:
        await m.answer(f"خطای هوش مصنوعی:\n{str(e)}")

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
    await set_commands(bot)
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
