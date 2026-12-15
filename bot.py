"""
Qunta Bangla Hub v5 Mega Update - Telegram Mini App video bot
  * Bot  : captcha + force join + Mini App button + refer & earn
  * App  : webapp/index.html (single file Mini App, 12 themes)
  * Admin: /admin  (password unlock) -> everything via inline keyboard
  * Extra: clone bots, auto-post to channels/groups, ads (txt/html/link/monetag),
           file-share bot delivery (auto delete), coins, likes, favorites
"""
import os
import re
import json
import time
import html
import hmac
import random
import hashlib
import contextvars
import sqlite3
import asyncio
import logging
import secrets
import mimetypes
from datetime import datetime, timezone, timedelta
from pathlib import Path
from urllib.parse import parse_qsl

from dotenv import load_dotenv
from aiohttp import web, ClientSession
from telegram import Update, Bot, InlineKeyboardButton as B, InlineKeyboardMarkup as M, WebAppInfo, MenuButtonWebApp
from telegram.error import BadRequest
from telegram.ext import (
    Application, CommandHandler, CallbackQueryHandler, MessageHandler,
    ChatMemberHandler, ChatJoinRequestHandler, ContextTypes, TypeHandler, filters,
)

load_dotenv()
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("videohub")
h = html.escape

BASE = Path(__file__).parent
BOT_TOKEN = os.environ["BOT_TOKEN"].strip()
ADMINS = {int(x) for x in re.split(r"[,\s]+", os.environ["ADMIN_CHAT_ID"].strip()) if x}
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "").strip()
if not ADMIN_PASSWORD:
    raise RuntimeError("ADMIN_PASSWORD is required. Set a strong password in .env.")
FILE_BOT_TOKEN = os.getenv("FILE_BOT_TOKEN", "").strip()
PORT = int(os.getenv("PORT", "8080"))
DB_PATH = os.getenv("DB_PATH", "vhub.db")
PROTECT = os.getenv("PROTECT_CONTENT", "true").lower() == "true"
AUTO_APPROVE = os.getenv("AUTO_APPROVE", "false").lower() == "true"
MINIAPP_SHORT = os.getenv("MINIAPP_SHORTNAME", "").strip()
DEFAULT_ZONE = os.getenv("MONETAG_ZONE", "").strip()
WEBAPP_URL = os.getenv("WEBAPP_URL", "").strip().rstrip("/")
if not WEBAPP_URL and os.getenv("RAILWAY_PUBLIC_DOMAIN"):
    WEBAPP_URL = "https://" + os.environ["RAILWAY_PUBLIC_DOMAIN"].strip()
TZ = timezone(timedelta(hours=6))  # Dhaka

BOTS = {}          # bot_id -> Application
TOKEN_INFO = {}    # token -> (bot_id, username)   (main + clones, for initData check)
CLONE_APPS = {}    # clone row id -> Application
MAIN_ID = 0
FILE_BOT_ID = 0
FILE_BOT_USER = ""
UNLOCK = {}        # admin user id -> unlocked until (epoch)
FAILS = {}         # admin user id -> [fail count, lock until]
RATE = {}
MEDIA_SESSIONS = {}
TASKS = set()

THEMES = [
    ("neon", "💜 Neon"), ("ocean", "🌊 Ocean"), ("sunset", "🌇 Sunset"), ("emerald", "🌿 Emerald"),
    ("midnight", "🌙 Midnight"), ("light", "☀️ Light"), ("rose", "🌸 Rose"), ("cyber", "🤖 Cyber"),
    ("royal", "👑 Royal"), ("fire", "🔥 Fire"), ("mint", "🍃 Mint"), ("glass", "🔮 Glass"),
    ("aurora", "🌌 Aurora"), ("crimson", "🔴 Crimson"), ("sapphire", "💎 Sapphire"), ("matrix", "🟢 Matrix"),
    ("lavender", "🪻 Lavender"), ("carbon", "⚫ Carbon"), ("candy", "🍬 Candy"), ("arctic", "❄️ Arctic"),
]

BIO = (
    "🔥 বাংলাদেশি ভাইরাল ভিডিও, টিকটকার ভাইরাল, ইনস্টাগ্রাম ভাইরাল ভিডিও দেখতে "
    "নিচের গ্রুপ/চ্যানেলগুলোতে জয়েন করুন।\n\n✅ জয়েন করার পর Verify বাটনে চাপ দিন।"
)

# ---------------------------------------------------------------- DB
db = sqlite3.connect(DB_PATH, check_same_thread=False)
db.executescript("""
CREATE TABLE IF NOT EXISTS users(
  user_id INTEGER PRIMARY KEY, name TEXT, username TEXT, first_date TEXT,
  verified INTEGER DEFAULT 0, captcha_ok INTEGER DEFAULT 0, coins INTEGER DEFAULT 0,
  ref_by INTEGER, banned INTEGER DEFAULT 0, bot_id INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS channels(
  id INTEGER PRIMARY KEY AUTOINCREMENT, chat_id TEXT, link TEXT, title TEXT);
CREATE TABLE IF NOT EXISTS join_requests(user_id INTEGER, chat_id TEXT, PRIMARY KEY(user_id, chat_id));
CREATE TABLE IF NOT EXISTS targets(
  id INTEGER PRIMARY KEY AUTOINCREMENT, chat_id TEXT, title TEXT, bot_id INTEGER, active INTEGER DEFAULT 1,
  UNIQUE(chat_id, bot_id));
CREATE TABLE IF NOT EXISTS categories(id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT);
CREATE TABLE IF NOT EXISTS captions(id INTEGER PRIMARY KEY AUTOINCREMENT, category_id INTEGER DEFAULT 0, text TEXT);
CREATE TABLE IF NOT EXISTS videos(
  id INTEGER PRIMARY KEY AUTOINCREMENT, category_id INTEGER DEFAULT 0, file_id TEXT, kind TEXT,
  caption TEXT DEFAULT '', thumb_id TEXT DEFAULT '', duration INTEGER DEFAULT 0, created_at INTEGER,
  storage_msg_id INTEGER DEFAULT 0, posted INTEGER DEFAULT 0, views INTEGER DEFAULT 0,
  likes INTEGER DEFAULT 0, hidden INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS likes(user_id INTEGER, video_id INTEGER, PRIMARY KEY(user_id, video_id));
CREATE TABLE IF NOT EXISTS favs(user_id INTEGER, video_id INTEGER, PRIMARY KEY(user_id, video_id));
CREATE TABLE IF NOT EXISTS viewlog(user_id INTEGER, video_id INTEGER, ts INTEGER, PRIMARY KEY(user_id, video_id));
CREATE TABLE IF NOT EXISTS watched(user_id INTEGER, video_id INTEGER, ts INTEGER, PRIMARY KEY(user_id, video_id));
CREATE TABLE IF NOT EXISTS refs(referred INTEGER PRIMARY KEY, referrer INTEGER, ts INTEGER);
CREATE TABLE IF NOT EXISTS grants(token TEXT PRIMARY KEY, user_id INTEGER, video_id INTEGER, ts INTEGER, used INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS adprog(user_id INTEGER, video_id INTEGER, done INTEGER DEFAULT 0, tok TEXT, tok_ts INTEGER,
  PRIMARY KEY(user_id, video_id));
CREATE TABLE IF NOT EXISTS ads(id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT, value TEXT, active INTEGER DEFAULT 1);
CREATE TABLE IF NOT EXISTS clones(id INTEGER PRIMARY KEY AUTOINCREMENT, token TEXT UNIQUE, username TEXT);
CREATE TABLE IF NOT EXISTS captcha(user_id INTEGER PRIMARY KEY, answer INTEGER);
CREATE TABLE IF NOT EXISTS sent(chat_id INTEGER, message_id INTEGER, delete_at INTEGER, bot_id INTEGER);
CREATE TABLE IF NOT EXISTS settings(k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE IF NOT EXISTS user_languages(user_id INTEGER PRIMARY KEY, lang TEXT DEFAULT 'en');
CREATE TABLE IF NOT EXISTS user_reports(id INTEGER PRIMARY KEY AUTOINCREMENT, reporter_id INTEGER, target_id INTEGER, reason TEXT, created_at INTEGER, status TEXT DEFAULT 'open');
CREATE TABLE IF NOT EXISTS video_reports(id INTEGER PRIMARY KEY AUTOINCREMENT, reporter_id INTEGER, video_id INTEGER, reason TEXT, created_at INTEGER, status TEXT DEFAULT 'open');
CREATE INDEX IF NOT EXISTS idx_videos_category ON videos(category_id, hidden, id);
CREATE INDEX IF NOT EXISTS idx_watched_user_ts ON watched(user_id, ts DESC);
CREATE INDEX IF NOT EXISTS idx_video_reports_status ON video_reports(status, id DESC);
CREATE INDEX IF NOT EXISTS idx_user_reports_status ON user_reports(status, id DESC);
""")
# Backward-compatible schema migration: preserve all V5 data.
try:
    db.execute("ALTER TABLE videos ADD COLUMN is_short INTEGER DEFAULT 0")
except sqlite3.OperationalError:
    pass
try:
    db.execute("ALTER TABLE videos ADD COLUMN external_url TEXT DEFAULT ''")
except sqlite3.OperationalError:
    pass
# Clone isolation + per-clone Mini App name (existing clones keep full video access: share=1).
for _sql in (
    "ALTER TABLE videos ADD COLUMN owner_bot INTEGER DEFAULT 0",
    "ALTER TABLE clones ADD COLUMN share INTEGER DEFAULT 1",
    "ALTER TABLE clones ADD COLUMN title TEXT DEFAULT ''",
):
    try:
        db.execute(_sql)
    except sqlite3.OperationalError:
        pass
# Per-clone isolation: each clone has its own categories / force-join channels / captions / settings / panel password.
for _sql in (
    "ALTER TABLE categories ADD COLUMN owner_bot INTEGER DEFAULT 0",
    "ALTER TABLE channels ADD COLUMN owner_bot INTEGER DEFAULT 0",
    "ALTER TABLE captions ADD COLUMN owner_bot INTEGER DEFAULT 0",
    "ALTER TABLE clones ADD COLUMN admin_pass TEXT DEFAULT ''",
):
    try:
        db.execute(_sql)
    except sqlite3.OperationalError:
        pass
db.execute("CREATE TABLE IF NOT EXISTS clone_settings(clone_id INTEGER, k TEXT, v TEXT, PRIMARY KEY(clone_id,k))")
db.commit()
# Category controls migration: keeps every existing category and video mapping intact.
for _sql in (
    "ALTER TABLE categories ADD COLUMN active INTEGER DEFAULT 1",
    "ALTER TABLE categories ADD COLUMN sort_order INTEGER DEFAULT 0",
):
    try:
        db.execute(_sql)
    except sqlite3.OperationalError:
        pass
# Fill stable ordering for categories created by older versions.
db.execute("UPDATE categories SET sort_order=id WHERE sort_order=0")
db.execute("CREATE INDEX IF NOT EXISTS idx_videos_shorts ON videos(is_short, hidden, id)")
db.commit()
# Rename only the old untouched default title; preserve any custom admin title.
try:
    db.execute("UPDATE settings SET v='Qunta Bangla Hub' WHERE k='title' AND v='🔥 Viral Video Hub'")
    db.commit()
except sqlite3.Error:
    log.exception("Could not migrate default app title")

DEFAULTS = {
    "theme": "neon", "title": "Qunta Bangla Hub", "ads_needed": "3", "ad_seconds": "5",
    "post_interval": "5", "delete_after": "120", "feed_ad_every": "4", "coin_per_ref": "1",
    "coin_cost": "1", "interstitial": "1", "banner": "1", "captcha": "1", "show_chips": "1",
    "auto_approve": "1" if AUTO_APPROVE else "0", "post_enabled": "1", "storage_chat": "", "last_post": "0",
    "force_join_enabled": "1", "auto_captcha_report": "1", "report_threshold": "3",
    "direct_video_send": "0", "image_link_send": "0", "shorts_enabled": "1", "reel_ad_minutes": "3",
}

SEED_LINKS = [
    ("Channel 1", "https://t.me/+x4csW4vCV_w4ZDNl"),
    ("Channel 2", "https://t.me/+-JHlXily5M83MTE9"),
]


def q(sql, args=(), one=False, commit=False):
    cur = db.execute(sql, args)
    if commit:
        db.commit()
    return cur.fetchone() if one else cur.fetchall()


def ex(sql, args=()):
    cur = db.execute(sql, args)
    db.commit()
    return cur


SCOPE = contextvars.ContextVar("scope", default=0)   # 0 = main bot, otherwise clones.id of the bot handling this update/request


def S(k):
    sc = SCOPE.get()
    if sc:
        r = q("SELECT v FROM clone_settings WHERE clone_id=? AND k=?", (sc, k), one=True)
        if r:
            return r[0]
    r = q("SELECT v FROM settings WHERE k=?", (k,), one=True)
    return r[0] if r else DEFAULTS.get(k, "")


def Si(k):
    try:
        return int(float(S(k)))
    except Exception:
        return 0


def setS(k, v):
    sc = SCOPE.get()
    if sc:
        ex("INSERT INTO clone_settings(clone_id,k,v) VALUES(?,?,?) ON CONFLICT(clone_id,k) DO UPDATE SET v=excluded.v",
           (sc, k, str(v)))
        return
    ex("INSERT INTO settings(k,v) VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", (k, str(v)))


def now():
    return int(time.time())


def today():
    return datetime.now(TZ).strftime("%Y-%m-%d")


if not q("SELECT 1 FROM channels", one=True):
    for t, l in SEED_LINKS:
        ex("INSERT INTO channels(chat_id, link, title) VALUES('',?,?)", (l, t))
if DEFAULT_ZONE and not q("SELECT 1 FROM ads", one=True):
    ex("INSERT INTO ads(kind,value) VALUES('monetag',?)",
       (json.dumps({"zone": DEFAULT_ZONE, "src": "//libtl.com/sdk.js", "sdk": f"show_{DEFAULT_ZONE}"}),))


# ---------------------------------------------------------------- generic helpers
def spawn(coro):
    t = asyncio.create_task(coro)
    TASKS.add(t)
    t.add_done_callback(TASKS.discard)


def main_bot():
    return BOTS[MAIN_ID].bot


def bot_of_user(uid):
    r = q("SELECT bot_id FROM users WHERE user_id=?", (uid,), one=True)
    app = BOTS.get(r[0]) if r else None
    return (app or BOTS[MAIN_ID]).bot


def delivery_username():
    return FILE_BOT_USER or BOTS[MAIN_ID].bot.username


def app_url(vid=0):
    if not WEBAPP_URL:
        return ""
    return f"{WEBAPP_URL}/?v={vid}" if vid else WEBAPP_URL + "/"


def open_link(username, vid):
    if MINIAPP_SHORT:
        return f"https://t.me/{username}/{MINIAPP_SHORT}?startapp=v{vid}"
    return f"https://t.me/{username}?start=v_{vid}"


def mins_text(m, lang="bn"):
    if lang == "en":
        return f"{m // 60} hour(s)" if m % 60 == 0 and m >= 60 else f"{m} minute(s)"
    return f"{m // 60} ঘণ্টা" if m % 60 == 0 and m >= 60 else f"{m} মিনিট"


def load_caps():
    by_cat, glob = {}, []
    for cid, text in q("SELECT category_id, text FROM captions WHERE owner_bot=? ORDER BY id", (SCOPE.get(),)):
        (by_cat.setdefault(cid, []) if cid else glob).append(text)
    return by_cat, glob


def caption_for(vid, cat_id, own, caps):
    """own caption > category caption (one per category) > global pool (rotating by video id)"""
    if own:
        return own
    by_cat, glob = caps
    if cat_id and by_cat.get(cat_id):
        return by_cat[cat_id][0]
    if glob:
        return glob[vid % len(glob)]
    return ""


def video_caption(vid):
    r = q("SELECT category_id, caption FROM videos WHERE id=?", (vid,), one=True)
    return caption_for(vid, r[0], r[1], load_caps()) if r else ""


# ---------------------------------------------------------------- ads parsing
def classify_ad(p, filename=""):
    p = p.strip()
    m = re.search(r'data-zone=["\']?(\d+)', p)
    if m:
        src = re.search(r'src=["\']([^"\']+)', p)
        sdk = re.search(r'data-sdk=["\']([^"\']+)', p)
        return "monetag", json.dumps({"zone": m.group(1), "src": src.group(1) if src else "//libtl.com/sdk.js",
                                      "sdk": sdk.group(1) if sdk else f"show_{m.group(1)}"})
    if re.fullmatch(r"\d{5,9}", p):
        return "monetag", json.dumps({"zone": p, "src": "//libtl.com/sdk.js", "sdk": f"show_{p}"})
    if re.fullmatch(r"https?://\S+", p):
        return "link", p
    if "<" in p and ">" in p:
        return "html", p
    if filename.lower().endswith(".js") and len(p) > 10:
        return "html", f"<script>{p}</script>"
    return None


def parse_ads(text, filename=""):
    text = text.strip()
    if not text:
        return []
    parts = [p.strip() for p in re.split(r"(?m)^\s*-{3,}\s*$", text) if p.strip()]
    if len(parts) == 1 and "<" not in text:
        parts = [l.strip() for l in text.splitlines() if l.strip()]
    return [a for a in (classify_ad(p, filename) for p in parts) if a]


def save_ads(ads):
    for kind, value in ads:
        ex("INSERT INTO ads(kind,value) VALUES(?,?)", (kind, value))
    return len(ads)


# ---------------------------------------------------------------- force join helpers
def find_channel(chat):
    for ch in q("SELECT id, chat_id, link, title FROM channels WHERE owner_bot=?", (SCOPE.get(),)):
        cid = (ch[1] or "").strip()
        if not cid:
            continue
        if cid == str(chat.id) or (chat.username and cid.lower() == "@" + chat.username.lower()):
            return ch
    return None


async def is_member(ch, uid):
    if not ch[1]:
        return True
    try:
        m = await scope_bot().get_chat_member(ch[1], uid)
        if m.status in ("member", "administrator", "creator"):
            return True
        if m.status == "restricted" and getattr(m, "is_member", False):
            return True
    except Exception as e:
        log.warning("get_chat_member failed for %s: %s (bot channel-e admin to?)", ch[1], e)
    return q("SELECT 1 FROM join_requests WHERE user_id=? AND chat_id=?", (uid, ch[1]), one=True) is not None


async def missing_channels(uid):
    return [ch for ch in q("SELECT id, chat_id, link, title FROM channels WHERE owner_bot=?", (SCOPE.get(),)) if not await is_member(ch, uid)]


def join_kb(channels):
    rows, row = [], []
    for ch in channels:
        row.append(B(f"📢 Join {ch[3]}", url=ch[2]))
        if len(row) == 2:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    rows.append([B("✅ Verify", callback_data="verify")])
    return M(rows)


async def make_link(bot, chat):
    if chat.username:
        return f"https://t.me/{chat.username}"
    try:
        return (await bot.create_chat_invite_link(chat.id)).invite_link
    except Exception:
        try:
            return await bot.export_chat_invite_link(chat.id)
        except Exception:
            return ""


# ---------------------------------------------------------------- user-facing texts (bn / en, never mixed)
BIO_EN = ("🔥 Join the groups/channels below to watch Bangladeshi viral videos, TikTok viral and Instagram viral clips.\n\n"
          "✅ After joining, tap the Verify button.")

TX = {
    "bn": {
        "bio": BIO,
        "lang_saved": "✅ বাংলা ভাষা সিলেক্ট হয়েছে",
        "need_join": "❌ আপনি এখনো সব গ্রুপ/চ্যানেলে জয়েন করেননি!",
        "left_ch": "⚠️ আপনি <b>{ch}</b> থেকে বের হয়ে গেছেন, তাই অ্যাপ লক হয়ে গেছে।\n\n{bio}",
        "not_ready": "⚠️ সার্ভার এখনো প্রস্তুত না। একটু পরে /start দিন।",
        "welcome": "🎬 স্বাগতম! নিচের বাটনে চেপে ভিডিও দেখুন 👇\n\n🎁 বন্ধুকে রেফার করলে <b>{coin} কয়েন</b> — {cost} কয়েনে ১টি ভিডিও বিজ্ঞাপন ছাড়াই!",
        "b_watch": "🎬 ভিডিও দেখুন", "b_refer": "🎁 রেফার ও আয়", "b_coins": "🪙 আমার কয়েন", "b_more": "🎬 আরও ভিডিও",
        "b_open": "🎬 Mini App খুলুন", "b_menu": "অ্যাপ খুলুন",
        "ref_credit": "🎉 আপনার রেফারে একজন জয়েন করেছে! +{coin} 🪙 কয়েন পেয়েছেন।",
        "coins_alert": "🪙 কয়েন: {c}\n👥 রেফার: {r}",
        "ref_text": "🎁 <b>রেফার ও আয়</b>\n\nআপনার লিংকে কেউ জয়েন করে ভেরিফাই হলে পাবেন <b>{coin} 🪙</b>।\n{cost} কয়েনে ১টি ভিডিও বিজ্ঞাপন ছাড়াই দেখা যায়।\n\n🔗 <code>{link}</code>",
        "d_expired": "❌ লিংকটির মেয়াদ শেষ। Mini App থেকে আবার আনলক করুন।",
        "d_notyours": "❌ এই লিংকটি আপনার না।",
        "d_used": "⚠️ এই লিংকটি আগেই ব্যবহার হয়েছে। Mini App থেকে আবার আনলক করুন।",
        "d_used2": "⚠️ এই লিংকটি ইতিমধ্যে ব্যবহার হয়েছে।",
        "d_nf": "❌ ভিডিওটি পাওয়া যায়নি।",
        "d_nostorage": "⚠️ Admin এখনো Storage channel set করেননি।",
        "d_autodel": "⏳ এই ভিডিও {t} পর অটো ডিলিট হবে।",
        "d_sent": "✅ ভিডিও পাঠানো হয়েছে! আরও ভিডিওর জন্য Mini App এ ফিরে যান 👇",
        "d_failed": "❌ ভিডিও পাঠানো যায়নি, একটু পরে আবার চেষ্টা করুন।",
        "fb_info": "📥 এটা ভিডিও ডাউনলোড বট। ভিডিও পেতে Mini App থেকে ভিডিও আনলক করুন।",
    },
    "en": {
        "bio": BIO_EN,
        "lang_saved": "✅ English selected",
        "need_join": "❌ You haven't joined all the groups/channels yet!",
        "left_ch": "⚠️ You left <b>{ch}</b>, so the app has been locked.\n\n{bio}",
        "not_ready": "⚠️ The server isn't ready yet. Please send /start again in a moment.",
        "welcome": "🎬 Welcome! Tap the button below to watch videos 👇\n\n🎁 Refer a friend and earn <b>{coin} coin(s)</b> — unlock 1 video ad-free for {cost} coin(s)!",
        "b_watch": "🎬 Watch Videos", "b_refer": "🎁 Refer & Earn", "b_coins": "🪙 My Coins", "b_more": "🎬 More videos",
        "b_open": "🎬 Open Mini App", "b_menu": "Open App",
        "ref_credit": "🎉 Someone joined with your referral! You earned +{coin} 🪙 coin(s).",
        "coins_alert": "🪙 Coins: {c}\n👥 Referrals: {r}",
        "ref_text": "🎁 <b>Refer & Earn</b>\n\nWhen someone joins through your link and verifies, you get <b>{coin} 🪙</b>.\nWatch 1 video ad-free for {cost} coin(s).\n\n🔗 <code>{link}</code>",
        "d_expired": "❌ This link has expired. Please unlock the video again from the Mini App.",
        "d_notyours": "❌ This link is not yours.",
        "d_used": "⚠️ This link was already used. Please unlock the video again from the Mini App.",
        "d_used2": "⚠️ This link has already been used.",
        "d_nf": "❌ Video not found.",
        "d_nostorage": "⚠️ The admin hasn't set a Storage channel yet.",
        "d_autodel": "⏳ This video will be auto-deleted after {t}.",
        "d_sent": "✅ Video sent! Go back to the Mini App for more 👇",
        "d_failed": "❌ Couldn't send the video. Please try again in a moment.",
        "fb_info": "📥 This is the video download bot. Unlock a video from the Mini App to receive it here.",
    },
}

LANG_PROMPT = "🌐 ভাষা বাছাই করুন\n🌐 Choose your language"


def get_lang(uid):
    r = q("SELECT lang FROM user_languages WHERE user_id=?", (uid,), one=True)
    return r[0] if r and r[0] in ("bn", "en") else "bn"


def has_lang(uid):
    return q("SELECT 1 FROM user_languages WHERE user_id=?", (uid,), one=True) is not None


def T(uid, key, **kw):
    d = TX[get_lang(uid)]
    text = d.get(key) or TX["bn"][key]
    kw.setdefault("bio", d["bio"])
    try:
        return text.format(**kw)
    except (KeyError, IndexError):
        return text


def lang_kb(vid=0):
    return M([[B("🇧🇩 বাংলা", callback_data=f"lang:bn:{vid}"), B("🇬🇧 English", callback_data=f"lang:en:{vid}")]])


# ---------------------------------------------------------------- user flow
def new_captcha(uid):
    a, b = random.randint(2, 9), random.randint(2, 9)
    ans = a + b
    opts = {ans}
    while len(opts) < 4:
        x = ans + random.choice([-4, -3, -2, -1, 1, 2, 3, 4])
        if x > 0:
            opts.add(x)
    opts = list(opts)
    random.shuffle(opts)
    ex("INSERT INTO captcha(user_id, answer) VALUES(?,?) ON CONFLICT(user_id) DO UPDATE SET answer=excluded.answer",
       (uid, ans))
    kb = M([[B(str(o), callback_data=f"cap:{o}") for o in opts]])
    # language is not chosen yet at this point, so the captcha shows both languages
    return (f"🤖 আপনি রোবট নন প্রমাণ করুন\n🤖 Prove you're not a robot\n\n❓ <b>{a} + {b} = ?</b>\n\n"
            f"সঠিক উত্তরে চাপ দিন / Tap the correct answer 👇"), kb


async def send_menu(bot, chat_id, vid=0):
    url = app_url(vid)
    if not url:
        await bot.send_message(chat_id, T(chat_id, "not_ready"))
        for a in ADMINS:
            try:
                await bot.send_message(a, "⚠️ WEBAPP_URL set kora nei! Env e WEBAPP_URL (https) boshan.")
            except Exception:
                pass
        return
    try:   # the button left of the message box: "Open App"
        await bot.set_chat_menu_button(chat_id=chat_id, menu_button=MenuButtonWebApp(
            text=T(chat_id, "b_menu"), web_app=WebAppInfo(url=app_url())))
    except Exception as e:
        log.info("menu button failed: %s", e)
    coin = Si("coin_per_ref")
    kb = M([
        [B(T(chat_id, "b_watch"), web_app=WebAppInfo(url=url))],
        [B(T(chat_id, "b_refer"), callback_data="me:ref"), B(T(chat_id, "b_coins"), callback_data="me:coins")],
    ])
    await bot.send_message(chat_id, T(chat_id, "welcome", coin=coin, cost=Si("coin_cost")),
                           reply_markup=kb, parse_mode="HTML")


async def credit_ref(uid):
    r = q("SELECT ref_by FROM users WHERE user_id=?", (uid,), one=True)
    if not r or not r[0] or q("SELECT 1 FROM refs WHERE referred=?", (uid,), one=True):
        return
    ref = r[0]
    if not q("SELECT 1 FROM users WHERE user_id=?", (ref,), one=True):
        return
    coin = Si("coin_per_ref")
    ex("INSERT OR IGNORE INTO refs(referred, referrer, ts) VALUES(?,?,?)", (uid, ref, now()))
    ex("UPDATE users SET coins=coins+? WHERE user_id=?", (coin, ref))
    try:
        await bot_of_user(ref).send_message(ref, T(ref, "ref_credit", coin=coin))
    except Exception:
        pass


async def next_step(ctx, uid, chat_id, vid=0):
    bot = ctx.bot
    # 1) captcha (only if ON)
    if S("captcha") == "1" and not q("SELECT captcha_ok FROM users WHERE user_id=?", (uid,), one=True)[0]:
        text, kb = new_captcha(uid)
        await bot.send_message(chat_id, text, reply_markup=kb, parse_mode="HTML")
        return
    # 2) language: Bangla / English (asked once; the whole bot + Mini App then use only this language)
    if not has_lang(uid):
        await bot.send_message(chat_id, LANG_PROMPT, reply_markup=lang_kb(vid))
        return
    # 3) force-join
    miss = await missing_channels(uid)
    if miss:
        ex("UPDATE users SET verified=0 WHERE user_id=?", (uid,))
        await bot.send_message(chat_id, T(uid, "bio"), reply_markup=join_kb(q("SELECT id, chat_id, link, title FROM channels WHERE owner_bot=?", (SCOPE.get(),))))
        return
    ex("UPDATE users SET verified=1 WHERE user_id=?", (uid,))
    await credit_ref(uid)
    await send_menu(bot, chat_id, vid)


async def start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    u = update.effective_user
    if update.effective_chat.type != "private":
        return
    payload = ctx.args[0] if ctx.args else ""
    row = q("SELECT banned FROM users WHERE user_id=?", (u.id,), one=True)
    if row is None:
        ref = None
        m = re.fullmatch(r"ref_(\d+)", payload)
        if m and int(m.group(1)) != u.id:
            ref = int(m.group(1))
        ex("INSERT INTO users(user_id,name,username,first_date,ref_by,bot_id) VALUES(?,?,?,?,?,?)",
           (u.id, u.full_name, u.username, today(), ref, ctx.bot.id))
    elif row[0]:
        return
    if payload.startswith("g_"):
        await deliver(update, ctx, payload[2:])
        return
    vid = 0
    m = re.fullmatch(r"v_(\d+)", payload)
    if m:
        vid = int(m.group(1))
    await next_step(ctx, u.id, update.effective_chat.id, vid)


async def captcha_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    qr = update.callback_query
    uid = qr.from_user.id
    r = q("SELECT answer FROM captcha WHERE user_id=?", (uid,), one=True)
    if not r:
        await qr.answer("⏳ /start দিন / Send /start", show_alert=True)
        return
    if qr.data.split(":")[1] != str(r[0]):
        await qr.answer("❌ ভুল উত্তর! নতুন প্রশ্ন দেওয়া হলো।\n❌ Wrong answer! Here is a new question.", show_alert=True)
        text, kb = new_captcha(uid)
        try:
            await qr.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
        except Exception:
            pass
        return
    ex("UPDATE users SET captcha_ok=1 WHERE user_id=?", (uid,))
    ex("DELETE FROM captcha WHERE user_id=?", (uid,))
    await qr.answer("✅ সঠিক! / Correct!")
    try:
        await qr.message.delete()
    except Exception:
        pass
    await next_step(ctx, uid, qr.message.chat_id)


async def lang_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    qr = update.callback_query
    uid = qr.from_user.id
    parts = qr.data.split(":")
    lang = parts[1] if len(parts) > 1 and parts[1] in ("bn", "en") else "bn"
    vid = int(parts[2]) if len(parts) > 2 and parts[2].isdigit() else 0
    if not q("SELECT 1 FROM users WHERE user_id=?", (uid,), one=True):
        await qr.answer()
        return
    ex("INSERT INTO user_languages(user_id,lang) VALUES(?,?) ON CONFLICT(user_id) DO UPDATE SET lang=excluded.lang", (uid, lang))
    await qr.answer(T(uid, "lang_saved"))
    try:
        await qr.message.delete()
    except Exception:
        pass
    await next_step(ctx, uid, qr.message.chat_id, vid)


async def verify_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    qr = update.callback_query
    uid = qr.from_user.id
    miss = await missing_channels(uid)
    if miss:
        await qr.answer(T(uid, "need_join"), show_alert=True)
        return
    await qr.answer("✅ Verified!")
    try:
        await qr.message.delete()
    except Exception:
        pass
    await next_step(ctx, uid, qr.message.chat_id)


async def me_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    qr = update.callback_query
    uid = qr.from_user.id
    act = qr.data.split(":")[1]
    r = q("SELECT coins FROM users WHERE user_id=?", (uid,), one=True)
    if not r:
        await qr.answer()
        return
    if act == "coins":
        refs = q("SELECT COUNT(*) FROM refs WHERE referrer=?", (uid,), one=True)[0]
        await qr.answer(T(uid, "coins_alert", c=r[0], r=refs), show_alert=True)
    else:
        await qr.answer()
        link = f"https://t.me/{ctx.bot.username}?start=ref_{uid}"
        await qr.message.reply_text(T(uid, "ref_text", coin=Si("coin_per_ref"), cost=Si("coin_cost"), link=link),
                                    parse_mode="HTML")


# ---------------------------------------------------------------- delivery (file-share bot / fallback)
def track(chat_id, message_id, bot_id, minutes):
    ex("INSERT INTO sent VALUES(?,?,?,?)", (chat_id, message_id, now() + minutes * 60, bot_id))


async def deliver(update: Update, ctx: ContextTypes.DEFAULT_TYPE, token):
    uid, chat_id = update.effective_user.id, update.effective_chat.id
    msg = update.effective_message
    g = q("SELECT user_id, video_id, used, ts FROM grants WHERE token=?", (token,), one=True)
    if not g or g[3] < now() - 1800:
        await msg.reply_text(T(uid, "d_expired"))
        return
    if g[0] != uid:
        await msg.reply_text(T(uid, "d_notyours"))
        return
    if g[2]:
        await msg.reply_text(T(uid, "d_used"))
        return
    v = q("SELECT file_id, kind, storage_msg_id FROM videos WHERE id=?", (g[1],), one=True)
    if not v:
        await msg.reply_text(T(uid, "d_nf"))
        return
    st = S("storage_chat")
    if ctx.bot.id == FILE_BOT_ID and not (st and v[2]):
        await msg.reply_text(T(uid, "d_nostorage"))
        return
    claimed = ex("UPDATE grants SET used=1 WHERE token=? AND used=0", (token,))
    if claimed.rowcount != 1:
        await msg.reply_text(T(uid, "d_used2"))
        return
    mins = Si("delete_after")
    cap = (video_caption(g[1]) + "\n\n" if video_caption(g[1]) else "") + \
        T(uid, "d_autodel", t=mins_text(mins, get_lang(uid)))
    try:
        if ctx.bot.id == FILE_BOT_ID:
            r = await ctx.bot.copy_message(chat_id, st, v[2], caption=cap, protect_content=PROTECT)
            mid = r.message_id
        elif ctx.bot.id == MAIN_ID:
            send = {"video": ctx.bot.send_video, "animation": ctx.bot.send_animation}.get(v[1], ctx.bot.send_document)
            r = await send(chat_id, v[0], caption=cap, protect_content=PROTECT)
            mid = r.message_id
        else:
            mid = await send_via_clone(ctx.bot, chat_id, v, cap)
        track(chat_id, mid, ctx.bot.id, mins)
        await msg.reply_text(T(uid, "d_sent"),
                             reply_markup=M([[B(T(uid, "b_more"), url=f"https://t.me/{ctx.bot.username}")]]))
    except Exception as e:
        log.warning("deliver failed: %s", e)
        ex("UPDATE grants SET used=0 WHERE token=?", (token,))
        await msg.reply_text(T(uid, "d_failed"))


async def send_via_clone(cbot, chat_id, v, cap):
    """Send a stored video through a CLONE bot (file_ids are bot-specific, so the main bot's id can't be reused)."""
    file_id, kind, smid = v
    st = S("storage_chat")
    if st and smid:                      # fastest: copy from the storage channel (clone bot must be a member/admin there)
        try:
            r = await cbot.copy_message(chat_id, st, smid, caption=cap, protect_content=PROTECT)
            return r.message_id
        except Exception as e:
            log.info("clone copy_message failed, falling back to re-upload: %s", e)
    f = await main_bot().get_file(file_id)           # fallback: download via main bot, upload via clone (Bot API limit 20MB)
    data = bytes(await f.download_as_bytearray())
    send = {"video": cbot.send_video, "animation": cbot.send_animation}.get(kind, cbot.send_document)
    r = await send(chat_id, data, caption=cap, protect_content=PROTECT)
    return r.message_id


async def rehome_to_main(cbot, src, kind):
    """A video uploaded through a clone has a clone-bot file_id. Re-upload it once via the main bot so the
    Mini App (/media, /thumb) and every other bot can use it. Returns the main-bot file_id."""
    f = await cbot.get_file(src.file_id)             # raises if > 20MB (Bot API limit)
    data = bytes(await f.download_as_bytearray())
    admin = next(iter(ADMINS))
    send = {"video": main_bot().send_video, "animation": main_bot().send_animation}.get(kind, main_bot().send_document)
    sm = await send(admin, data, disable_notification=True)
    media = sm.video or sm.animation or sm.document
    new_id = media.file_id
    try:
        await main_bot().delete_message(admin, sm.message_id)
    except Exception:
        pass
    return new_id


async def save_clone_thumb(cbot, file_id, vid):
    try:
        f = await cbot.get_file(file_id)
        p = BASE / "thumbs" / f"{vid}.jpg"
        p.parent.mkdir(exist_ok=True)
        await f.download_to_drive(p)
    except Exception as e:
        log.warning("clone thumb failed: %s", e)


async def file_start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if update.effective_chat.type != "private":
        return
    payload = ctx.args[0] if ctx.args else ""
    if payload.startswith("g_"):
        await deliver(update, ctx, payload[2:])
    else:
        await update.message.reply_text(
            T(update.effective_user.id, "fb_info"),
            reply_markup=M([[B(T(update.effective_user.id, "b_open"), url=f"https://t.me/{BOTS[MAIN_ID].bot.username}")]]))


# ---------------------------------------------------------------- membership tracking
async def chat_member_update(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    cm = update.chat_member
    if not cm:
        return
    ch = find_channel(cm.chat)
    if not ch:
        return
    uid = cm.new_chat_member.user.id
    if cm.new_chat_member.status in ("left", "kicked"):
        ex("DELETE FROM join_requests WHERE user_id=? AND chat_id=?", (uid, ch[1]))
        row = q("SELECT verified FROM users WHERE user_id=?", (uid,), one=True)
        if row and row[0] == 1:
            ex("UPDATE users SET verified=0 WHERE user_id=?", (uid,))
            kb = M([[B(f"📢 Join {ch[3]}", url=ch[2])], [B("✅ Verify", callback_data="verify")]])
            try:
                await bot_of_user(uid).send_message(
                    uid, T(uid, "left_ch", ch=h(ch[3])),
                    reply_markup=kb, parse_mode="HTML")
            except Exception as e:
                log.warning("leave notice failed: %s", e)


async def join_request_update(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    r = update.chat_join_request
    ch = find_channel(r.chat)
    if not ch:
        return
    ex("INSERT OR IGNORE INTO join_requests VALUES(?,?)", (r.from_user.id, ch[1]))
    if S("auto_approve") == "1":
        try:
            await r.approve()
        except Exception as e:
            log.warning("approve failed: %s", e)


async def my_chat_member_update(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    m = update.my_chat_member
    if m.chat.type == "private" or m.new_chat_member.status not in ("administrator", "member"):
        return
    cid = m.chat.id
    rows = [[B("🤖 Auto Post e add", callback_data=f"a:addtg:{cid}")]]
    if ctx.bot.id == MAIN_ID:
        rows.insert(0, [B("📢 Force Join e add", callback_data=f"a:addfj:{cid}")])
        rows.append([B("🗄 Storage channel banao", callback_data=f"a:addst:{cid}")])
    text = (f"✅ Bot add hoyeche: <b>{h(m.chat.title or str(cid))}</b>\nChat ID: <code>{cid}</code>\n"
            f"Bot: @{ctx.bot.username}\n\nEi chat ta diye ki korben? 👇\n"
            "• Force Join = user ke age ei chat e join korte hobe\n"
            "• Auto Post = video post auto ei chat e jabe\n"
            "• Storage = private channel jekhane video copy thake (file bot er jonno)")
    for a in ADMINS:
        try:
            await ctx.bot.send_message(a, text, reply_markup=M(rows), parse_mode="HTML")
        except Exception:
            pass


# ---------------------------------------------------------------- admin: helpers
def unlocked(uid):
    return UNLOCK.get((SCOPE.get(), uid), 0) > time.time()


async def show(update, text, kb=None):
    qr = update.callback_query
    if qr and qr.message:
        try:
            await qr.message.edit_text(text, reply_markup=kb, parse_mode="HTML", disable_web_page_preview=True)
            return
        except BadRequest as e:
            if "not modified" in str(e).lower():
                return
        except Exception:
            pass
        await qr.message.reply_text(text, reply_markup=kb, parse_mode="HTML", disable_web_page_preview=True)
    else:
        await update.effective_message.reply_text(text, reply_markup=kb, parse_mode="HTML",
                                                  disable_web_page_preview=True)


BACK = [B("⬅️ Admin Home", callback_data="a:home")]
ADJ = {
    "ads_needed": ("🎞 Unlock e ad", 1, 10, 1), "ad_seconds": ("⏱ Prottek ad second", 3, 30, 1),
    "post_interval": ("🤖 Auto post gap (min)", 1, 180, 1), "delete_after": ("🗑 Video auto delete (min)", 5, 1440, 5),
    "feed_ad_every": ("📰 Feed e ad (prottek N)", 0, 20, 1), "coin_per_ref": ("🎁 Refer e coin", 1, 50, 1),
    "coin_cost": ("🪙 Video cost (coin)", 1, 20, 1), "reel_ad_minutes": ("📺 Reels e ad (prottek N min)", 1, 30, 1),
}
TOG = {"interstitial": "Popup ad (app open)", "banner": "Bottom banner ad", "captcha": "Captcha on /start",
       "show_chips": "Category chips (app)", "auto_approve": "Join request auto approve", "post_enabled": "Auto post ON",
       "force_join_enabled": "Force Join master ON", "auto_captcha_report": "Report auto-captcha ON",
       "direct_video_send": "Direct video to groups ON", "image_link_send": "Image + link post ON",
       "shorts_enabled": "Shorts/Reels ON"}



def apply_report_captcha():
    if S("auto_captcha_report") != "1":
        return
    threshold = max(1, min(20, Si("report_threshold") or 3))
    count = (n1("SELECT COUNT(*) FROM user_reports WHERE status='open'") +
             n1("SELECT COUNT(*) FROM video_reports WHERE status='open'"))
    if count >= threshold:
        setS("captcha", "1")

def n1(sql, a=()):
    return q(sql, a, one=True)[0]


def S_home():
    text = (
        "🛠 <b>Admin Panel</b>\n\n"
        f"👥 Users: <b>{n1('SELECT COUNT(*) FROM users WHERE 1=1' + uw())}</b>  •  🎬 Videos: <b>{n1('SELECT COUNT(*) FROM videos')}</b>\n"
        f"🤖 Bot cholche: <b>{len(BOTS)}</b>  •  🎨 Theme: <b>{h(S('theme'))}</b>\n\n"
        "Niche prottek button e chap dile oi ongsho ki kaj kore ar kivabe korte hobe likha ashbe.")
    kb = M([
        [B("🎬 Upload Video", callback_data="a:up"), B("📺 Videos", callback_data="a:vids:0")],
        [B("🗂 Categories", callback_data="a:cats"), B("💬 Captions", callback_data="a:caps")],
        [B("🎨 Mini App Theme", callback_data="a:theme"), B("⚙️ Settings", callback_data="a:set")],
        [B("💰 Ads", callback_data="a:ads"), B("📢 Force Join", callback_data="a:fj")],
        [B("🤖 Auto Post", callback_data="a:ap"), B("🧬 Clone Bots", callback_data="a:cl")],
        [B("👤 User Tools", callback_data="a:usr"), B("📣 Broadcast", callback_data="a:bc")],
        [B("📊 Stats", callback_data="a:stats"), B("🚀 Mega Controls", callback_data="a:mega")],
        [B("❓ Help", callback_data="a:help")],
        [B("🔒 Lock Panel", callback_data="a:lock")],
    ])
    return text, kb


def S_help():
    return ("❓ <b>Help — kon button ki kore</b>\n\n"
            "🎬 <b>Upload Video</b> — category select kore video forward/upload korun. Video Mini App e boro card hoye dekhabe, "
            "ar auto-post queue te dhukbe.\n"
            "📺 <b>Videos</b> — video list: caption change, hide/show, delete.\n"
            "🗂 <b>Categories</b> — category banan. Category ekhon user ke dekhano hoy na, shudhu caption ar organize er jonno.\n"
            "💬 <b>Captions</b> — Global caption pool (10 ta moto, video id onujayi ghure) ar prottek category te "
            "<b>ekta</b> fixed caption. Priority: video er nijer caption → category caption → global pool.\n"
            "🎨 <b>Theme</b> — Mini App er 20 ta color/layout theme. Select korlei app e change hoye jay.\n"
            "⚙️ <b>Settings</b> — koyta ad dekhate hobe, ad second, auto post gap, auto delete time, coin rate, captcha, banner ad etc.\n"
            "💰 <b>Ads</b> — ad add: Monetag zone/snippet, direct link, ba HTML. txt/html/js file dilei bot nijei ad bujhe add kore.\n"
            "📢 <b>Force Join</b> — user ke je channel/group join korte hobe. Bot ke chat e add korle button ashbe.\n"
            "🤖 <b>Auto Post</b> — je channel/group e prottek N minute por ekta kore video post hobe.\n"
            "🧬 <b>Clone Bots</b> — onno bot token dile oi bot ও same Mini App + same video niye cholbe.\n"
            "👤 <b>User Tools</b> — user id diye coin add/remove, ban/unban.\n"
            "📣 <b>Broadcast</b> — shob user ke message pathan.\n\n"
            "📌 Clone bot theke-o video upload + admin control kora jay. Clone bot e user video dekhle video clone bot e-i jabe.\n"
            "💡 Clone bot ke Storage channel e admin korle video pathano ar o druto hoy.")


def S_cats():
    rows = q("SELECT c.id, c.name, (SELECT COUNT(*) FROM videos WHERE category_id=c.id), c.active, c.sort_order FROM categories c WHERE c.owner_bot=? ORDER BY c.sort_order, c.id", (SCOPE.get(),))
    lines = []
    kb = []
    for pos, (cid, name, count, active, order) in enumerate(rows):
        lines.append(f"{'🟢' if active else '⚪'} <b>#{cid} {h(name)}</b> — {count} video — {'ON' if active else 'OFF'}")
        controls = [
            B("✏️ নাম", callback_data=f"a:catname:{cid}"),
            B("⏸ OFF" if active else "▶️ ON", callback_data=f"a:catstate:{cid}"),
            B("🗑 Delete", callback_data=f"a:catdel:{cid}"),
        ]
        if pos > 0:
            controls.append(B("⬆️", callback_data=f"a:catmove:{cid}:up"))
        if pos < len(rows)-1:
            controls.append(B("⬇️", callback_data=f"a:catmove:{cid}:down"))
        kb.append(controls)
    text = ("🗂 <b>Category Manager</b>\n\n"
            "Category গুলো Mini App-এ এক লাইনে পাশাপাশি থাকবে; আঙুল দিয়ে ডানে-বামে scroll করা যাবে, দ্বিতীয় লাইনে যাবে না।\n"
            "প্রতিটি Category-এর নাম বদল, ON/OFF, সাজানো এবং Delete করা যাবে। OFF করলে Mini App থেকে লুকানো থাকবে; ভিডিও ডিলিট হবে না।\n\n" +
            ("\n".join(lines) if lines else "এখনো কোনো Category নেই।"))
    kb.append([B("➕ Category Add", callback_data="a:catadd")])
    kb.append(BACK)
    return text, M(kb)


def S_caps():
    cats = {i: n for i, n in q("SELECT id, name FROM categories WHERE owner_bot=?", (SCOPE.get(),))}
    rows = q("SELECT id, category_id, text FROM captions WHERE owner_bot=? ORDER BY category_id, id", (SCOPE.get(),))
    lines = []
    for i, c, t in rows:
        lines.append(f"<b>#{i}</b> [{h(cats.get(c, 'Global') if c else 'Global')}] {h(t[:60])}")
    text = ("💬 <b>Captions</b>\n\n"
            "• <b>Global</b> caption (10 ta moto add korun) — jei video r category caption nei, tara video id onujayi ghurey ghurey pabe.\n"
            "• <b>Category caption</b> — ekta category r shob video te <b>ekta-i</b> caption thakbe.\n"
            "• Add korar somoy ek message e onek line dile prottek line alada caption hobe.\n\n" +
            ("\n".join(lines[:40]) if lines else "Kono caption nei."))
    kb = [[B("➕ Global Caption", callback_data="a:capadd:0")]]
    for i, n in cats.items():
        kb.append([B(f"➕ {n} er caption", callback_data=f"a:capadd:{i}")])
    dels = [B(f"🗑 #{i}", callback_data=f"a:capdel:{i}") for i, _, _ in rows[:24]]
    kb += [dels[i:i + 4] for i in range(0, len(dels), 4)]
    kb.append(BACK)
    return text, M(kb)


def S_theme():
    cur = S("theme")
    btns = [B(("✅ " if k == cur else "") + n, callback_data=f"a:th:{k}") for k, n in THEMES]
    kb = [btns[i:i + 2] for i in range(0, len(btns), 2)] + [BACK]
    return ("🎨 <b>Mini App Theme</b>\n\nEkta select korun — user der app e sathe sathe oi design/layout dekhabe. "
            "২০টি আলাদা color palette ও feed/grid/list/magazine layout option আছে। Select করলে theme live apply হয়।"), M(kb)


def S_set():
    rows = []
    for k, (label, lo, hi, step) in ADJ.items():
        rows.append([B("➖", callback_data=f"a:sadj:{k}:-1"), B(f"{label}: {S(k)}", callback_data="a:noop"),
                     B("➕", callback_data=f"a:sadj:{k}:1")])
    for k, label in TOG.items():
        rows.append([B(("✅ " if S(k) == "1" else "❌ ") + label, callback_data=f"a:stog:{k}")])
    rows.append([B(f"✏️ App Title: {S('title')[:20]}", callback_data="a:sset:title")])
    rows.append(BACK)
    return ("⚙️ <b>Settings</b>\n\n➖/➕ diye number change. ✅/❌ chap dile on/off.\n"
            "• Unlock e ad = koyta ad dekhle download asbe\n• Feed e ad = prottek N ta video por ekta ad card\n"
            "• Video cost = koyta coin e ekta video ad charai"), M(rows)


def S_ads():
    rows = q("SELECT id, kind, value, active FROM ads")
    lines = []
    for i, k, v, a in rows:
        if k == "monetag":
            try:
                v = "zone " + json.loads(v)["zone"]
            except Exception:
                pass
        lines.append(f"{'🟢' if a else '⚪️'} <b>#{i}</b> {k} — {h(v[:45])}")
    text = ("💰 <b>Ads</b>\n\nAd dile unlock er somoy user ke dekhano hoy, sathe popup ar banner o.\n"
            "Support:\n• Monetag zone number ba pura snippet\n• Direct/smart link (https://...)\n• HTML/JS banner code\n"
            "<b>Add korar niyom:</b> ➕ chap din, tarpor text ba <b>.txt/.html/.js file</b> pathan. "
            "Ekadhik ad alada line e, ba HTML hole <code>---</code> line diye alada korun.\n\n" +
            ("\n".join(lines) if lines else "Kono ad nei."))
    kb = [[B("➕ Ad Add", callback_data="a:adadd")]]
    for i, _, _, a in rows[:20]:
        kb.append([B(f"{'⏸' if a else '▶️'} #{i}", callback_data=f"a:adtog:{i}"), B(f"🗑 #{i}", callback_data=f"a:addel:{i}")])
    kb.append(BACK)
    return text, M(kb)


def S_fj():
    rows = q("SELECT id, chat_id, link, title FROM channels WHERE owner_bot=?", (SCOPE.get(),))
    lines = [f"{'✅' if r[1] else '⚠️ chat id nai'} <b>{h(r[3])}</b> — {h(r[2])}" for r in rows]
    text = ("📢 <b>Force Join</b>\n\nEi channel/group e join na korle user app khulte parbe na; "
            "chere dile abar lock hoye jabe.\n"
            "• Bot ke chat e <b>admin</b> banan — admin e button ashbe, ekta chap dilei add hoye jabe.\n"
            "• ⚠️ chat id nai mane bot oi chat e add hoyni.\n\n" + ("\n".join(lines) if lines else "Kono force-join nei."))
    kb = [[B(f"🗑 {r[3]}", callback_data=f"a:fjdel:{r[0]}")] for r in rows]
    kb.append([B("➕ Manual Add", callback_data="a:fjadd")])
    kb.append(BACK)
    return text, M(kb)


def S_ap():
    rows = q("SELECT id, title, chat_id, bot_id, active FROM targets WHERE 1=1" + uw())
    left = n1("SELECT COUNT(*) FROM videos WHERE posted=0 AND hidden=0")
    lines = [f"{'🟢' if a else '⚪️'} <b>{h(t or c)}</b> (bot {b})" for _, t, c, b, a in rows]
    text = (f"🤖 <b>Auto Post</b>\n\nBot channel/group e prottek <b>{S('post_interval')} min</b> por ekta kore video "
            "(thumbnail + caption + Mini App button) post kore. Upload dile video queue te dhuke.\n"
            "• Bot ke channel/group e admin banan → button ashbe → Auto Post e add chap din.\n"
            f"• Queue te baki: <b>{left}</b> ta\n\n" + ("\n".join(lines) if lines else "Kono target nei."))
    kb = [[B(("✅ " if S("post_enabled") == "1" else "❌ ") + "Auto Post ON/OFF", callback_data="a:stog:post_enabled")],
          [B("📤 Post Now", callback_data="a:apnow"), B("🔁 Queue Reset", callback_data="a:apre")]]
    for i, t, c, b, a in rows:
        kb.append([B(f"{'⏸' if a else '▶️'} {(t or c)[:18]}", callback_data=f"a:aptog:{i}"),
                   B("🗑", callback_data=f"a:apdel:{i}")])
    kb.append([B("➕ Manual Add", callback_data="a:apadd")])
    kb.append(BACK)
    return text, M(kb)


def S_cl():
    rows = q("SELECT id, username, share, title FROM clones")
    lines = [f"🤖 @{h(u or '?')} (#{i}) — {'✅ original video access' if sh else '🔒 nijer alada'}" + (f" — 📛 {h(t)}" if t else "")
             for i, u, sh, t in rows]
    text = ("🧬 <b>Clone Bots</b>\n\nBotFather theke notun bot token niye ekhane din.\n"
            "• Clone-er <b>nijer</b> category, force-join channel, group, member, caption, setting, admin password thake — "
            "original-er kichu clone panel e dekha jay na.\n"
            "• <b>Shudhu Ads</b> original theke ashe.\n"
            "• <b>Video access Yes</b> → original-er video clone-eo dekhabe. <b>No</b> → clone shudhu nijer video dekhabe.\n"
            "• Clone e video upload dile ekhane <b>Approve / Reject</b> message ashbe — Approve korle original-eo add hobe.\n"
            "• Clone theke dekha video clone-er personal chat-e jay, original e na.\n\n" +
            ("\n".join(lines) if rows else "Kono clone nei."))
    kb = [[B(f"⚙️ @{u}", callback_data=f"a:clm:{i}"), B("🗑", callback_data=f"a:cldel:{i}")] for i, u, sh, t in rows]
    kb.append([B("➕ Clone Add", callback_data="a:cladd")])
    kb.append(BACK)
    return text, M(kb)


def S_clm(cid):
    r = q("SELECT id, username, share, title, admin_pass FROM clones WHERE id=?", (cid,), one=True)
    if not r:
        return S_cl()
    _, u, sh, t, pw = r
    own = n1("SELECT COUNT(*) FROM videos WHERE owner_bot=?", (cid,))
    text = (f"⚙️ <b>@{h(u or '?')}</b> (#{cid})\n\n"
            f"🎬 Original video access: <b>{'✅ Yes — original-er video dekhabe' if sh else '🔒 No — shudhu nijer video'}</b>\n"
            f"📛 Mini App naam: <b>{h(t) if t else h(S('title')) + ' (default)'}</b>\n"
            f"🔑 Panel password: <b>{'alada set kora' if pw else 'original-er password'}</b>\n"
            f"📦 Clone-er nijer video: <b>{own}</b>")
    kb = [[B("✅ Video access: Yes" if not sh else "🔒 Video access: No", callback_data=f"a:clsh:{cid}:{0 if sh else 1}")],
          [B("📛 Mini App naam change", callback_data=f"a:cltitle:{cid}"), B("♻️ Default naam", callback_data=f"a:cltitle0:{cid}")],
          [B("🔑 Panel password change", callback_data=f"a:clpw:{cid}")],
          [B("⬅️ Clone list", callback_data="a:cl")]]
    return text, M(kb)


def S_stats():
    t = today()
    days = q("SELECT first_date, COUNT(*) FROM users WHERE 1=1" + uw() + " GROUP BY first_date ORDER BY first_date DESC LIMIT 7")
    text = (
        "📊 <b>Stats</b>\n"
        f"👥 Users: <b>{n1('SELECT COUNT(*) FROM users WHERE 1=1' + uw())}</b> (✅ {n1('SELECT COUNT(*) FROM users WHERE verified=1' + uw())})\n"
        f"🆕 Aj notun: <b>{n1('SELECT COUNT(*) FROM users WHERE first_date=?' + uw(), (t,))}</b>\n"
        f"🎬 Videos: <b>{n1('SELECT COUNT(*) FROM videos')}</b>  👁 Views: <b>{n1('SELECT COALESCE(SUM(views),0) FROM videos')}</b>  "
        f"❤️ Likes: <b>{n1('SELECT COALESCE(SUM(likes),0) FROM videos')}</b>\n"
        f"⬇️ Download: <b>{n1('SELECT COUNT(*) FROM grants WHERE used=1')}</b>  🎁 Refer: <b>{n1('SELECT COUNT(*) FROM refs')}</b>\n"
        f"🪙 Coin (shob user): <b>{n1('SELECT COALESCE(SUM(coins),0) FROM users WHERE 1=1' + uw())}</b>\n"
        f"💰 Active ad: <b>{n1('SELECT COUNT(*) FROM ads WHERE active=1')}</b>  📢 Force join: <b>{n1('SELECT COUNT(*) FROM channels WHERE owner_bot=?', (SCOPE.get(),))}</b>\n"
        f"🤖 Post target: <b>{n1('SELECT COUNT(*) FROM targets WHERE 1=1' + uw())}</b>  🧬 Clone: <b>{n1('SELECT COUNT(*) FROM clones')}</b>\n\n"
        "📅 <b>Protidin (7 din):</b>\n" + ("\n".join(f"<code>{d}</code> → {c}" for d, c in days) or "—"))
    return text, M([BACK])


def S_vids(page):
    per = 6
    caps = load_caps()
    rows = q("SELECT id, category_id, caption, views, likes, hidden FROM videos" + vw() + " ORDER BY id DESC LIMIT ? OFFSET ?",
             (per, page * per))
    total = n1("SELECT COUNT(*) FROM videos" + vw())
    lines, kb = [], []
    for i, c, cap, v, l, hid in rows:
        lines.append(f"{'🙈' if hid else '🎬'} <b>#{i}</b> 👁{v} ❤️{l} — {h(caption_for(i, c, cap, caps)[:40]) or '(caption nei)'}")
        kb.append([B(f"✏️ #{i}", callback_data=f"a:vcap:{i}"),
                   B(("👁 Show" if hid else "🙈 Hide") + f" #{i}", callback_data=f"a:vhide:{i}:{page}"),
                   B(f"🗑 #{i}", callback_data=f"a:vdel:{i}:{page}")])
    nav = []
    if page > 0:
        nav.append(B("⬅️ Prev", callback_data=f"a:vids:{page - 1}"))
    if (page + 1) * per < total:
        nav.append(B("➡️ Next", callback_data=f"a:vids:{page + 1}"))
    if nav:
        kb.append(nav)
    kb.append(BACK)
    return (f"📺 <b>Videos</b> ({total})\n✏️ = nijer caption set, 🙈 = hide, 🗑 = delete\n\n" +
            ("\n".join(lines) if lines else "Kono video nei.")), M(kb)


async def do_broadcast(from_chat, mid, admin_chat):
    ok = fail = 0
    for (uid,) in q("SELECT user_id FROM users WHERE banned=0" + uw()):
        try:
            await bot_of_user(uid).copy_message(uid, from_chat, mid)
            ok += 1
        except Exception:
            fail += 1
        await asyncio.sleep(0.05)
    await main_bot().send_message(admin_chat, f"📣 Broadcast sesh: ✅ {ok}  ❌ {fail}")


# ---------------------------------------------------------------- admin: commands / callbacks
async def admin_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    ctx.user_data.clear()
    if unlocked(uid):
        text, kb = S_home()
        await update.message.reply_text(text, reply_markup=kb, parse_mode="HTML")
        return
    lock = FAILS.get(uid, [0, 0])[1]
    if lock > time.time():
        await update.message.reply_text(f"⛔ Onek bar vul. {int(lock - time.time())} second por try korun.")
        return
    ctx.user_data["await"] = "pw"
    await update.message.reply_text("🔒 Admin Panel locked.\nPassword din:")


async def admin_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    qr = update.callback_query
    uid = qr.from_user.id
    if uid not in ADMINS:
        await qr.answer()
        return
    if not unlocked(uid):
        await qr.answer("🔒 Age /admin diye password din", show_alert=True)
        return
    parts = qr.data.split(":")
    act, a = parts[1], parts[2:]
    await qr.answer()
    ud = ctx.user_data
    if SCOPE.get() and act in CLONE_BLOCKED:
        await show(update, "🔒 Eta clone panel e nei.\n💰 Ads shudhu <b>original bot</b> theke manage hoy (clone-eo original-er ad cholbe). "
                           "Clone Bots menu-o shudhu original bot e.", M([BACK]))
        return

    async def ask(key, prompt):
        ud.clear()
        ud["await"] = key
        await qr.message.reply_text(prompt, parse_mode="HTML",
                                    reply_markup=M([[B("❌ Cancel", callback_data="a:home")]]))

    if act == "noop":
        return
    if act == "home":
        ud.clear()
        await show(update, *S_home())
    elif act == "help":
        await show(update, S_help(), M([BACK]))
    elif act == "lock":
        UNLOCK.pop((SCOPE.get(), uid), None)
        ud.clear()
        await show(update, "🔒 Panel lock hoyeche. Abar /admin diye password din.")
    elif act == "stats":
        await show(update, *S_stats())
    elif act == "mega":
        rows = [[B(("🟢 " if S(k)=="1" else "⚪ ")+label, callback_data="a:stog:"+k)] for k,label in TOG.items() if k in ("force_join_enabled","auto_captcha_report","direct_video_send","image_link_send","shorts_enabled")]
        rows += [[B("📊 Open Reports", callback_data="a:reports")], BACK]
        await show(update, "🚀 <b>Mega Project Controls</b>\n\nShorts, group delivery, Force Join ও report-triggered captcha নিয়ন্ত্রণ করুন।", M(rows))
    elif act == "reports":
        ur = q("SELECT id, reporter_id, target_id, reason FROM user_reports WHERE status='open' ORDER BY id DESC LIMIT 10")
        vr = q("SELECT id, reporter_id, video_id, reason FROM video_reports WHERE status='open' ORDER BY id DESC LIMIT 10")
        lines = [f"👤 User #{i} • {u} → {t}: {h(r or '')}" for i,u,t,r in ur]
        lines += [f"🎬 Video #{i} • User {u} → Video {v}: {h(r or '')}" for i,u,v,r in vr]
        buttons = [[B(f"✅ Close user report #{i}", callback_data=f"a:rclose:u:{i}")] for i, *_ in ur]
        buttons += [[B(f"✅ Close video report #{i}", callback_data=f"a:rclose:v:{i}")] for i, *_ in vr]
        buttons.append(BACK)
        await show(update, "🚩 <b>Open Reports</b>\n\n"+("\n".join(lines) if lines else "কোনো রিপোর্ট নেই।"), M(buttons))
    elif act == "rclose":
        typ, rid = a[0], int(a[1])
        if typ == "u": ex("UPDATE user_reports SET status='closed' WHERE id=?", (rid,))
        elif typ == "v": ex("UPDATE video_reports SET status='closed' WHERE id=?", (rid,))
        apply_report_captcha()
        ur = q("SELECT id, reporter_id, target_id, reason FROM user_reports WHERE status='open' ORDER BY id DESC LIMIT 10")
        vr = q("SELECT id, reporter_id, video_id, reason FROM video_reports WHERE status='open' ORDER BY id DESC LIMIT 10")
        lines = [f"👤 User #{i} • {u} → {t}: {h(r or '')}" for i,u,t,r in ur]
        lines += [f"🎬 Video #{i} • User {u} → Video {v}: {h(r or '')}" for i,u,v,r in vr]
        buttons = [[B(f"✅ Close user report #{i}", callback_data=f"a:rclose:u:{i}")] for i, *_ in ur]
        buttons += [[B(f"✅ Close video report #{i}", callback_data=f"a:rclose:v:{i}")] for i, *_ in vr]
        buttons.append(BACK)
        await show(update, "🚩 <b>Open Reports</b>\n\n"+("\n".join(lines) if lines else "কোনো রিপোর্ট নেই।"), M(buttons))
    # --- upload
    elif act == "up":
        kb = [[B(n, callback_data=f"a:upc:{i}")] for i, n in q("SELECT id, name FROM categories WHERE owner_bot=?", (SCOPE.get(),))]
        kb.append([B("📂 Category chhara", callback_data="a:upc:0")])
        kb.append([B("🎞 Upload as Shorts", callback_data="a:shortup")])
        kb.append(BACK)
        await show(update, "🎬 <b>Upload Video</b>\n\nKon category te upload korben? (caption category theke ashbe)", M(kb))
    elif act == "shortup":
        ud.clear(); ud["upcat"]=0; ud["is_short"]=1; ud["upn"]=0
        await show(update, "🎞 Shorts video forward/upload korun. Done চাপুন।", M([[B("✅ Done", callback_data="a:done")]]))
    elif act == "upc":
        ud.clear()
        ud["upcat"], ud["upn"] = int(a[0]), 0
        ud["is_short"] = 0
        await show(update, "📥 Ekhon video forward/upload korun (ek sathe onek dewa jay). "
                           "Video r caption likhle sheta oi video r nijer caption hobe.\nShesh hole Done chapun.",
                   M([[B("✅ Done", callback_data="a:done")]]))
    elif act == "done":
        n = ud.get("upn", 0)
        ud.clear()
        await show(update, f"✅ Upload shesh. Mot {n} ta video save hoyeche. Auto post queue te dhukeche.", M([BACK]))
    # --- videos
    elif act == "vids":
        await show(update, *S_vids(int(a[0])))
    elif act == "vhide":
        ex("UPDATE videos SET hidden=1-hidden WHERE id=?", (int(a[0]),))
        await show(update, *S_vids(int(a[1])))
    elif act == "vdel":
        vid = int(a[0])
        for t in ("videos", "likes", "favs", "viewlog", "watched"):
            ex(f"DELETE FROM {t} WHERE " + ("id" if t == "videos" else "video_id") + "=?", (vid,))
        try:
            (BASE / "thumbs" / f"{vid}.jpg").unlink()
        except Exception:
            pass
        await show(update, *S_vids(int(a[1])))
    elif act == "vcap":
        await ask(f"vcap:{a[0]}", f"✏️ Video <b>#{a[0]}</b> er notun caption pathan.\n<code>-</code> pathale nijer caption muche jabe "
                                  "(category/global caption use hobe).")
    # --- categories / captions
    elif act == "cats":
        await show(update, *S_cats())
    elif act == "catadd":
        await ask("addcat", "🗂 Category name পাঠান। এক লাইনে একটি; একসঙ্গে একাধিক লাইনও দিতে পারবেন:")
    elif act == "catname":
        cid = int(a[0])
        if q("SELECT 1 FROM categories WHERE id=?", (cid,), one=True):
            await ask(f"catname:{cid}", f"Category #{cid}-এর নতুন নাম পাঠান:")
    elif act == "catstate":
        cid = int(a[0])
        ex("UPDATE categories SET active=1-active WHERE id=?", (cid,))
        await show(update, *S_cats())
    elif act == "catmove":
        cid, direction = int(a[0]), a[1]
        rows = q("SELECT id, sort_order FROM categories WHERE owner_bot=? ORDER BY sort_order, id", (SCOPE.get(),))
        ids = [r[0] for r in rows]
        if cid in ids:
            idx = ids.index(cid)
            other = idx-1 if direction == "up" else idx+1
            if 0 <= other < len(rows):
                first, second = rows[idx], rows[other]
                ex("UPDATE categories SET sort_order=? WHERE id=?", (second[1], first[0]))
                ex("UPDATE categories SET sort_order=? WHERE id=?", (first[1], second[0]))
        await show(update, *S_cats())
    elif act == "catdel":
        cid = int(a[0])
        ex("DELETE FROM categories WHERE id=?", (cid,))
        ex("DELETE FROM captions WHERE category_id=?", (cid,))
        ex("UPDATE videos SET category_id=0 WHERE category_id=?", (cid,))
        await show(update, *S_cats())
    elif act == "caps":
        await show(update, *S_caps())
    elif act == "capadd":
        await ask(f"addcap:{a[0]}", "💬 Caption pathan (ek line = ek caption, ek sathe 10 ta dewa jay):")
    elif act == "capdel":
        ex("DELETE FROM captions WHERE id=?", (int(a[0]),))
        await show(update, *S_caps())
    # --- theme / settings
    elif act == "theme":
        await show(update, *S_theme())
    elif act == "th":
        setS("theme", a[0])
        await show(update, *S_theme())
    elif act == "set":
        await show(update, *S_set())
    elif act == "sadj":
        k, d = a[0], int(a[1])
        if k in ADJ:
            _, lo, hi, step = ADJ[k]
            setS(k, max(lo, min(hi, Si(k) + d * step)))
        await show(update, *S_set())
    elif act == "stog":
        if a[0] in TOG:
            setS(a[0], "0" if S(a[0]) == "1" else "1")
        await show(update, *(S_ap() if a[0] == "post_enabled" else S_set()))
    elif act == "sset":
        await ask(f"sset:{a[0]}", "✏️ Notun App Title pathan:")
    # --- ads
    elif act == "ads":
        await show(update, *S_ads())
    elif act == "adadd":
        await ask("addad", "💰 Ad pathan: text (zone / link / HTML) ba <b>.txt .html .js file</b>.")
    elif act == "adtog":
        ex("UPDATE ads SET active=1-active WHERE id=?", (int(a[0]),))
        await show(update, *S_ads())
    elif act == "addel":
        ex("DELETE FROM ads WHERE id=?", (int(a[0]),))
        await show(update, *S_ads())
    # --- force join
    elif act == "fj":
        await show(update, *S_fj())
    elif act == "fjadd":
        await ask("addch", "📢 3 line e pathan:\n1) Chat ID (-100...) ba @username\n2) Join link\n3) Button er nam (optional)\n"
                           "⚠️ Bot ke oi chat e admin banan.")
    elif act == "fjdel":
        ex("DELETE FROM channels WHERE id=?", (int(a[0]),))
        await show(update, *S_fj())
    elif act == "addfj":
        chat = await ctx.bot.get_chat(a[0])
        pend = q("SELECT id, title FROM channels WHERE chat_id='' AND owner_bot=?", (SCOPE.get(),))
        if pend:
            kb = [[B(f"🔗 {t}", callback_data=f"a:bind:{i}:{chat.id}")] for i, t in pend]
            kb.append([B("🆕 Notun (auto link)", callback_data=f"a:fjnew:{chat.id}")])
            await show(update, f"<b>{h(chat.title)}</b> kon link er channel? Ekta chap din 👇", M(kb))
        else:
            a = ["fjnew", a[0]]
            act = "fjnew"
    if act == "fjnew":
        chat = await ctx.bot.get_chat(a[-1])
        link = await make_link(ctx.bot, chat)
        if not link:
            await show(update, "❌ Invite link banano gelo na. Bot ke 'Invite Users' permission diye admin korun, "
                               "ba Force Join > Manual Add use korun.", M([BACK]))
        else:
            ex("INSERT INTO channels(chat_id, link, title, owner_bot) VALUES(?,?,?,?)", (str(chat.id), link, chat.title or "Channel", SCOPE.get()))
            await show(update, f"✅ Force join e add hoyeche: <b>{h(chat.title)}</b>", M([BACK]))
    elif act == "bind":
        chat = await ctx.bot.get_chat(a[1])
        ex("UPDATE channels SET chat_id=?, title=? WHERE id=?", (str(chat.id), chat.title or "Channel", int(a[0])))
        await show(update, f"✅ Set hoyeche: <b>{h(chat.title)}</b>", M([BACK]))
    # --- auto post targets / storage
    elif act == "ap":
        await show(update, *S_ap())
    elif act == "apadd":
        await ask("addtg", "🤖 Channel/group er Chat ID (-100...) ba @username pathan. Bot oikhane admin hote hobe.")
    elif act == "addtg":
        chat = await ctx.bot.get_chat(a[0])
        ex("INSERT OR IGNORE INTO targets(chat_id,title,bot_id) VALUES(?,?,?)", (str(chat.id), chat.title or "", ctx.bot.id))
        await show(update, f"✅ Auto post e add: <b>{h(chat.title)}</b> (bot @{ctx.bot.username})", M([BACK]))
    elif act == "aptog":
        ex("UPDATE targets SET active=1-active WHERE id=?", (int(a[0]),))
        await show(update, *S_ap())
    elif act == "apdel":
        ex("DELETE FROM targets WHERE id=?", (int(a[0]),))
        await show(update, *S_ap())
    elif act == "apnow":
        ok = await post_next(force=True)
        await show(update, ("📤 Post hoyeche." if ok else "⚠️ Post hoyni (target ba queue te video nei)."), M([BACK]))
    elif act == "apre":
        ex("UPDATE videos SET posted=0")
        await show(update, *S_ap())
    elif act == "addst":
        chat = await ctx.bot.get_chat(a[0])
        setS("storage_chat", chat.id)
        extra = "" if FILE_BOT_ID else "\n(FILE_BOT_TOKEN set na thakle storage lagbe na.)"
        await show(update, f"🗄 Storage channel set: <b>{h(chat.title)}</b>\n"
                           f"File bot @{FILE_BOT_USER or '—'} ke-o ei channel e <b>admin</b> banan.{extra}\n"
                           "⚠️ Aage upload kora video r jonno storage hobe na — notun video theke kaj korbe.", M([BACK]))
    # --- clones
    elif act == "cl":
        await show(update, *S_cl())
    elif act == "cladd":
        await ask("addclone", "🧬 Notun bot er token pathan (BotFather theke):")
    elif act == "cldel":
        cid = int(a[0])
        capp = CLONE_APPS.pop(cid, None)
        if capp:
            await stop_app(capp)
        ex("DELETE FROM clones WHERE id=?", (cid,))
        await show(update, *S_cl())
    elif act == "clm":
        await show(update, *S_clm(int(a[0])))
    elif act == "clsh":
        cid, val = int(a[0]), 1 if a[1] == "1" else 0
        ex("UPDATE clones SET share=? WHERE id=?", (val, cid))
        if len(a) > 2:      # answered from the "add clone" question
            msgtxt = ("✅ Thik ache — original-er <b>shob video</b> ei clone bot-eo dekhabe." if val else
                      "🔒 Thik ache — clone <b>nijer moto alada</b> kaj korbe (nijer video + nijer Mini App naam).")
            await show(update, msgtxt, M([[B("⚙️ Clone settings", callback_data=f"a:clm:{cid}")], BACK]))
        else:
            await show(update, *S_clm(cid))
    elif act == "cltitle":
        await ask("cltitle", "📛 Ei clone-er Mini App-er notun naam likhun:")
        ud["cid"] = int(a[0])
    elif act == "cltitle0":
        ex("UPDATE clones SET title='' WHERE id=?", (int(a[0]),))
        await show(update, *S_clm(int(a[0])))
    elif act == "clpw":
        await ask("clpw", "🔑 Ei clone-er admin panel-er notun password pathan (min 6 character). Message-ta auto delete hobe:")
        ud["cid"] = int(a[0])
    elif act == "vap":
        vid, ok = int(a[0]), a[1] == "1"
        if ok:
            ex("UPDATE videos SET owner_bot=0, posted=0 WHERE id=?", (vid,))
            await show(update, f"✅ Video #{vid} approved — ekhon original bot-eo add hoyeche.", M([BACK]))
        else:
            await show(update, f"❌ Video #{vid} reject kora hoyeche — shudhu clone-e thakbe.", M([BACK]))
    # --- users / broadcast
    elif act == "usr":
        await ask("finduser", "👤 User er Telegram ID pathan:")
    elif act == "ucoin":
        ex("UPDATE users SET coins=MAX(0,coins+?) WHERE user_id=?", (int(a[1]), int(a[0])))
        await show_user(update, int(a[0]))
    elif act == "uban":
        ex("UPDATE users SET banned=1-banned WHERE user_id=?", (int(a[0]),))
        await show_user(update, int(a[0]))
    elif act == "bc":
        await ask("bc", "📣 Je message (text/photo/video) shobai ke pathate chan, ekhon pathan:")


async def show_user(update, uid):
    r = q("SELECT name, username, coins, banned, verified, first_date FROM users WHERE user_id=?", (uid,), one=True)
    if not r:
        await show(update, "❌ User paoa jayni.", M([BACK]))
        return
    refs = n1("SELECT COUNT(*) FROM refs WHERE referrer=?", (uid,))
    wat = n1("SELECT COUNT(*) FROM watched WHERE user_id=?", (uid,))
    text = (f"👤 <b>{h(r[0] or '')}</b> @{h(r[1] or '-')}\nID: <code>{uid}</code>\n🪙 Coin: <b>{r[2]}</b>  👥 Refer: <b>{refs}</b>  "
            f"🎬 Dekhechhe: <b>{wat}</b>\n{'🚫 Banned' if r[3] else '✅ Active'} • verified={r[4]} • join {r[5]}")
    kb = M([[B("+5 🪙", callback_data=f"a:ucoin:{uid}:5"), B("+1 🪙", callback_data=f"a:ucoin:{uid}:1"),
             B("-1 🪙", callback_data=f"a:ucoin:{uid}:-1")],
            [B("✅ Unban" if r[3] else "🚫 Ban", callback_data=f"a:uban:{uid}")], BACK])
    await show(update, text, kb)


async def admin_text(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    msg = update.message
    text = (msg.text or "").strip()
    aw = ctx.user_data.get("await", "")
    if aw == "pw":
        try:
            await msg.delete()
        except Exception:
            pass
        if hmac.compare_digest(text.encode(), panel_password().encode()):
            UNLOCK[(SCOPE.get(), uid)] = time.time() + 6 * 3600
            FAILS.pop(uid, None)
            ctx.user_data.clear()
            t, kb = S_home()
            await ctx.bot.send_message(uid, "🔓 Unlocked (6 ghonta)\n\n" + t, reply_markup=kb, parse_mode="HTML")
        else:
            f = FAILS.setdefault(uid, [0, 0])
            f[0] += 1
            if f[0] >= 5:
                f[0], f[1] = 0, time.time() + 600
                ctx.user_data.clear()
                await ctx.bot.send_message(uid, "⛔ 5 bar vul. 10 minute lock.")
            else:
                await ctx.bot.send_message(uid, f"❌ Vul password. ({f[0]}/5) Abar din:")
        return
    if not unlocked(uid):
        return
    back = M([BACK])
    if aw == "addcat":
        names = [l.strip() for l in text.splitlines() if l.strip()]
        for n in names:
            if not q("SELECT 1 FROM categories WHERE lower(name)=lower(?) AND owner_bot=?", (n[:40], SCOPE.get()), one=True):
                next_order = (q("SELECT COALESCE(MAX(sort_order),0)+1 FROM categories", one=True) or [1])[0]
                ex("INSERT INTO categories(name, active, sort_order, owner_bot) VALUES(?,1,?,?)", (n[:40], next_order, SCOPE.get()))
        ctx.user_data.clear()
        await msg.reply_text(f"✅ {len(names)} ta category add hoyeche.", reply_markup=back)
    elif aw.startswith("catname:"):
        cid = int(aw.split(":", 1)[1])
        name = text.strip()[:40]
        if not name:
            await msg.reply_text("❌ Category name খালি রাখা যাবে না।")
            return
        ex("UPDATE categories SET name=? WHERE id=?", (name, cid))
        ctx.user_data.clear()
        await msg.reply_text("✅ Category name update হয়েছে।", reply_markup=M([[B("🗂 Category Manager", callback_data="a:cats")], BACK]))
    elif aw.startswith("addcap:"):
        cid = int(aw.split(":")[1])
        caps = [l.strip() for l in text.splitlines() if l.strip()]
        for c in caps:
            ex("INSERT INTO captions(category_id, text, owner_bot) VALUES(?,?,?)", (cid, c[:300], SCOPE.get()))
        ctx.user_data.clear()
        await msg.reply_text(f"✅ {len(caps)} ta caption add hoyeche.", reply_markup=back)
    elif aw.startswith("vcap:"):
        vid = int(aw.split(":")[1])
        ex("UPDATE videos SET caption=? WHERE id=?", ("" if text == "-" else text[:300], vid))
        ctx.user_data.clear()
        await msg.reply_text("✅ Caption update hoyeche.", reply_markup=back)
    elif aw.startswith("sset:"):
        setS(aw.split(":")[1], text[:60])
        ctx.user_data.clear()
        await msg.reply_text("✅ Update hoyeche.", reply_markup=back)
    elif aw == "addad":
        ads = parse_ads(text)
        if not ads:
            await msg.reply_text("❌ Ad bujhte parini. Zone number, https link ba HTML/script code din.")
            return
        ctx.user_data.clear()
        await msg.reply_text(f"✅ {save_ads(ads)} ta ad add hoyeche.", reply_markup=M([[B("💰 Ads", callback_data="a:ads")], BACK]))
    elif aw == "addch":
        lines = [l.strip() for l in text.splitlines() if l.strip()]
        if len(lines) < 2:
            await msg.reply_text("❌ Kompokkhe 2 line din (chat id + link).")
            return
        try:
            chat = await ctx.bot.get_chat(lines[0])
            me = await ctx.bot.get_chat_member(chat.id, ctx.bot.id)
        except Exception as e:
            await msg.reply_text(f"❌ Chat paoa jayni: {e}\nBot ke age oi chat e admin korun.")
            return
        title = lines[2] if len(lines) > 2 else (chat.title or lines[0])
        ex("INSERT INTO channels(chat_id, link, title, owner_bot) VALUES(?,?,?,?)", (str(chat.id), lines[1], title, SCOPE.get()))
        warn = "" if me.status in ("administrator", "creator") else "\n⚠️ Bot ekhane admin na! Membership check kaj korbe na."
        ctx.user_data.clear()
        await msg.reply_text(f"✅ Add hoyeche: {h(title)}{warn}", reply_markup=back, parse_mode="HTML")
    elif aw == "addtg":
        try:
            chat = await ctx.bot.get_chat(text.split()[0])
        except Exception as e:
            await msg.reply_text(f"❌ Chat paoa jayni: {e}")
            return
        ex("INSERT OR IGNORE INTO targets(chat_id,title,bot_id) VALUES(?,?,?)", (str(chat.id), chat.title or "", ctx.bot.id))
        ctx.user_data.clear()
        await msg.reply_text(f"✅ Auto post e add: {h(chat.title or '')}", reply_markup=back, parse_mode="HTML")
    elif aw == "addclone":
        tok = text.strip()
        try:
            async with Bot(tok) as b:
                me = await b.get_me()
        except Exception as e:
            await msg.reply_text(f"❌ Token vul: {e}")
            return
        if tok in TOKEN_INFO or tok == FILE_BOT_TOKEN:
            await msg.reply_text("⚠️ Ei bot already cholche.")
            return
        try:
            await msg.delete()
        except Exception:
            pass
        cid = ex("INSERT INTO clones(token, username, share) VALUES(?,?,0)", (tok, me.username)).lastrowid
        ctx.user_data.clear()
        try:
            await start_clone(cid, tok)
        except Exception as e:
            await ctx.bot.send_message(uid, f"❌ Clone start hoyni: {e}", reply_markup=back)
            return
        ask_kb = M([[B("✅ Yes, shob video jabe", callback_data=f"a:clsh:{cid}:1:n")],
                    [B("❌ No, clone alada thakbe", callback_data=f"a:clsh:{cid}:0:n")]])
        ask_txt = (f"✅ Clone chalu: @{h(me.username)}\n\n🎬 Original bot-er <b>shob video</b> ki ei clone bot-e jabe?\n\n"
                   "✅ <b>Yes</b> → shob video clone-eo dekhabe\n"
                   "❌ <b>No</b> → clone nijer moto alada: nijer video + nijer Mini App naam")
        try:
            await main_bot().send_message(uid, ask_txt, reply_markup=ask_kb, parse_mode="HTML")
        except Exception:
            await ctx.bot.send_message(uid, ask_txt, reply_markup=ask_kb, parse_mode="HTML")
    elif aw == "clpw":
        cid = ctx.user_data.get("cid")
        try:
            await msg.delete()
        except Exception:
            pass
        ctx.user_data.clear()
        if cid and len(text) >= 6:
            ex("UPDATE clones SET admin_pass=? WHERE id=?", (text, cid))
            await ctx.bot.send_message(uid, "✅ Clone panel password change hoyeche.", reply_markup=M([[B("⚙️ Clone settings", callback_data=f"a:clm:{cid}")], BACK]))
        else:
            await ctx.bot.send_message(uid, "❌ Password kom-pokkhe 6 character hote hobe.", reply_markup=back)
    elif aw == "cltitle":
        cid = ctx.user_data.get("cid")
        newt = text.strip()[:40]
        ctx.user_data.clear()
        if cid and newt:
            ex("UPDATE clones SET title=? WHERE id=?", (newt, cid))
            await msg.reply_text(f"✅ Mini App naam: {h(newt)}", reply_markup=M([[B("⚙️ Clone settings", callback_data=f"a:clm:{cid}")], BACK]), parse_mode="HTML")
    elif aw == "finduser":
        ctx.user_data.clear()
        if not text.lstrip("-").isdigit():
            await msg.reply_text("❌ Shudhu number ID din.")
            return
        await show_user(update, int(text))
    elif aw == "bc":
        ctx.user_data.clear()
        spawn(do_broadcast(msg.chat_id, msg.message_id, msg.chat_id))
        await msg.reply_text("📣 Broadcast shuru hoyeche, shesh hole janabo.", reply_markup=back)
    elif ("<script" in text or "data-zone" in text) and not SCOPE.get():
        ads = parse_ads(text)
        if ads:
            await msg.reply_text(f"✅ Ad bujhe niyechi — {save_ads(ads)} ta ad add hoyeche.", reply_markup=M([[B("💰 Ads", callback_data="a:ads")]]))


async def admin_media(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    if not unlocked(uid):
        return
    m = update.message
    aw = ctx.user_data.get("await", "")
    doc = m.document
    textlike = bool(doc and ((doc.mime_type or "").startswith("text/") or
                             (doc.file_name or "").lower().endswith((".txt", ".html", ".htm", ".js", ".csv", ".json"))))
    if textlike and not SCOPE.get() and "upcat" not in ctx.user_data and aw in ("", "addad"):
        if (doc.file_size or 0) > 300_000:
            await m.reply_text("❌ File onek boro (max 300KB).")
            return
        f = await doc.get_file()
        content = bytes(await f.download_as_bytearray()).decode("utf-8", "ignore")
        ads = parse_ads(content, doc.file_name or "")
        if not ads:
            await m.reply_text("❌ File e kono ad paini. Zone number, https link ba HTML/script code thakte hobe.")
            return
        ctx.user_data.clear()
        await m.reply_text(f"✅ File theke {save_ads(ads)} ta ad add hoyeche.",
                           reply_markup=M([[B("💰 Ads", callback_data="a:ads")], BACK]))
        return
    if aw == "bc":
        ctx.user_data.clear()
        spawn(do_broadcast(m.chat_id, m.message_id, m.chat_id))
        await m.reply_text("📣 Broadcast shuru hoyeche.")
        return
    cat = ctx.user_data.get("upcat")
    if cat is None:
        return
    is_clone = ctx.bot.id != MAIN_ID
    owner = upload_owner(ctx.bot.id)
    if m.photo and S("image_link_send") == "1":
        url = (m.caption or "").strip()
        if not re.match(r"^https?://\S+$", url):
            await m.reply_text("ছবির Caption-এ ভিডিওর সম্পূর্ণ https:// লিংক দিন।")
            return
        src, kind = m.photo[-1], "photo"
        cur = ex("INSERT INTO videos(category_id,file_id,kind,caption,thumb_id,duration,created_at,is_short,external_url,owner_bot) VALUES(?,?,?,?,?,?,?,?,?,?)",
                 (cat, src.file_id, kind, f"Video link: {url}", src.file_id, 0, now(), 0, url, owner))
        vid = cur.lastrowid
        if is_clone:
            await save_clone_thumb(ctx.bot, src.file_id, vid)
        if owner:
            spawn(notify_clone_upload(vid, owner))
        if S("direct_video_send") == "1":
            for chat_id, title, bot_id in q("SELECT chat_id,title,bot_id FROM targets WHERE active=1"):
                if not bot_can_see_video(bot_id, owner): continue
                app = BOTS.get(bot_id) or BOTS.get(MAIN_ID)
                try:
                    cid = int(chat_id) if str(chat_id).lstrip('-').isdigit() else chat_id
                    await app.bot.send_photo(cid, src.file_id, caption=f"🎬 Video #{vid}\n{url}", reply_markup=M([[B("▶️ Watch video", url=url)]]))
                except Exception as e: log.warning("image-link group send failed: %s", e)
        ctx.user_data["upn"] = ctx.user_data.get("upn", 0) + 1
        await m.reply_text(f"✅ Image + video link save hoyeche — #{vid}")
        return
    if m.video:
        src, kind = m.video, "video"
    elif m.animation:
        src, kind = m.animation, "animation"
    elif m.document and (m.document.mime_type or "").startswith("video/"):
        src, kind = m.document, "document"
    else:
        return
    thumb = getattr(src, "thumbnail", None)
    file_id = src.file_id
    if is_clone:                                   # clone upload -> store a main-bot file_id so Mini App + all bots can use it
        try:
            file_id = await rehome_to_main(ctx.bot, src, kind)
        except Exception as e:
            log.warning("clone upload rehome failed: %s", e)
            await m.reply_text(f"❌ Clone theke upload hoyni (video 20MB er boro hole Bot API pare na): {e}")
            return
    cur = ex("INSERT INTO videos(category_id,file_id,kind,caption,thumb_id,duration,created_at,is_short,owner_bot) VALUES(?,?,?,?,?,?,?,?,?)",
             (cat, file_id, kind, (m.caption or "")[:300], "" if is_clone else (thumb.file_id if thumb else ""),
              int(getattr(src, "duration", 0) or 0), now(), int(ctx.user_data.get("is_short",0)), owner))
    vid = cur.lastrowid
    if is_clone and thumb:
        await save_clone_thumb(ctx.bot, thumb.file_id, vid)
    if owner:
        spawn(notify_clone_upload(vid, owner))
    st = S("storage_chat")
    if FILE_BOT_ID and st:
        try:
            ub = main_bot() if is_clone else ctx.bot
            send = {"video": ub.send_video, "animation": ub.send_animation}.get(kind, ub.send_document)
            sm = await send(int(st), file_id)
            ex("UPDATE videos SET storage_msg_id=? WHERE id=?", (sm.message_id, vid))
        except Exception as e:
            log.warning("storage copy failed: %s", e)
            await m.reply_text(f"⚠️ Storage channel e copy hoyni: {e}")
    # Optional immediate delivery to every active group/channel target.
    if S("direct_video_send") == "1":
        for chat_id, title, bot_id in q("SELECT chat_id,title,bot_id FROM targets WHERE active=1"):
            if not bot_can_see_video(bot_id, owner): continue
            app = BOTS.get(bot_id) or BOTS.get(MAIN_ID)
            try:
                cid = int(chat_id) if str(chat_id).lstrip('-').isdigit() else chat_id
                kb = M([[B("▶️ Mini App e dekhun", url=open_link(app.bot.username, vid))]])
                if kind == "animation": await app.bot.send_animation(cid, file_id, caption=(m.caption or f"Shorts #{vid}")[:900], reply_markup=kb)
                elif kind == "document": await app.bot.send_document(cid, file_id, caption=(m.caption or f"Video #{vid}")[:900], reply_markup=kb)
                else: await app.bot.send_video(cid, file_id, caption=(m.caption or f"Video #{vid}")[:900], reply_markup=kb)
            except Exception as e: log.warning("direct group send failed: %s", e)
    ctx.user_data["upn"] = ctx.user_data.get("upn", 0) + 1
    await m.reply_text(f"✅ Save hoyeche — #{vid} (mot {ctx.user_data['upn']})")


# ---------------------------------------------------------------- jobs
async def cleanup(ctx: ContextTypes.DEFAULT_TYPE):
    rows = q("SELECT rowid, chat_id, message_id, bot_id FROM sent WHERE delete_at<=?", (now(),))
    for rid, chat_id, mid, bid in rows:
        app = BOTS.get(bid)
        if app:
            try:
                await app.bot.delete_message(chat_id, mid)
            except Exception:
                pass
        db.execute("DELETE FROM sent WHERE rowid=?", (rid,))
        await asyncio.sleep(0.05)
    if rows:
        db.commit()


async def thumb_file(vid):
    p = BASE / "thumbs" / f"{vid}.jpg"
    if p.exists():
        return p
    r = q("SELECT thumb_id FROM videos WHERE id=?", (vid,), one=True)
    if not r or not r[0]:
        return None
    try:
        f = await main_bot().get_file(r[0])
        p.parent.mkdir(exist_ok=True)
        await f.download_to_drive(p)
        return p
    except Exception as e:
        log.warning("thumb failed: %s", e)
        return None


async def post_next(force=False):
    if not force:
        if S("post_enabled") != "1":
            return False
        if time.time() - float(S("last_post") or 0) < Si("post_interval") * 60:
            return False
    v = q("SELECT id, views, likes, owner_bot FROM videos WHERE posted=0 AND hidden=0 AND owner_bot=0 ORDER BY id LIMIT 1", one=True)
    targets = q("SELECT chat_id, bot_id FROM targets WHERE active=1")
    if not v or not targets:
        return False
    vid = v[0]
    cap = video_caption(vid)
    text = f"🎬 <b>{h(cap) if cap else 'নতুন ভিডিও!'}</b>\n\n👇 নিচের বাটনে চেপে Mini App এ দেখুন"
    p = await thumb_file(vid)
    data = p.read_bytes() if p else None
    ex("UPDATE videos SET posted=1 WHERE id=?", (vid,))
    setS("last_post", time.time())
    for chat_id, bid in targets:
        app = BOTS.get(bid)
        if not app or not bot_can_see_video(bid, v[3]):
            continue
        cid = int(chat_id) if re.fullmatch(r"-?\d+", chat_id) else chat_id
        kb = M([[B("▶️ ভিডিও দেখুন", url=open_link(app.bot.username, vid))]])
        try:
            if data:
                await app.bot.send_photo(cid, data, caption=text, reply_markup=kb, parse_mode="HTML")
            else:
                await app.bot.send_message(cid, text, reply_markup=kb, parse_mode="HTML")
        except Exception as e:
            log.warning("auto post failed (%s): %s", chat_id, e)
        await asyncio.sleep(0.5)
    return True


async def post_job(ctx: ContextTypes.DEFAULT_TYPE):
    try:
        await post_next()
    except Exception as e:
        log.warning("post job: %s", e)


# ---------------------------------------------------------------- clone video access
CLONE_BLOCKED = {"ads", "adadd", "adtog", "addel", "cl", "cladd", "cldel", "clm", "clsh", "cltitle", "cltitle0", "clpw", "vap"}


def scope_bot():
    """Bot used for membership checks etc.: the clone's own bot inside a clone, else the main bot."""
    app = CLONE_APPS.get(SCOPE.get()) if SCOPE.get() else None
    return (app or BOTS[MAIN_ID]).bot


def uw(col="bot_id"):
    """SQL fragment limiting user/target rows to the clone bot being managed (empty for the main bot)."""
    sc = SCOPE.get()
    if not sc:
        return ""
    app = CLONE_APPS.get(sc)
    return f" AND {col}={int(app.bot.id)}" if app else " AND 0"


def vw():
    sc = SCOPE.get()
    return f" WHERE owner_bot={int(sc)}" if sc else ""


def cat_scope(token):
    """Categories shown in a Mini App: own ones, plus the shared library's if the clone has video access."""
    c = clone_of_token(token)
    if not c:
        return " AND owner_bot=0"
    return f" AND owner_bot IN (0,{int(c[0])})" if c[1] else f" AND owner_bot={int(c[0])}"


def panel_password():
    sc = SCOPE.get()
    if sc:
        r = q("SELECT admin_pass FROM clones WHERE id=?", (sc,), one=True)
        if r and r[0]:
            return r[0]
    return ADMIN_PASSWORD


async def scope_pre(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    c = clone_of_token(ctx.bot.token)
    SCOPE.set(c[0] if c else 0)


async def notify_clone_upload(vid, clone_id):
    r = q("SELECT username FROM clones WHERE id=?", (clone_id,), one=True)
    cap = (q("SELECT caption FROM videos WHERE id=?", (vid,), one=True) or [""])[0] or ""
    text = (f"🧬 Clone <b>@{h(r[0] if r else '?')}</b> theke notun video upload hoyeche (#{vid}).\n" +
            (f"📝 {h(cap[:120])}\n" if cap else "") +
            "\n✅ <b>Approve</b> korle original bot-eo add hobe.\n❌ <b>Reject</b> korle shudhu oi clone-e thakbe.")
    kb = M([[B("✅ Approve", callback_data=f"a:vap:{vid}:1"), B("❌ Reject", callback_data=f"a:vap:{vid}:0")]])
    for adm in ADMINS:
        try:
            await main_bot().send_message(adm, text, reply_markup=kb, parse_mode="HTML")
        except Exception as e:
            log.info("clone upload notify failed: %s", e)
def clone_of_token(token):
    if token == BOT_TOKEN:
        return None
    return q("SELECT id, share, title FROM clones WHERE token=?", (token,), one=True)


def clone_of_bot(bot_id):
    for tok, (bid, _) in list(TOKEN_INFO.items()):
        if bid == bot_id and tok != BOT_TOKEN:
            return q("SELECT id, share, title FROM clones WHERE token=?", (tok,), one=True)
    return None


def upload_owner(bot_id):
    """0 = shared library (main bot + clones with video access). Clone WITHOUT access keeps its own library."""
    c = clone_of_bot(bot_id)
    return c[0] if c else 0


def bot_can_see_video(bot_id, owner):
    if bot_id == MAIN_ID:
        return owner == 0
    c = clone_of_bot(bot_id)
    if not c:
        return owner == 0
    return owner == c[0] or (owner == 0 and bool(c[1]))


def vis(token):
    """SQL fragment limiting videos to what this bot's Mini App may show."""
    c = clone_of_token(token)
    if not c:
        return " AND v.owner_bot=0", []
    if c[1]:
        return " AND v.owner_bot IN (0,?)", [c[0]]
    return " AND v.owner_bot=?", [c[0]]


def can_see(token, vid):
    sql, args = vis(token)
    return q("SELECT 1 FROM videos v WHERE v.id=? AND v.hidden=0" + sql, [vid] + args, one=True) is not None


# ---------------------------------------------------------------- Mini App API
def validate_init(init):
    if not init:
        return None
    try:
        pairs = dict(parse_qsl(init, keep_blank_values=True))
        got = pairs.pop("hash", "")
        dcs = "\n".join(f"{k}={v}" for k, v in sorted(pairs.items()))
        for token in list(TOKEN_INFO):
            secret = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
            calc = hmac.new(secret, dcs.encode(), hashlib.sha256).hexdigest()
            if hmac.compare_digest(calc, got):
                if now() - int(pairs.get("auth_date", "0")) > 86400:
                    return None
                user = json.loads(pairs["user"])
                return user["id"], user, token
    except Exception:
        return None
    return None


def J(d, s=200):
    return web.json_response(d, status=s)


@web.middleware
async def mw(request, handler):
    try:
        if request.path.startswith("/api/"):
            res = validate_init(request.headers.get("X-Init", ""))
            if not res:
                return J({"error": "auth"}, 401)
            uid, user, token = res
            row = q("SELECT verified, banned FROM users WHERE user_id=?", (uid,), one=True)
            if not row or not row[0] or row[1]:
                return J({"error": "locked"}, 403)
            win, cnt = RATE.get(uid, (now(), 0))
            if now() - win > 60:
                win, cnt = now(), 0
            RATE[uid] = (win, cnt + 1)
            if cnt > 150:
                return J({"error": "slow"}, 429)
            request["uid"], request["user"], request["token"] = uid, user, token
            _c = clone_of_token(token)
            SCOPE.set(_c[0] if _c else 0)
        return await handler(request)
    except web.HTTPException:
        raise
    except Exception as e:
        log.exception("api error: %s", e)
        return J({"error": "server"}, 500)


async def body(request):
    try:
        return await request.json()
    except Exception:
        return {}


VSEL = ("SELECT v.id, v.category_id, v.caption, v.views, v.likes, v.created_at, v.duration, c.name "
        "FROM videos v LEFT JOIN categories c ON c.id=v.category_id WHERE v.hidden=0")


def items_from(rows, uid):
    caps = load_caps()
    liked = {r[0] for r in q("SELECT video_id FROM likes WHERE user_id=?", (uid,))}
    favs = {r[0] for r in q("SELECT video_id FROM favs WHERE user_id=?", (uid,))}
    return [{"id": i, "caption": caption_for(i, c, own, caps), "cat": cn or "", "views": v, "likes": l,
             "liked": i in liked, "fav": i in favs, "ts": ts, "dur": d or 0}
            for i, c, own, v, l, ts, d, cn in rows]


async def api_config(request):
    uid = request["uid"]
    u = q("SELECT coins FROM users WHERE user_id=?", (uid,), one=True)
    uname = TOKEN_INFO[request["token"]][1]
    ads = [{"id": i, "kind": k, "value": v} for i, k, v in q("SELECT id, kind, value FROM ads WHERE active=1")]
    response = J({
        "title": ((clone_of_token(request["token"]) or (0, 0, ""))[2] or S("title")), "theme": S("theme"), "reel_ad_minutes": max(1, Si("reel_ad_minutes") or 3), "ads_needed": Si("ads_needed"), "ad_seconds": Si("ad_seconds"),
        "coin_cost": Si("coin_cost"), "coin_per_ref": Si("coin_per_ref"), "feed_ad_every": Si("feed_ad_every"),
        "interstitial": S("interstitial") == "1", "banner": S("banner") == "1", "chips": S("show_chips") == "1",
        "cats": [{"id": i, "name": n} for i, n in q("SELECT id, name FROM categories WHERE active=1" + cat_scope(request["token"]) + " ORDER BY sort_order, id")],
        "ads": ads, "coins": u[0], "lang": get_lang(uid),
        "features": {"shorts": S("shorts_enabled")=="1"}, "themes": [x[0] for x in THEMES], "ref_link": f"https://t.me/{uname}?start=ref_{uid}", "now": now(),
    })
    media_key = secrets.token_urlsafe(32)
    MEDIA_SESSIONS[media_key] = (uid, now() + 3600, request["token"])
    response.set_cookie("qbh_media", media_key, max_age=3600, httponly=True, secure=True, samesite="Lax", path="/media")
    return response


async def api_videos(request):
    uid = request["uid"]
    qs = request.query
    vs, va = vis(request["token"])
    sql, args = VSEL + vs, list(va)
    if qs.get("tab") == "fav":
        sql += " AND v.id IN (SELECT video_id FROM favs WHERE user_id=?)"
        args.append(uid)
    if qs.get("cat", "0").isdigit() and int(qs.get("cat", "0")):
        sql += " AND v.category_id=?"
        args.append(int(qs["cat"]))
    if qs.get("id", "").isdigit():
        sql += " AND v.id=?"
        args.append(int(qs["id"]))
    rows = q(sql + " ORDER BY v.id DESC LIMIT 5000", args)
    items = items_from(rows, uid)
    term = qs.get("q", "").strip().lower()
    if term:
        items = [i for i in items if term in i["caption"].lower() or term in i["cat"].lower()]
    off = int(qs.get("offset", "0")) if qs.get("offset", "0").isdigit() else 0
    lim = min(int(qs.get("limit", "12")) if qs.get("limit", "12").isdigit() else 12, 30)
    return J({"items": items[off:off + lim], "more": off + lim < len(items), "total": len(items)})


async def api_profile(request):
    uid = request["uid"]
    r = q("SELECT name, coins FROM users WHERE user_id=?", (uid,), one=True)
    caps = load_caps()
    wl = []
    for vid, ts, c, own in q("SELECT w.video_id, w.ts, v.category_id, v.caption FROM watched w JOIN videos v ON v.id=w.video_id "
                             "WHERE w.user_id=? ORDER BY w.ts DESC LIMIT 20", (uid,)):
        wl.append({"id": vid, "ts": ts, "caption": caption_for(vid, c, own, caps)})
    return J({
        "name": request["user"].get("first_name", r[0]), "coins": r[1],
        "watched": n1("SELECT COUNT(*) FROM watched WHERE user_id=?", (uid,)),
        "refs": n1("SELECT COUNT(*) FROM refs WHERE referrer=?", (uid,)),
        "favs": n1("SELECT COUNT(*) FROM favs WHERE user_id=?", (uid,)),
        "likes": n1("SELECT COUNT(*) FROM likes WHERE user_id=?", (uid,)), "history": wl,
        "lang": get_lang(uid),
    })


def vid_of(b, token=None):
    try:
        vid = int(b.get("id"))
    except Exception:
        return None
    if token is not None:
        return vid if can_see(token, vid) else None
    return vid if q("SELECT 1 FROM videos WHERE id=? AND hidden=0", (vid,), one=True) else None


async def api_view(request):
    vid = vid_of(await body(request), request["token"])
    if not vid:
        return J({"error": "nf"}, 404)
    uid, ts = request["uid"], now()
    if ex("INSERT OR IGNORE INTO viewlog VALUES(?,?,?)", (uid, vid, ts)).rowcount:
        ex("UPDATE videos SET views=views+1 WHERE id=?", (vid,))
    ex("INSERT INTO watched(user_id,video_id,ts) VALUES(?,?,?) ON CONFLICT(user_id,video_id) DO UPDATE SET ts=excluded.ts", (uid, vid, ts))
    return J({"ok": True, "views": n1("SELECT views FROM videos WHERE id=?", (vid,))})


async def api_like(request):
    uid, vid = request["uid"], vid_of(await body(request), request["token"])
    if not vid:
        return J({"error": "nf"}, 404)
    if q("SELECT 1 FROM likes WHERE user_id=? AND video_id=?", (uid, vid), one=True):
        ex("DELETE FROM likes WHERE user_id=? AND video_id=?", (uid, vid))
        on = False
    else:
        ex("INSERT INTO likes VALUES(?,?)", (uid, vid))
        on = True
    cnt = n1("SELECT COUNT(*) FROM likes WHERE video_id=?", (vid,))
    ex("UPDATE videos SET likes=? WHERE id=?", (cnt, vid))
    return J({"liked": on, "likes": cnt})


async def api_fav(request):
    uid, vid = request["uid"], vid_of(await body(request), request["token"])
    if not vid:
        return J({"error": "nf"}, 404)
    if q("SELECT 1 FROM favs WHERE user_id=? AND video_id=?", (uid, vid), one=True):
        ex("DELETE FROM favs WHERE user_id=? AND video_id=?", (uid, vid))
        return J({"fav": False})
    ex("INSERT INTO favs VALUES(?,?)", (uid, vid))
    return J({"fav": True})


async def api_ad_start(request):
    uid, vid = request["uid"], vid_of(await body(request), request["token"])
    if not vid:
        return J({"error": "nf"}, 404)
    ads = q("SELECT kind, value FROM ads WHERE active=1")
    if not ads:
        return J({"error":"no_ads_configured"}, 503)
    r = q("SELECT done FROM adprog WHERE user_id=? AND video_id=?", (uid, vid), one=True)
    done = r[0] if r else 0
    tok = secrets.token_hex(16)
    ex("INSERT INTO adprog(user_id,video_id,done,tok,tok_ts) VALUES(?,?,?,?,?) "
       "ON CONFLICT(user_id,video_id) DO UPDATE SET tok=excluded.tok, tok_ts=excluded.tok_ts", (uid, vid, done, tok, now()))
    ad = random.choice(ads)
    return J({"token": tok, "seconds": Si("ad_seconds"), "done": done, "need": Si("ads_needed"),
              "ad": {"kind": ad[0], "value": ad[1]}})


async def api_ad_done(request):
    b = await body(request)
    uid, vid = request["uid"], vid_of(b, request["token"])
    r = q("SELECT done, tok, tok_ts FROM adprog WHERE user_id=? AND video_id=?", (uid, vid), one=True) if vid else None
    if not r or not r[1] or r[1] != b.get("token"):
        return J({"error": "token"}, 400)
    if time.time() - r[2] < Si("ad_seconds") - 0.7:
        return J({"error": "early"}, 400)
    done = min(r[0] + 1, Si("ads_needed"))
    ex("UPDATE adprog SET done=?, tok=NULL WHERE user_id=? AND video_id=?", (done, uid, vid))
    return J({"done": done, "need": Si("ads_needed")})


async def api_unlock(request):
    b = await body(request)
    uid, vid = request["uid"], vid_of(b, request["token"])
    if not vid:
        return J({"error": "nf"}, 404)
    if b.get("mode") == "coin":
        cost = Si("coin_cost")
        if ex("UPDATE users SET coins=coins-? WHERE user_id=? AND coins>=?", (cost, uid, cost)).rowcount == 0:
            return J({"error": "coins"}, 400)
    else:
        r = q("SELECT done FROM adprog WHERE user_id=? AND video_id=?", (uid, vid), one=True)
        if not r or r[0] < Si("ads_needed"):
            return J({"error": "ads"}, 400)
        ex("UPDATE adprog SET done=0, tok=NULL WHERE user_id=? AND video_id=?", (uid, vid))
    token = secrets.token_urlsafe(12)
    ex("INSERT INTO grants(token,user_id,video_id,ts) VALUES(?,?,?,?)", (token, uid, vid, now()))
    ex("INSERT OR REPLACE INTO watched VALUES(?,?,?)", (uid, vid, now()))
    if request["token"] == BOT_TOKEN:
        target = delivery_username()
    else:
        target = TOKEN_INFO[request["token"]][1]   # clone bot: video clone bot chat-e jabe, original e na
    return J({"link": f"https://t.me/{target}?start=g_{token}",
              "coins": n1("SELECT coins FROM users WHERE user_id=?", (uid,))})



async def api_shorts(request):
    """Paginated Shorts API. Category/search filtering happens before pagination."""
    uid = request["uid"]
    qs = request.query
    vs, va = vis(request["token"])
    sql, args = VSEL + " AND v.is_short=1" + vs, list(va)
    if qs.get("cat", "0").isdigit() and int(qs.get("cat", "0")):
        sql += " AND v.category_id=?"
        args.append(int(qs["cat"]))
    rows = q(sql + " ORDER BY v.id DESC LIMIT 5000", args)
    items = items_from(rows, uid)
    term = qs.get("q", "").strip().lower()
    if term:
        items = [v for v in items if term in v["caption"].lower() or term in v["cat"].lower()]
    try:
        offset = max(0, int(qs.get("offset", "0")))
        limit = max(1, min(20, int(qs.get("limit", "8"))))
    except (TypeError, ValueError):
        offset, limit = 0, 8
    page = items[offset:offset + limit]
    return J({"items": page, "total": len(items), "offset": offset,
              "more": offset + len(page) < len(items)})

async def api_report(request):
    b=await body(request); target=b.get("user"); reason=str(b.get("reason","Report")).strip()[:300]
    if not isinstance(target,int) or target==request["uid"]: return J({"error":"invalid"},400)
    if not q("SELECT 1 FROM users WHERE user_id=?",(target,),one=True): return J({"error":"user"},404)
    ex("INSERT INTO user_reports(reporter_id,target_id,reason,created_at) VALUES(?,?,?,?)",(request["uid"],target,reason,now()))
    apply_report_captcha()
    return J({"ok":True,"captcha":S("captcha")=="1"})

async def api_language(request):
    b=await body(request); lang=str(b.get("lang", "en"))[:8]
    if lang not in ("bn","en"): return J({"error":"language"},400)
    ex("INSERT INTO user_languages(user_id,lang) VALUES(?,?) ON CONFLICT(user_id) DO UPDATE SET lang=excluded.lang",(request["uid"],lang))
    return J({"ok":True,"lang":lang})

async def api_video_report(request):
    b = await body(request)
    uid = request["uid"]
    try: vid = int(b.get("id"))
    except (TypeError, ValueError): return J({"error":"invalid"},400)
    if not can_see(request["token"], vid):
        return J({"error":"nf"},404)
    if q("SELECT 1 FROM video_reports WHERE reporter_id=? AND video_id=? AND created_at>?", (uid,vid,now()-86400), one=True):
        return J({"error":"duplicate"},409)
    reason = str(b.get("reason", "Inappropriate content")).strip()[:200] or "Inappropriate content"
    ex("INSERT INTO video_reports(reporter_id,video_id,reason,created_at) VALUES(?,?,?,?)", (uid,vid,reason,now()))
    apply_report_captcha()
    return J({"ok":True})

async def api_history_clear(request):
    ex("DELETE FROM watched WHERE user_id=?", (request["uid"],))
    return J({"ok":True})

async def media_handler(request):
    uid = None
    mtoken = None
    media_key = request.cookies.get("qbh_media", "")
    session = MEDIA_SESSIONS.get(media_key)
    if session and session[1] >= now():
        uid, mtoken = session[0], session[2]
    else:
        MEDIA_SESSIONS.pop(media_key, None)
        auth = validate_init(request.headers.get("X-Init", ""))
        if auth: uid, mtoken = auth[0], auth[2]
    if not uid: return web.Response(status=401)
    row = q("SELECT verified,banned FROM users WHERE user_id=?", (uid,), one=True)
    if not row or not row[0] or row[1]: return web.Response(status=403)
    try: vid = int(request.match_info["vid"])
    except ValueError: return web.Response(status=404)
    if mtoken is not None and not can_see(mtoken, vid): return web.Response(status=404)
    row = q("SELECT file_id,kind,external_url FROM videos WHERE id=? AND hidden=0", (vid,), one=True)
    if not row: return web.Response(status=404)
    file_id, kind, external = row
    if external: raise web.HTTPFound(external)
    if kind not in ("video", "animation", "document"): return web.Response(status=415)
    upstream = None
    try:
        tgfile = await main_bot().get_file(file_id)
        url = f"https://api.telegram.org/file/bot{BOT_TOKEN}/{tgfile.file_path}"
        headers = {}
        if request.headers.get("Range"):
            headers["Range"] = request.headers["Range"]
        from aiohttp import ClientTimeout
        async with ClientSession(timeout=ClientTimeout(total=None, sock_connect=20, sock_read=90)) as client:
            async with client.get(url, headers=headers) as upstream:
                if upstream.status not in (200, 206):
                    return web.Response(status=502)
                out_headers = {
                    "Content-Type": upstream.headers.get("Content-Type", "video/mp4"),
                    "Cache-Control": "private, max-age=60",
                    "Accept-Ranges": upstream.headers.get("Accept-Ranges", "bytes"),
                }
                for key in ("Content-Length", "Content-Range"):
                    if key in upstream.headers: out_headers[key] = upstream.headers[key]
                response = web.StreamResponse(status=upstream.status, headers=out_headers)
                await response.prepare(request)
                async for chunk in upstream.content.iter_chunked(256 * 1024):
                    await response.write(chunk)
                await response.write_eof()
                return response
    except (ConnectionResetError, asyncio.CancelledError):
        raise
    except Exception as e:
        log.warning("media stream failed: %s", e)
        return web.Response(status=502)


async def thumb_handler(request):
    vid = int(request.match_info["vid"]) if request.match_info["vid"].isdigit() else 0
    p = await thumb_file(vid) if vid else None
    if not p:
        return web.Response(status=404)
    return web.FileResponse(p, headers={"Cache-Control": "public, max-age=86400"})


async def health(request):
    return web.Response(text="ok")


async def index_handler(request):
    return web.FileResponse(BASE / "webapp" / "index.html", headers={"Cache-Control": "no-cache"})


def make_web():
    app = web.Application(middlewares=[mw], client_max_size=16 * 1024 * 1024)
    app.router.add_get("/", index_handler)
    app.router.add_get("/health", health)
    app.router.add_get("/thumb/{vid}", thumb_handler)
    app.router.add_get("/media/{vid}", media_handler)
    app.router.add_get("/api/config", api_config)
    app.router.add_get("/api/videos", api_videos)
    app.router.add_get("/api/profile", api_profile)
    app.router.add_get("/api/shorts", api_shorts)
    for path, fn in (("view", api_view), ("like", api_like), ("fav", api_fav), ("ad/start", api_ad_start),
                     ("ad/done", api_ad_done), ("unlock", api_unlock), ("report", api_report), ("video-report", api_video_report),
                     ("history/clear", api_history_clear), ("language", api_language)):

        app.router.add_post("/api/" + path, fn)
    return app


# ---------------------------------------------------------------- bot boot
def build_user_app(token, main=False):
    app = Application.builder().token(token).concurrent_updates(True).build()
    app.add_handler(TypeHandler(Update, scope_pre), group=-2)
    admf = filters.User(user_id=list(ADMINS)) & filters.ChatType.PRIVATE
    app.add_handler(CommandHandler("admin", admin_cmd, filters=admf))
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CallbackQueryHandler(captcha_cb, pattern=r"^cap:"))
    app.add_handler(CallbackQueryHandler(lang_cb, pattern=r"^lang:"))
    app.add_handler(CallbackQueryHandler(verify_cb, pattern=r"^verify$"))
    app.add_handler(CallbackQueryHandler(me_cb, pattern=r"^me:"))
    app.add_handler(CallbackQueryHandler(admin_cb, pattern=r"^a:"))
    if main:
        app.add_handler(ChatMemberHandler(chat_member_update, ChatMemberHandler.CHAT_MEMBER))
        app.add_handler(ChatJoinRequestHandler(join_request_update))
    app.add_handler(ChatMemberHandler(my_chat_member_update, ChatMemberHandler.MY_CHAT_MEMBER))
    app.add_handler(MessageHandler(admf & (filters.VIDEO | filters.ANIMATION | filters.Document.ALL), admin_media))
    app.add_handler(MessageHandler(admf & filters.TEXT & ~filters.COMMAND, admin_text))
    return app


async def boot(app):
    await app.initialize()
    await app.start()
    await app.updater.start_polling(allowed_updates=Update.ALL_TYPES)
    BOTS[app.bot.id] = app
    if WEBAPP_URL and app.bot.token != FILE_BOT_TOKEN:
        try:   # default menu button for everyone: "Open App"
            await app.bot.set_chat_menu_button(menu_button=MenuButtonWebApp(text="Open App", web_app=WebAppInfo(url=app_url())))
        except Exception as e:
            log.info("default menu button failed: %s", e)
    return app


async def stop_app(app):
    BOTS.pop(app.bot.id, None)
    for t in [t for t, (bid, _) in TOKEN_INFO.items() if bid == app.bot.id]:
        TOKEN_INFO.pop(t, None)
    try:
        await app.updater.stop()
        await app.stop()
        await app.shutdown()
    except Exception as e:
        log.warning("stop failed: %s", e)


async def start_clone(cid, token):
    app = build_user_app(token)
    await boot(app)
    TOKEN_INFO[token] = (app.bot.id, app.bot.username)
    CLONE_APPS[cid] = app
    try:
        await app.bot.set_my_description(BIO)
    except Exception:
        pass


async def amain():
    global MAIN_ID, FILE_BOT_ID, FILE_BOT_USER
    runner = web.AppRunner(make_web())
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", PORT).start()
    log.info("web server on :%s  WEBAPP_URL=%s", PORT, WEBAPP_URL or "(not set)")

    main_app = build_user_app(BOT_TOKEN, main=True)
    await boot(main_app)
    MAIN_ID = main_app.bot.id
    TOKEN_INFO[BOT_TOKEN] = (MAIN_ID, main_app.bot.username)
    try:
        await main_app.bot.set_my_description(BIO)
        await main_app.bot.set_my_short_description("বাংলাদেশি ভাইরাল ভিডিও | জয়েন করে Verify করুন")
    except Exception as e:
        log.warning("set bio failed: %s", e)
    main_app.job_queue.run_repeating(cleanup, interval=60, first=15)
    main_app.job_queue.run_repeating(post_job, interval=30, first=20)

    if FILE_BOT_TOKEN:
        fapp = Application.builder().token(FILE_BOT_TOKEN).concurrent_updates(True).build()
        fapp.add_handler(CommandHandler("start", file_start))
        await boot(fapp)
        FILE_BOT_ID, FILE_BOT_USER = fapp.bot.id, fapp.bot.username
        log.info("file bot @%s ready", FILE_BOT_USER)

    for cid, tok in q("SELECT id, token FROM clones"):
        try:
            await start_clone(cid, tok)
        except Exception as e:
            log.warning("clone %s failed: %s", cid, e)

    notes = []
    if not WEBAPP_URL:
        notes.append("⚠️ WEBAPP_URL set kora nei — Mini App button kaj korbe na.")
    if FILE_BOT_TOKEN and not S("storage_chat"):
        notes.append("⚠️ File bot ache kintu Storage channel set nei: private channel baniye main bot + file bot ke admin korun, "
                     "tarpor main bot ke oi channel e add korle button ashbe (Storage).")
    if not q("SELECT 1 FROM ads WHERE active=1", one=True):
        notes.append("ℹ️ Kono ad nei. /admin > Ads theke ad add korun (income er jonno).")
    for a in ADMINS:
        try:
            await main_app.bot.send_message(a, "✅ Bot chalu hoyeche. /admin diye panel khulun.\n\n" + "\n".join(notes))
        except Exception:
            pass
    await asyncio.Event().wait()


if __name__ == "__main__":
    try:
        asyncio.run(amain())
    except KeyboardInterrupt:
        pass
