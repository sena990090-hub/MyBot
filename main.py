import asyncio, os, base64, aiohttp, time, re, urllib.parse, random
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

from db import init_db, save_msg, get_history, add_user, get_users_count, get_all_users, set_bot_name, get_bot_name, redis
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

class AdminStates(StatesGroup):
    waiting_for_broadcast = State()

async def handle(request):
    return web.Response(text="Bot is running successfully!")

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

def clean_text(text):
    persian_digits = "۰۱۲۳۴۵۶۷۸۹"
    english_digits = "0123456789"
    text = text.translate(str.maketrans(persian_digits, english_digits))
    words = {"یک": "1", "دو": "2", "سه": "3", "چهار": "4", "پنج": "5", "شش": "6", "هفت": "7", "هشت": "8", "نه": "9", "ده": "10"}
    for word, digit in words.items():
        text = text.replace(word, digit)
    return text

async def get_live_prices():
    global cache
    if time.time() - cache["last_update"] < 60:
        return cache["usd"], cache["gold"], cache["btc"]
    usd, gold, btc = None, None, None
    async with aiohttp.ClientSession() as session:
        try:
            async with session.get("https://api.nobitex.ir/v2/orderbook/USDTIRT", timeout=3) as resp:
                if resp.status == 200: usd = float((await resp.json())['lastTradePrice']) / 10
        except: pass
        if not usd:
            try:
                async with session.get("https://api.bitpin.ir/v1/market/ticker/?symbol=USDT_IRT", timeout=3) as resp:
                    if resp.status == 200: usd = float((await resp.json())[0]['price'])
            except: pass
        if not usd:
            try:
                async with session.get("https://api.wallex.ir/v1/markets/USDTIRT", timeout=3) as resp:
                    if resp.status == 200: usd = float((await resp.json())['result']['stats']['lastPrice'])
            except: pass
        try:
            async with session.get("https://api.gold-api.com/price/XAU", timeout=3) as resp:
                if resp.status == 200: gold = float((await resp.json())['price'])
        except: pass
        try:
            async with session.get("https://api.coinbase.com/v2/prices/BTC-USD/spot", timeout=3) as resp:
                if resp.status == 200: btc = float((await resp.json())['data']['amount'])
        except: pass
    cache.update({"usd": usd, "gold": gold, "btc": btc, "last_update": time.time()})
    return usd, gold, btc

async def process_image_edit(m: Message, base64_image: str, edit_request: str):
    await m.answer("🎨 در حال تحلیل عکس و اعمال تغییرات شما...")
    try:
        resp = await client.chat.completions.create(
            model="qwen/qwen3.8-27b", 
            messages=[{"role": "user", "content": [
                {"type": "text", "text": f"You are an expert photo editor. Analyze this image carefully. The user wants to edit it with this request: '{edit_request}'. Generate a highly detailed English text-to-image prompt that recreates the image perfectly but with the requested edits applied. Output ONLY the final English prompt."},
                {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{base64_image}"}}
            ]}], max_tokens=300,
        )
        new_prompt = resp.choices[0].message.content.strip().replace('"', '').replace("'", "")
        
        seed = random.randint(1, 999999)
        encoded_prompt = urllib.parse.quote(new_prompt)
        # استفاده از مدل turbo برای سرعت و پایداری بیشتر + هدر User-Agent
        image_url = f"https://image.pollinations.ai/prompt/{encoded_prompt}?nologo=true&model=turbo&width=1024&height=1024&seed={seed}"
        
        headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
        success = False
        for attempt in range(5):
            try:
                async with aiohttp.ClientSession(headers=headers) as session:
                    async with session.get(image_url, timeout=120) as img_resp:
                        if img_resp.status == 200:
                            img_data = await img_resp.read()
                            img_path = f"/tmp/edited_{m.from_user.id}.jpg"
                            with open(img_path, "wb") as f:
                                f.write(img_data)
                            await m.answer_photo(photo=FSInputFile(img_path), caption=f"✨ **عکس با موفقیت ادیت شد!**\nدرخواست شما: {edit_request}")
                            success = True
                            break
            except Exception as e: print(f"Edit Attempt {attempt+1} error: {e}")
            await asyncio.sleep(3)
            
        if not success:
            await m.answer("متاسفانه سرور ادیت الان شلوغه. دوباره تلاش کن.")
    except Exception as e:
        await m.answer(f"خطا در ادیت عکس:\n{str(e)}")

@dp.message(F.text == "/start")
async def start(m: Message):
    await add_user(m.from_user.id)
    name = await get_bot_name(m.from_user.id)
    await m.answer(f"سلام! خوش اومدی 🌱 من {name or 'دستیار باهوش سینا'} هستم.\nمن می‌تونم عکس بسازم، ادیت کنم، ویس بفرستم و قیمت‌ها رو بگم! چطوری؟")

@dp.message(Command("admin"))
async def admin_panel(m: Message):
    if m.from_user.id != ADMIN_ID:
        return await m.answer("⛔️ شما دسترسی به پنل ادمین ندارید.")
    status = await redis.get("bot_status") or "active"
    status_text = "🟢 روشن (فعال)" if status == "active" else "🔴 خاموش (تعمیرات)"
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📢 ارسال پیام همگانی", callback_data="admin_broadcast")],
        [InlineKeyboardButton(text=f"وضعیت ربات: {status_text}", callback_data="admin_toggle")],
        [InlineKeyboardButton(text="📊 آمار کاربران", callback_data="admin_stats")]
    ])
    await m.answer("👨‍💻 **پنل مدیریت ربات**\nلطفاً یک گزینه را انتخاب کنید:", reply_markup=kb)

@dp.callback_query(F.data == "admin_stats")
async def admin_stats(call: CallbackQuery):
    count = await get_users_count()
    await call.message.answer(f"📊 **آمار ربات:**\n\nتعداد کل کاربران: {count} نفر")

@dp.callback_query(F.data == "admin_toggle")
async def admin_toggle(call: CallbackQuery):
    status = await redis.get("bot_status") or "active"
    new_status = "maintenance" if status == "active" else "active"
    await redis.set("bot_status", new_status)
    await call.message.answer(f"وضعیت ربات با موفقیت به **{new_status}** تغییر یافت.")

@dp.callback_query(F.data == "admin_broadcast")
async def admin_broadcast(call: CallbackQuery, state: FSMContext):
    await state.set_state(AdminStates.waiting_for_broadcast)
    await call.message.answer("📢 لطفاً متن پیام همگانی خود را ارسال کنید:")

@dp.message(AdminStates.waiting_for_broadcast)
async def process_broadcast(m: Message, state: FSMContext):
    await state.clear()
    users = await get_all_users()
    await m.answer(f"⏳ در حال ارسال پیام به {len(users)} کاربر...")
    success = 0
    for user_id in users:
        try:
            await bot.send_message(chat_id=int(user_id), text=m.text)
            success += 1
            await asyncio.sleep(0.05)
        except: pass
    await m.answer(f"✅ پیام همگانی برای {success} کاربر ارسال شد.")

@dp.message(F.photo)
async def handle_photo(m: Message):
    async with ChatActionSender.typing(bot=bot, chat_id=m.chat.id):
        try:
            file = await bot.get_file(m.photo[-1].file_id)
            file_path = f"/tmp/{m.photo[-1].file_id}.jpg"
            await bot.download_file(file.file_path, file_path)
            with open(file_path, "rb") as f:
                base64_image = base64.b64encode(f.read()).decode('utf-8')
            
            caption = m.caption or ""
            if caption:
                await process_image_edit(m, base64_image, caption)
            else:
                resp = await client.chat.completions.create(
                    model="qwen/qwen3.8-27b", 
                    messages=[{"role": "user", "content": [
                        {"type": "text", "text": "این عکس رو به فارسی تحلیل کن. توش چیه؟"},
                        {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{base64_image}"}}
                    ]}], max_tokens=500,
                )
                await m.answer(resp.choices[0].message.content.strip())
        except Exception as e:
            await m.answer(f"خطا در پردازش عکس:\n{str(e)}")

@dp.message(F.text)
async def handle_text(m: Message, state: FSMContext):
    status = await redis.get("bot_status")
    if status == "maintenance" and m.from_user.id != ADMIN_ID:
        return await m.answer("🤖 ربات در حال حاضر در حال بروزرسانی است.")

    uid = m.from_user.id
    text = m.text
    
    if m.reply_to_message and m.reply_to_message.photo:
        async with ChatActionSender.upload_photo(bot=bot, chat_id=m.chat.id):
            try:
                file = await bot.get_file(m.reply_to_message.photo[-1].file_id)
                file_path = f"/tmp/{m.reply_to_message.photo[-1].file_id}.jpg"
                await bot.download_file(file.file_path, file_path)
                with open(file_path, "rb") as f:
                    base64_image = base64.b64encode(f.read()).decode('utf-8')
                await process_image_edit(m, base64_image, text)
            except Exception as e:
                await m.answer(f"خطا در دریافت عکس ریپلای شده:\n{str(e)}")
        return

    is_image_request = False
    if "عکس" in text or "تصویر" in text:
        is_image_request = True

    if is_image_request:
        async with ChatActionSender.upload_photo(bot=bot, chat_id=m.chat.id):
            prompt = text
            for word in ["عکس", "تصویر", "بساز", "بکش", "تولید", "برام", "خودت", "یه", "یک"]:
                prompt = prompt.replace(word, "")
            prompt = prompt.strip()
            
            if not prompt:
                return await m.answer("لطفاً موضوع عکس را هم بنویسید. مثلاً: «عکس گربه با لباس قرمز»")
            
            await m.answer("⏳ در حال طراحی عکس (ممکن است تا ۱ دقیقه طول بکشد)...")
            
            try:
                enhance_resp = await client.chat.completions.create(
                    model="openai/gpt-oss-120b",
                    messages=[
                        {"role": "system", "content": "You are an expert AI image prompt generator. Translate the user's request into a highly detailed, descriptive English prompt for an image generator. Include details like lighting, environment, and quality (e.g., 'photorealistic, 8k, cinematic lighting'). Output ONLY the English prompt, nothing else."},
                        {"role": "user", "content": prompt}
                    ],
                    temperature=0.7, max_tokens=150,
                )
                enhanced_prompt = enhance_resp.choices[0].message.content.strip().replace('"', '').replace("'", "")
                
                seed = random.randint(1, 999999)
                encoded_prompt = urllib.parse.quote(enhanced_prompt)
                # تغییر مدل به turbo برای سرعت و پایداری بالاتر
                image_url = f"https://image.pollinations.ai/prompt/{encoded_prompt}?nologo=true&model=turbo&width=1024&height=1024&seed={seed}"
                
                headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
                success = False
                for attempt in range(5):
                    try:
                        async with aiohttp.ClientSession(headers=headers) as session:
                            async with session.get(image_url, timeout=120) as img_resp:
                                if img_resp.status == 200:
                                    img_data = await img_resp.read()
                                    img_path = f"/tmp/generated_{uid}.jpg"
                                    with open(img_path, "wb") as f:
                                        f.write(img_data)
                                    await m.answer_photo(photo=FSInputFile(img_path), caption=f"🎨 **عکس ساخته شد:**\n{prompt}")
                                    success = True
                                    break
                                else:
                                    print(f"Attempt {attempt+1} failed with status {img_resp.status}")
                    except Exception as e:
                        print(f"Attempt {attempt+1} error: {e}")
                    await asyncio.sleep(3) 
                
                if not success:
                    await m.answer("متاسفانه سرور عکس‌ساز الان شلوغ است. لطفا ۱ دقیقه دیگر دوباره تلاش کن.")
                    
            except Exception as e:
                await m.answer(f"خطا در ساخت عکس:\n{str(e)}")
        return

    await process_text(m, text)

async def process_text(m: Message, text: str):
    uid = m.from_user.id

    async with ChatActionSender.typing(bot=bot, chat_id=m.chat.id):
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

        usd, gold, btc = await get_live_prices()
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
            bot_msg = await m.answer("...Thinking")
            
            stream = await client.chat.completions.create(
                model="openai/gpt-oss-120b", 
                messages=messages, 
                temperature=0.7, 
                max_tokens=300,
                stream=True
            )
            
            full_text = ""
            last_edit_time = time.time()
            
            async for chunk in stream:
                if chunk.choices[0].delta.content:
                    full_text += chunk.choices[0].delta.content
                    if time.time() - last_edit_time > 1.0:
                        try:
                            await bot_msg.edit_text(full_text + " ✍️")
                        except Exception:
                            pass
                        last_edit_time = time.time()
            
            if not full_text.strip(): 
                full_text = "متاسفانه الان متوجه نشدم، میشه دقیق‌تر بپرسی؟ 🙏"
                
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
                        await m.answer_voice(FSInputFile(ogg_path), caption="🎙 این هم ویس درخواستی شما!")
                        return
                    except Exception as e: print(f"TTS Error: {e}")

        except Exception as e:
            await m.answer(f"خطای هوش مصنوعی:\n{str(e)}")

@dp.message(F.voice)
async def handle_voice(m: Message):
    status = await redis.get("bot_status")
    if status == "maintenance" and m.from_user.id != ADMIN_ID:
        return await m.answer("🤖 ربات در حال حاضر در حال بروزرسانی است.")
        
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
            await m.answer(f"🎙 **متن ویس شما:**\n{text}")
            await process_text(m, text)
        except Exception as e:
            await m.answer(f"خطا در پردازش ویس:\n{str(e)}")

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
