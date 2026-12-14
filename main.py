import asyncio, os, base64, aiohttp, time, re, urllib.parse, random, json, xml.etree.ElementTree as ET
from dotenv import load_dotenv
from aiogram import Bot, Dispatcher, F
from aiogram.types import Message, FSInputFile, BotCommand, BotCommandScopeDefault, BotCommandScopeChat, InlineKeyboardMarkup, InlineKeyboardButton, CallbackQuery
from aiogram.enums import ParseMode, ChatAction
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.utils.chat_action import ChatActionSender
from openai import AsyncOpenAI
from aiohttp import web
import edge_tts
from pydub import AudioSegment
import imageio_ffmpeg
from ddgs import DDGS

from db import init_db, save_msg, get_history, get_full_history, clear_history, add_user, get_users_count, get_all_users, set_bot_name, get_bot_name, redis, set_cache, get_cache
from prompts import SYSTEM_PROMPT

load_dotenv()
AudioSegment.converter = imageio_ffmpeg.get_ffmpeg_exe()

client = AsyncOpenAI(
    api_key=os.getenv("GROQ_API_KEY"),
    base_url="https://api.groq.com/openai/v1"
)

bot = Bot(os.getenv("BOT_TOKEN"))
dp = Dispatcher()
ADMIN_ID = int(os.getenv("ADMIN_ID", "0"))

cache = {"usd": None, "gold": None, "btc": None, "last_update": 0}

# ابزار ساختگی برای جلوگیری از خطای Tool choice is none در گروک
DUMMY_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "no_tool_needed",
            "description": "Do NOT call any tool. All needed data (weather, prices, web results) is already injected into the prompt text. Answer directly in Persian text.",
            "parameters": {
                "type": "object",
                "properties": {}
            }
        }
    }
]

class AdminStates(StatesGroup):
    waiting_for_broadcast = State()
    waiting_for_user_id = State()

async def handle(request):
    return web.Response(text="Bot is running successfully!")

# ================= تنظیم منوی تلگرام =================
async def set_commands(bot: Bot):
    commands_default = [
        BotCommand(command="start", description="شروع مجدد ربات"),
        BotCommand(command="reset", description="ریست چت و پاک کردن حافظه")
    ]
    await bot.set_my_commands(commands=commands_default, scope=BotCommandScopeDefault())
    if ADMIN_ID != 0:
        try:
            commands_admin = [
                BotCommand(command="start", description="شروع مجدد ربات"),
                BotCommand(command="reset", description="ریست چت و پاک کردن حافظه"),
                BotCommand(command="admin", description="پنل مدیریت")
            ]
            await bot.set_my_commands(commands=commands_admin, scope=BotCommandScopeChat(chat_id=ADMIN_ID))
        except Exception as e:
            print(f"Could not set admin menu: {e}")

def clean_text(text):
    persian_digits = "۰۱۲۳۴۵۶۷۸۹"
    english_digits = "0123456789"
    text = text.translate(str.maketrans(persian_digits, english_digits))
    words = {"یک": "1", "دو": "2", "سه": "3", "چهار": "4", "پنج": "5", "شش": "6", "هفت": "7", "هشت": "8", "نه": "9", "ده": "10"}
    for word, digit in words.items():
        text = text.replace(word, digit)
    return text

# ================= مدیریت شهر کاربر و انتظار برای شهر =================
IRAN_CITIES = [
    "تهران","اراک","مشهد","اصفهان","شیراز","تبریز","کرج","قم","اهواز","کرمانشاه",
    "رشت","یزد","کرمان","بندرعباس","زاهدان","ارومیه","ساری","گرگان","بجنورد","بیرجند",
    "بوشهر","ایلام","سنندج","همدان","زنجان","قزوین","خرم‌آباد","خرم آباد","شهرکرد","یاسوج",
    "سمنان","اردبیل","کاشان","دزفول","آبادان","خرمشهر","ملایر","بروجرد","ساوه","نجف‌آباد",
    "شاهرود","سبزوار","نیشابور","بابل","آمل","لاهیجان","انزلی","بندر انزلی","چالوس","نوشهر",
    "رامسر","قائم‌شهر","قائم شهر","خوی","مراغه","کیش","قشم","ماسال","رودسر","لنگرود"
]

def translate_weather_desc(desc: str) -> str:
    d = (desc or "").lower()
    mapping = [
        ("patchy rain nearby", "باران پراکنده در اطراف"),
        ("light rain shower", "رگبار سبک باران"),
        ("moderate rain", "باران متوسط"),
        ("heavy rain", "باران شدید"),
        ("light rain", "باران سبک"),
        ("patchy snow nearby", "برف پراکنده در اطراف"),
        ("light snow", "برف سبک"),
        ("moderate snow", "برف متوسط"),
        ("heavy snow", "برف شدید"),
        ("blowing snow", "کولاک برف"),
        ("blizzard", "کولاک شدید"),
        ("mist", "مه رقیق"),
        ("fog", "مه"),
        ("freezing fog", "مه یخ‌زده"),
        ("overcast", "کاملاً ابری"),
        ("cloudy", "ابری"),
        ("partly cloudy", "نیمه‌ابری"),
        ("sunny", "آفتابی"),
        ("clear", "صاف"),
        ("thundery outbreaks", "رعد و برق"),
        ("patchy light rain", "باران سبک پراکنده"),
        ("rain", "بارانی"),
        ("snow", "برفی"),
    ]
    for en, fa in mapping:
        if en in d:
            return fa
    if re.search(r"[a-zA-Z]", d):
        return "وضعیت جوی متغیر"
    return desc

async def set_user_city(uid, city):
    if redis:
        await redis.set(f"city:{uid}", city)

async def get_user_city(uid):
    if redis:
        val = await redis.get(f"city:{uid}")
        if val:
            return val.decode('utf-8') if isinstance(val, bytes) else val
    return None

async def set_await_city(uid):
    if redis:
        await redis.set(f"await_city:{uid}", "1", ex=300)

async def is_await_city(uid):
    if redis:
        val = await redis.get(f"await_city:{uid}")
        return bool(val)
    return False

async def clear_await_city(uid):
    if redis:
        await redis.delete(f"await_city:{uid}")

def extract_city(text: str):
    t = text.strip()
    for city in IRAN_CITIES:
        if city in t:
            return city
    m = re.search(r"من\s+(?:در\s+|توی\s+|تو\s+|از\s+)?(?:شهر\s+)?([آ-ی‌]+?)(?:م|ام| هستم| زندگی می‌کنم| ساکنم)?$", t)
    if m:
        cand = m.group(1)
        if len(cand) >= 3 and cand not in ["خوبم","بد نیستم","اینجام","تنهام","گیجم"]:
            return cand
    m2 = re.search(r"شهرم\s+([آ-ی‌]+)", t)
    if m2:
        return m2.group(1)
    if len(t.split()) == 1 and len(t) >= 3 and re.match(r"^[آ-ی‌]+$", t) and t not in ["سلام","خوبی","چطوری","خوبه","اوکی","نمیدونم"]:
        return t
    return None

# ================= هواشناسی فارسی و پیش‌بینی ۳ روزه =================
async def fetch_weather_json(city: str):
    url = f"https://wttr.in/{urllib.parse.quote(city)}?format=j1&lang=fa"
    headers = {"User-Agent": "Mozilla/5.0"}
    try:
        async with aiohttp.ClientSession(headers=headers) as session:
            async with session.get(url, timeout=10) as resp:
                if resp.status == 200:
                    txt = await resp.text()
                    if "Unknown location" in txt or "Sorry" in txt:
                        return None
                    return json.loads(txt)
    except Exception as e:
        print(f"Weather fetch error: {e}")
    return None

def format_weather_fa(city: str, data: dict, ask_forecast: bool = False):
    cc_list = data.get("current_condition", [])
    if not cc_list:
        return None
    cc = cc_list[0]
    temp_c = cc.get("temp_C", "?")
    feels_c = cc.get("FeelsLikeC", temp_c)
    wind_kmh = cc.get("windspeedKmph", "?")
    humidity = cc.get("humidity", "?")
    
    desc = ""
    if cc.get("lang_fa") and isinstance(cc["lang_fa"], list):
        desc = cc["lang_fa"][0].get("value", "")
    if not desc and cc.get("weatherDesc"):
        desc = translate_weather_desc(cc["weatherDesc"][0].get("value", ""))
    if re.search(r"[a-zA-Z]", desc):
        desc = translate_weather_desc(desc)
        
    current_text = (
        f"هوای {city}:\n"
        f"🌡 دما: {temp_c}°C (حس می‌شود {feels_c}°C)\n"
        f"☁️ وضعیت: {desc}\n"
        f"💨 باد: {wind_kmh} کیلومتر بر ساعت\n"
        f"💧 رطوبت: {humidity}٪"
    )
    
    days = data.get("weather", [])
    day_names = ["امروز", "فردا", "پس‌فردا"]
    snow_events = []
    rain_events = []
    general_forecast = []
    
    for idx, d in enumerate(days[:3]):
        dname = day_names[idx] if idx < 3 else d.get("date", "")
        max_t = d.get("maxtempC", "?")
        min_t = d.get("mintempC", "?")
        general_forecast.append(f"• {dname}: {min_t} تا {max_t}°C")
        
        for h in d.get("hourly", []):
            t_str = h.get("time", "0")
            try:
                hour = int(t_str) // 100
            except:
                hour = 0
            snow_ch = int(h.get("chanceofsnow", 0) or 0)
            rain_ch = int(h.get("chanceofrain", 0) or 0)
            temp = h.get("tempC", "?")
            h_desc = ""
            if h.get("lang_fa") and isinstance(h["lang_fa"], list):
                h_desc = h["lang_fa"][0].get("value", "")
            if not h_desc and h.get("weatherDesc"):
                h_desc = translate_weather_desc(h["weatherDesc"][0].get("value", ""))
            if re.search(r"[a-zA-Z]", h_desc):
                h_desc = translate_weather_desc(h_desc)
            if snow_ch >= 30:
                snow_events.append(f"❄️ {dname} ساعت {hour}: احتمال {snow_ch}٪ (دما {temp}°C - {h_desc})")
            if rain_ch >= 40:
                rain_events.append(f"🌧 {dname} ساعت {hour}: احتمال {rain_ch}٪ (دما {temp}°C - {h_desc})")
                
    if ask_forecast:
        parts = [current_text, "\n📅 پیش‌بینی کلی ۳ روز آینده:"] + general_forecast
        if snow_events:
            parts.append("\n❄️ زمان‌های محتمل برف:\n" + "\n".join(snow_events[:5]))
        else:
            parts.append("\n❄️ در ۳ روز آینده احتمال برف قابل‌توجهی نیست.")
        if rain_events:
            parts.append("\n🌧 زمان‌های محتمل باران:\n" + "\n".join(rain_events[:4]))
        return "\n".join(parts)
    return current_text

async def handle_weather_request(m: Message, text: str, city: str):
    data = await fetch_weather_json(city)
    if not data:
        return await m.answer(f"متاسفانه اطلاعات هوای {city} رو پیدا نکردم. مطمئنی اسم شهر درسته؟")
    await set_user_city(m.from_user.id, city)
    ask_forecast = any(w in text for w in ["برف", "بارون", "باران", "پیش‌بینی", "کی"])
    out = format_weather_fa(city, data, ask_forecast=ask_forecast)
    if out:
        return await m.answer(out)
    return await m.answer("نتونستم اطلاعات هوا رو پردازش کنم.")

# ================= وب، خبر و قیمت =================
async def web_search(query: str, max_results: int = 5):
    cached = await get_cache(f"search:{query}")
    if cached:
        return json.loads(cached)
    try:
        def _search():
            with DDGS() as ddgs:
                return list(ddgs.text(query, max_results=max_results))
        results = await asyncio.to_thread(_search)
        await set_cache(f"search:{query}", json.dumps(results, ensure_ascii=False), 300)
        return results
    except Exception as e:
        print(f"Web search error: {e}")
        return []

async def get_latest_news(topic: str = "ایران"):
    cached = await get_cache(f"news:{topic}")
    if cached:
        return cached
    try:
        url = f"https://news.google.com/rss/search?q={urllib.parse.quote(topic)}&hl=fa&gl=IR&ceid=IR:fa"
        async with aiohttp.ClientSession() as session:
            async with session.get(url, timeout=10) as resp:
                if resp.status == 200:
                    xml_text = await resp.text()
                    root = ET.fromstring(xml_text)
                    items = root.findall(".//item")[:5]
                    news_list = [f"• {item.findtext('title') or ''}" for item in items]
                    result = "\n".join(news_list)
                    if result:
                        await set_cache(f"news:{topic}", result, 600)
                    return result
    except Exception as e:
        print(f"News error: {e}")
    return ""

async def get_live_prices():
    global cache
    if time.time() - cache["last_update"] < 60:
        return cache["usd"], cache["gold"], cache["btc"]
    usd, gold, btc = None, None, None
    headers = {"User-Agent": "Mozilla/5.0"}
    async with aiohttp.ClientSession(headers=headers) as session:
        try:
            async with session.get("https://api.tetherland.com/currencies", timeout=5) as resp:
                if resp.status == 200:
                    d = await resp.json()
                    usd = float(d["data"]["currencies"]["USDT"]["price"])
        except: pass
        if not usd:
            try:
                async with session.get("https://api.nobitex.ir/v2/orderbook/USDTIRT", timeout=4) as resp:
                    if resp.status == 200:
                        d = await resp.json()
                        usd = float(d["lastTradePrice"]) / 10
            except: pass
        if not usd:
            try:
                async with session.get("https://api.bitpin.ir/v1/market/ticker/?symbol=USDT_IRT", timeout=4) as resp:
                    if resp.status == 200:
                        d = await resp.json()
                        usd = float(d[0]["price"])
            except: pass
        if not usd:
            try:
                async with session.get("https://api.wallex.ir/v1/markets/USDTIRT", timeout=4) as resp:
                    if resp.status == 200:
                        d = await resp.json()
                        usd = float(d["result"]["stats"]["lastPrice"])
            except: pass

        try:
            async with session.get("https://api.gold-api.com/price/XAU", timeout=4) as resp:
                if resp.status == 200:
                    gold = float((await resp.json())["price"])
        except: pass
        try:
            async with session.get("https://api.coinbase.com/v2/prices/BTC-USD/spot", timeout=4) as resp:
                if resp.status == 200:
                    btc = float((await resp.json())["data"]["amount"])
        except: pass

    cache.update({"usd": usd, "gold": gold, "btc": btc, "last_update": time.time()})
    return usd, gold, btc

# ================= ساخت و ادیت عکس =================
async def generate_image_pollinations(prompt: str) -> bytes:
    seed = random.randint(1, 999999)
    encoded_prompt = urllib.parse.quote(prompt)
    image_url = f"https://image.pollinations.ai/prompt/{encoded_prompt}?nologo=true&model=flux&width=1024&height=1024&seed={seed}"
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
    async with aiohttp.ClientSession(headers=headers) as session:
        for attempt in range(5):
            try:
                async with session.get(image_url, timeout=90) as img_resp:
                    if img_resp.status == 200:
                        return await img_resp.read()
            except Exception as e:
                print(f"Attempt {attempt+1} error: {e}")
            await asyncio.sleep(3)
    raise Exception("سرور عکس‌ساز شلوغ است. لطفا دوباره تلاش کن.")

async def handle_image_creation(m: Message, prompt: str):
    await m.answer("⏳ در حال طراحی عکس...")
    try:
        enhance_resp = await client.chat.completions.create(
            model="openai/gpt-oss-120b",
            messages=[
                {"role": "system", "content": "You are a professional AI image prompt translator. Translate the user's Persian request into English. Describe the subject accurately and literally. Output ONLY the English translation."},
                {"role": "user", "content": prompt}
            ],
            temperature=0.4, max_tokens=100,
            tools=DUMMY_TOOLS, tool_choice="auto"
        )
        enhanced_prompt = enhance_resp.choices[0].message.content.strip().replace('"', '').replace("'", "")
        img_bytes = await generate_image_pollinations(enhanced_prompt)
        img_path = f"/tmp/generated_{m.from_user.id}.jpg"
        with open(img_path, "wb") as f:
            f.write(img_bytes)
        await m.answer_photo(photo=FSInputFile(img_path), caption=f"عکس ساخته شد:\n{prompt}")
    except Exception as e:
        await m.answer(f"خطا در ساخت عکس:\n{str(e)}")

async def handle_image_edit(m: Message, prompt: str, image_bytes: bytes):
    await m.answer("🎨 در حال تحلیل و ادیت عکس...")
    try:
        base64_image = base64.b64encode(image_bytes).decode('utf-8')
        resp = await client.chat.completions.create(
            model="qwen/qwen3.8-27b", 
            messages=[{"role": "user", "content": [
                {"type": "text", "text": f"You are an expert photo editor. Analyze this image carefully. The user wants to edit it with this request: '{prompt}'. Generate a highly detailed English text-to-image prompt that recreates the image perfectly but with the requested edits applied. Output ONLY the final English prompt."},
                {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{base64_image}"}}
            ]}], max_tokens=300,
        )
        new_prompt = resp.choices[0].message.content.strip().replace('"', '').replace("'", "")
        img_bytes = await generate_image_pollinations(new_prompt)
        img_path = f"/tmp/edited_{m.from_user.id}.jpg"
        with open(img_path, "wb") as f:
            f.write(img_bytes)
        await m.answer_photo(photo=FSInputFile(img_path), caption=f"عکس ادیت شد:\n{prompt}")
    except Exception as e:
        await m.answer(f"خطا در ادیت عکس:\n{str(e)}")

# ================= دستورات پایه =================
@dp.message(F.text == "/start")
async def start(m: Message):
    await add_user(m.from_user.id)
    await clear_await_city(m.from_user.id)
    await m.answer("سلام من سینا هستم میتونی با من صحبت کنی")

@dp.message(Command("reset"))
async def reset_chat(m: Message):
    await clear_history(m.from_user.id)
    await clear_await_city(m.from_user.id)
    await m.answer("حافظه چت پاک شد. از نو شروع کنیم.")

# ================= پنل ادمین =================
@dp.message(Command("admin"))
async def admin_panel(m: Message):
    if m.from_user.id != ADMIN_ID:
        return await m.answer("⛔️ دسترسی نداری.")
    status = await redis.get("bot_status") or "active"
    status_text = "🟢 روشن (فعال)" if status == "active" else "🔴 خاموش (تعمیرات)"
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📢 ارسال پیام همگانی", callback_data="admin_broadcast")],
        [InlineKeyboardButton(text="📜 چت کاربران", callback_data="admin_user_chats")],
        [InlineKeyboardButton(text=f"وضعیت ربات: {status_text}", callback_data="admin_toggle")],
        [InlineKeyboardButton(text="📊 آمار کاربران", callback_data="admin_stats")]
    ])
    await m.answer("👨‍💻 پنل مدیریت\nیک گزینه رو انتخاب کن:", reply_markup=kb)

@dp.callback_query(F.data == "admin_stats")
async def admin_stats(call: CallbackQuery):
    count = await get_users_count()
    await call.message.answer(f"📊 آمار:\n\nتعداد کل کاربران: {count} نفر")

@dp.callback_query(F.data == "admin_toggle")
async def admin_toggle(call: CallbackQuery):
    status = await redis.get("bot_status") or "active"
    new_status = "maintenance" if status == "active" else "active"
    await redis.set("bot_status", new_status)
    await call.message.answer(f"وضعیت ربات به {new_status} تغییر کرد.")

@dp.callback_query(F.data == "admin_broadcast")
async def admin_broadcast(call: CallbackQuery, state: FSMContext):
    await state.set_state(AdminStates.waiting_for_broadcast)
    await call.message.answer("📢 متن پیام همگانی رو بفرست:")

@dp.message(AdminStates.waiting_for_broadcast)
async def process_broadcast(m: Message, state: FSMContext):
    await state.clear()
    users = await get_all_users()
    await m.answer(f"⏳ در حال ارسال به {len(users)} کاربر...")
    success = 0
    for user_id in users:
        try:
            await bot.send_message(chat_id=int(user_id), text=m.text)
            success += 1
            await asyncio.sleep(0.05)
        except: pass
    await m.answer(f"✅ پیام برای {success} کاربر ارسال شد.")

@dp.callback_query(F.data == "admin_user_chats")
async def admin_user_chats(call: CallbackQuery, state: FSMContext):
    if call.from_user.id != ADMIN_ID: return await call.answer("⛔️")
    users = await get_all_users()
    if not users: return await call.message.answer("هیچ کاربری ثبت نشده.")
    await state.set_state(AdminStates.waiting_for_user_id)
    user_list = "\n".join([f"• {u}" for u in list(users)[:20]])
    await call.message.answer(f"📜 کاربران موجود:\n{user_list}\n\nآیدی عددی کاربر مورد نظر رو بفرست:\n(برای لغو بنویس: cancel)")

@dp.message(AdminStates.waiting_for_user_id)
async def show_user_chat(m: Message, state: FSMContext):
    if m.from_user.id != ADMIN_ID: return
    if m.text.strip().lower() == "cancel":
        await state.clear()
        return await m.answer("لغو شد.")
    try: target_id = int(m.text.strip())
    except: return await m.answer("آیدی باید عدد باشه.")
    await state.clear()
    history = await get_full_history(target_id, limit=50)
    if not history: return await m.answer(f"چتی برای {target_id} پیدا نشد.")
    custom_name = await get_bot_name(target_id)
    text = f"📜 چت کاربر `{target_id}`"
    if custom_name: text += f"\n📝 نام ربات: {custom_name}"
    text += f"\n💬 تعداد پیام‌ها: {len(history)}\n\n"
    for msg in history[-25:]:
        role = "👤 کاربر" if msg["role"] == "user" else "🤖 سینا"
        content = msg["content"][:300] + ("..." if len(msg["content"]) > 300 else "")
        text += f"{role}:\n{content}\n\n"
    await m.answer(text[:4000])

# ================= پردازش عکس دریافتی =================
@dp.message(F.photo)
async def handle_photo(m: Message):
    async with ChatActionSender.typing(bot=bot, chat_id=m.chat.id):
        try:
            file = await bot.get_file(m.photo[-1].file_id)
            file_path = f"/tmp/{m.photo[-1].file_id}.jpg"
            await bot.download_file(file.file_path, file_path)
            with open(file_path, "rb") as f:
                image_bytes = f.read()
                base64_image = base64.b64encode(image_bytes).decode('utf-8')
            caption = m.caption or ""
            if caption and any(w in caption for w in ["ادیت", "تغییر", "درست"]):
                await handle_image_edit(m, caption, image_bytes)
            elif caption:
                await handle_image_creation(m, caption)
            else:
                resp = await client.chat.completions.create(
                    model="qwen/qwen3.8-27b", 
                    messages=[{"role": "user", "content": [
                        {"type": "text", "text": "این عکس رو به فارسی تحلیل کن. توش چیه؟"},
                        {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{base64_image}"}}
                    ]}], max_tokens=600,
                )
                await m.answer(resp.choices[0].message.content.strip())
        except Exception as e:
            await m.answer(f"خطا در پردازش عکس:\n{str(e)}")

# ================= پردازش متن =================
@dp.message(F.text)
async def handle_text(m: Message, state: FSMContext):
    current_state = await state.get_state()
    if current_state == AdminStates.waiting_for_user_id.state:
        return await show_user_chat(m, state)
    if current_state == AdminStates.waiting_for_broadcast.state:
        return await process_broadcast(m, state)
    
    status = await redis.get("bot_status")
    if status == "maintenance" and m.from_user.id != ADMIN_ID:
        return await m.answer("🤖 ربات در حال بروزرسانیه.")
    uid = m.from_user.id
    text = m.text
    
    if m.reply_to_message and m.reply_to_message.photo:
        async with ChatActionSender.upload_photo(bot=bot, chat_id=m.chat.id):
            try:
                file = await bot.get_file(m.reply_to_message.photo[-1].file_id)
                file_path = f"/tmp/{m.reply_to_message.photo[-1].file_id}.jpg"
                await bot.download_file(file.file_path, file_path)
                with open(file_path, "rb") as f:
                    image_bytes = f.read()
                await handle_image_edit(m, text, image_bytes)
            except Exception as e:
                await m.answer(f"خطا در دریافت عکس:\n{str(e)}")
        return

    is_image_request = False
    action_words = ["بساز", "بکش", "تولید", "طراحی", "رسم"]
    if any(w in text for w in action_words) and ("عکس" in text or "تصویر" in text or "نقاشی" in text):
        is_image_request = True
    elif text.strip().startswith(("عکس ", "تصویر ")) and len(text) < 50:
        if not any(w in text for w in ["چرا", "سرور", "شلوغ", "چیه", "کجاست"]):
            is_image_request = True

    if is_image_request:
        async with ChatActionSender.upload_photo(bot=bot, chat_id=m.chat.id):
            prompt = text
            for word in ["عکس", "تصویر", "بساز", "بکش", "تولید", "برام", "خودت", "یه", "یک", "درست", "کن", "طراحی", "رسم"]:
                prompt = prompt.replace(word, "")
            prompt = prompt.strip()
            if not prompt: return await m.answer("موضوع عکس رو هم بگو.")
            await handle_image_creation(m, prompt)
        return

    if await is_await_city(uid):
        city = extract_city(text)
        if city:
            await clear_await_city(uid)
            await handle_weather_request(m, text + " هوا برف باران پیش‌بینی", city)
            return

    await process_text(m, text)

async def process_text(m: Message, text: str):
    uid = m.from_user.id
    async with ChatActionSender.typing(bot=bot, chat_id=m.chat.id):
        # ۱. هواشناسی
        weather_keywords = ["هوا", "دما", "دمای", "سردمه", "گرممه", "برف", "بارون", "باران", "پیش‌بینی"]
        if any(k in text for k in weather_keywords):
            city = extract_city(text)
            if not city:
                city = await get_user_city(uid)
            if city:
                await handle_weather_request(m, text, city)
                return
            await set_await_city(uid)
            empathy = ""
            if "سردمه" in text:
                empathy = "پس یه لباس گرم بپوش و یه چای گرم بخور، سرما نخوری. "
            elif "گرممه" in text:
                empathy = "یه آب خنک بخور و یه جای خنک بشین. "
            return await m.answer(f"{empathy}راستی کجایی؟ اسم شهرت رو بگو تا دما و هوای شهرت (و زمان برف/باران) رو دقیق چک کنم.")

        # ۲. قیمت‌ها
        usd, gold, btc = await get_live_prices()
        clean_query = clean_text(text)
        if any(k in clean_query for k in ["قیمت", "چنده", "چقدر", "دلار", "طلا", "بیت", "تتر", "تومان"]):
            if "بیت" in clean_query and btc:
                match = re.search(r'(\d+)\s*(?:تا\s*)?(?:بیت)', clean_query)
                qty = float(match.group(1)) if match else 1.0
                msg = f"قیمت {qty:g} بیت کوین:\n{btc * qty:,.2f} دلار"
                if usd: msg += f"\n(معادل {btc * qty * usd:,.0f} تومان)"
                return await m.answer(msg)
            if "طلا" in clean_query and gold:
                gram_price = gold / 31.1034768
                match = re.search(r'(\d+)\s*(?:تا\s*)?گرم', clean_query)
                if match or "گرم" in clean_query:
                    qty = float(match.group(1)) if match else 1.0
                    total_usd = gram_price * qty
                    msg = f"قیمت {qty:g} گرم طلا:\n{total_usd:,.2f} دلار"
                    if usd: msg += f"\n(معادل {total_usd * usd:,.0f} تومان)"
                    return await m.answer(msg)
                else:
                    msg = f"قیمت انس طلا:\n{gold:,.2f} دلار"
                    if usd: msg += f"\n(معادل {gold * usd:,.0f} تومان)"
                    return await m.answer(msg)
            if ("دلار" in clean_query or "تتر" in clean_query) and usd:
                return await m.answer(f"قیمت دلار:\n{usd:,.0f} تومان")

        # ۳. جستجوی وب و اخبار
        is_web_request = any(w in text for w in ["جستجو", "سرچ", "بگرد", "پیدا کن", "خبر", "اخبار", "آنلاین"])
        web_context = ""
        if is_web_request:
            if any(w in text for w in ["خبر", "اخبار"]):
                topic = text.replace("خبر", "").replace("اخبار", "").replace("بگو", "").replace("بده", "").strip() or "ایران"
                news = await get_latest_news(topic)
                if news:
                    web_context = f"\n[اخبار لحظه‌ای درباره {topic}]:\n{news}\n"
            else:
                query = text.replace("جستجو", "").replace("سرچ", "").replace("بگرد", "").replace("پیدا کن", "").replace("آنلاین", "").strip()
                if query:
                    results = await web_search(query)
                    if results:
                        lines = [f"- {r.get('title', '')}: {r.get('body', '')[:200]}" for r in results]
                        web_context = f"\n[نتایج جستجوی وب برای '{query}']:\n" + "\n".join(lines) + "\n"

        # ۴. چت با حافظه
        try:
            await save_msg(uid, "user", text)
            history = await get_history(uid)
            if not history: history = [{"role": "user", "content": text}]
        except: history = [{"role": "user", "content": text}]

        custom_name = await get_bot_name(uid)
        name_instruction = f"\n[نام فعلی تو برای این کاربر {custom_name} است. خودت را با این نام معرفی کن.]" if custom_name else ""
        live_info = f"\n[اطلاعات لحظه‌ای: دلار={usd} تومان، انس طلا={gold} دلار، بیت‌کوین={btc} دلار]"
        
        combined_system = SYSTEM_PROMPT + name_instruction + live_info + web_context
        
        messages = [{"role": "system", "content": combined_system}] + history + [
            {"role": "system", "content": "یادآوری بسیار مهم: تو سینا هستی، آروم و خودی. هیچ ابزاری (Tool) در دسترس تو نیست و نباید هیچ ابزاری صدا بزنی. تمام اطلاعات لازم از قبل در متن بالا به تو داده شده است. اگر اطلاعات وب یا هواشناسی بالا هست ازش استفاده کن. فقط و فقط متن فارسی طبیعی و کوتاه جواب بده."}
        ]

        bot_msg = await m.answer("...Thinking")
        try:
            stream = await client.chat.completions.create(
                model="openai/gpt-oss-120b", 
                messages=messages, 
                temperature=0.65, 
                max_tokens=800,
                stream=True,
                tools=DUMMY_TOOLS,
                tool_choice="auto"
            )
            full_text = ""
            last_edit_time = time.time()
            async for chunk in stream:
                if not chunk.choices:
                    continue
                delta = chunk.choices[0].delta
                if delta and getattr(delta, "content", None):
                    full_text += delta.content
                    if time.time() - last_edit_time > 1.0:
                        try:
                            await bot_msg.edit_text(full_text + " ✍️")
                        except Exception: pass
                        last_edit_time = time.time()
            
            if not full_text.strip(): 
                full_text = "متوجه نشدم، یه بار دیگه بگو."
                
            name_match = re.search(r'\[SET_NAME:\s*(.*?)\]', full_text)
            if name_match:
                await set_bot_name(uid, name_match.group(1).strip())
                full_text = re.sub(r'\[SET_NAME:.*?\]', '', full_text).strip()

            await bot_msg.edit_text(full_text)
            try: await save_msg(uid, "assistant", full_text)
            except: pass

            if any(w in text for w in ["ویس", "صدا", "بخون"]):
                async with ChatActionSender.record_voice(bot=bot, chat_id=m.chat.id):
                    try:
                        voice_model = "fa-IR-FaridNeural"
                        if any(w in text for w in ["زن", "دختر", "زنانه", "دخترونه", "مامان"]):
                            voice_model = "fa-IR-DilaraNeural"
                        communicate = edge_tts.Communicate(full_text, voice_model)
                        mp3_path = f"/tmp/voice_{uid}.mp3"
                        await communicate.save(mp3_path)
                        ogg_path = f"/tmp/voice_{uid}.ogg"
                        audio = AudioSegment.from_file(mp3_path, format="mp3")
                        audio.export(ogg_path, format="ogg", codec="libopus")
                        await m.answer_voice(FSInputFile(ogg_path), caption="ویس درخواستی:")
                        return
                    except Exception as e: print(f"TTS Error: {e}")
        except Exception as e:
            print(f"Stream error: {e}")
            # تلاش مجدد بدون استریم و با پیام سیستمی سخت‌گیرانه‌تر
            try:
                fallback_messages = messages + [
                    {"role": "system", "content": "پاسخ را مستقیم و فقط به صورت متن ساده بنویس. هیچ tool call یا ساختار JSON تولید نکن."}
                ]
                resp = await client.chat.completions.create(
                    model="openai/gpt-oss-120b",
                    messages=fallback_messages,
                    temperature=0.65,
                    max_tokens=800,
                    tools=DUMMY_TOOLS,
                    tool_choice="auto"
                )
                full_text = resp.choices[0].message.content
                if not full_text or not full_text.strip():
                    full_text = "الان متوجه نشدم، یه بار دیگه بگو."
                await bot_msg.edit_text(full_text)
                try: await save_msg(uid, "assistant", full_text)
                except: pass
            except Exception as e2:
                await bot_msg.edit_text(f"خطای هوش مصنوعی:\n{str(e2)}")

# ================= پردازش ویس دریافتی =================
@dp.message(F.voice)
async def handle_voice(m: Message):
    status = await redis.get("bot_status")
    if status == "maintenance" and m.from_user.id != ADMIN_ID:
        return await m.answer("🤖 ربات در حال بروزرسانیه.")
    async with ChatActionSender.typing(bot=bot, chat_id=m.chat.id):
        try:
            file = await bot.get_file(m.voice.file_id)
            file_path = f"/tmp/{m.voice.file_id}.ogg"
            await bot.download_file(file.file_path, file_path)
            with open(file_path, "rb") as f:
                transcription = await client.audio.transcriptions.create(
                    file=(file_path, f.read()), model="whisper-large-v3-turbo",
                )
            text = transcription.text
            await m.answer(f"متن ویس:\n{text}")
            await process_text(m, text)
        except Exception as e:
            await m.answer(f"خطا در پردازش ویس:\n{str(e)}")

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
    await dp.start_polling(bot, drop_pending_updates=True)

if __name__ == "__main__":
    asyncio.run(main())
