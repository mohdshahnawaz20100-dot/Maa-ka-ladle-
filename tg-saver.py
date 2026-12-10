#!/usr/bin/env python3
# TG SAVER BY MAX
# Download pip telethon first

import asyncio
import json
import os
import random
import re
import sqlite3
import string
import time
from datetime import datetime, timezone

from telethon import TelegramClient, events, functions, types, Button
from telethon.errors import (FloodWaitError, PhoneCodeExpiredError,
                             PhoneCodeInvalidError, PhoneNumberInvalidError,
                             RPCError, SessionPasswordNeededError)
from telethon.sessions import StringSession
from telethon.tl.types import (DocumentAttributeAudio, DocumentAttributeFilename,
                               DocumentAttributeVideo, MessageMediaDocument,
                               MessageMediaPhoto)

# ───────────────────────── config ─────────────────────────

BOT_TOKEN = "9221759764:AAGA4qKG9qO7LwnuRU1ozZ1GiDiABVeJeRY"
OWNER_ID = 9080942526      # 0 = first /start claims ownership

# public telegram desktop pair — dont change this
PUB_ID = 2040
PUB_HASH = "b18441a1ff607e10a989891a5462e627"

# ───────────────────────── paths ─────────────────────────

CFG_PATH = "saverbot.json"
DB_PATH = "saverbot.db"
MEDIA_DIR = "media"
USER_SESS = "user_session.session"
os.makedirs(MEDIA_DIR, exist_ok=True)

RUNTIME = {"storage_chat": "", "session": "", "owner": 0,
           "api_id": 0, "api_hash": ""}
if os.path.exists(CFG_PATH):
    try:
        RUNTIME.update(json.load(open(CFG_PATH)))
    except (OSError, ValueError):
        pass

def cfg_save():
    try:
        json.dump(RUNTIME, open(CFG_PATH, "w"), indent=2)
    except OSError:
        pass

def owner():
    return OWNER_ID or int(RUNTIME.get("owner") or 0)

def allowed(uid):
    o = owner()
    return bool(o) and uid == o

SC_MAP = dict(zip("abcdefghijklmnopqrstuvwxyz",
                  "ᴀʙᴄᴅᴇꜰɢʜɪᴊᴋʟᴍɴᴏᴘqʀꜱᴛᴜᴠᴡxʏᴢ"))
FRAMES = "◐◓◑◒"

def sc(s):
    return "".join(SC_MAP.get(c, c) for c in s)

def bar(pct, w=14):
    f = max(0, min(w, int(w * pct / 100)))
    return "▰" * f + "▱" * (w - f)

def safe(text, n=900):
    return re.sub(r"\s+", " ", text or "").strip()[:n]

def plain_text(msg):
    return not msg.media or isinstance(msg.media, types.MessageMediaWebPage)

def title_of(ent):
    return getattr(ent, "title", None) or getattr(ent, "username", None) or str(ent.id)

# ───────────────────────── db ─────────────────────────

DB = sqlite3.connect(DB_PATH, check_same_thread=False)
DB.execute("""CREATE TABLE IF NOT EXISTS saved (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id INTEGER, msg_id INTEGER, kind TEXT, path TEXT, caption TEXT,
    one_time INTEGER DEFAULT 0, restricted INTEGER DEFAULT 0,
    saved_at TEXT, UNIQUE(chat_id, msg_id))""")
DB.commit()

def record(chat_id, msg_id, kind, path, caption, one_time, restricted):
    try:
        DB.execute("INSERT OR IGNORE INTO saved (chat_id,msg_id,kind,path,caption,"
                   "one_time,restricted,saved_at) VALUES (?,?,?,?,?,?,?,?)",
                   (chat_id, msg_id, kind, path, caption, one_time, restricted,
                    datetime.now(timezone.utc).isoformat()))
        DB.commit()
        return True
    except sqlite3.Error:
        return False

def stats():
    r = DB.execute("SELECT COUNT(*),SUM(one_time),SUM(restricted) FROM saved").fetchone()
    return (r[0] or 0), (r[1] or 0), (r[2] or 0)

# ───────────────────────── clients ─────────────────────────

bot = TelegramClient("bot_session", PUB_ID, PUB_HASH)
user = None
STATE = {}
SCAN = {"items": []}
PER_PAGE = 6

async def need_user():
    if user is None or not user.is_connected():
        return False
    try:
        return bool(await user.is_user_authorized())
    except RPCError:
        return False

# ───────────────────────── media helpers ─────────────────────────

def ext_for(msg):
    if isinstance(msg.media, MessageMediaPhoto):
        return ".jpg"
    if isinstance(msg.media, MessageMediaDocument):
        for a in msg.media.document.attributes:
            if isinstance(a, DocumentAttributeFilename):
                e = os.path.splitext(a.file_name)[1]
                if e:
                    return e.lower()[:8]
        bits = (msg.media.document.mime_type or "").split("/")
        if len(bits) == 2:
            return "." + bits[1].split(";")[0].replace("x-", "")[:8]
    return ".bin"

def kind_of(msg):
    if isinstance(msg.media, MessageMediaPhoto):
        return "photo"
    for a in (msg.media.document.attributes if msg.media else []):
        if isinstance(a, DocumentAttributeVideo):
            return "video"
        if isinstance(a, DocumentAttributeAudio):
            return "voice" if a.voice else "audio"
    return "file"

def target(chat_id, msg_id, ext):
    return os.path.join(MEDIA_DIR, f"{int(time.time())}_{chat_id}_{msg_id}_"
                                   f"{''.join(random.choices(string.ascii_lowercase, k=4))}{ext}")

def title(msg):
    try:
        return msg.chat.title or msg.chat.username or str(msg.chat_id)
    except Exception:
        return str(msg.chat_id)

async def prog(msg, label):
    last = [0.0]
    async def cb(cur, total):
        if not total:
            return
        now = time.time()
        if now - last[0] < 0.8:
            return
        last[0] = now
        pct = cur * 100 // total
        try:
            await msg.edit(f"<b>{label}</b>\n<code>{bar(pct)}</code> <b>{pct}%</b>")
        except RPCError:
            pass
    return cb

async def grab(client, msg, status=None, one_time=False, restricted=False):
    if not msg.media:
        return None
    path = target(msg.chat_id, msg.id, ext_for(msg))
    cb = await prog(status, "⬇️ downloading") if status else None
    try:
        got = await client.download_media(msg, file=path, progress_callback=cb)
    except FloodWaitError as ex:
        await asyncio.sleep(ex.seconds + 2)
        got = await client.download_media(msg, file=path)
    except RPCError:
        return None
    if not got or not os.path.exists(got):
        return None
    if record(msg.chat_id, msg.id, kind_of(msg), got, safe(msg.text),
              int(one_time), int(restricted)):
        return got
    try:
        os.remove(got)
    except OSError:
        pass
    return None

async def mirror(path, caption):
    if not RUNTIME.get("storage_chat"):
        return
    try:
        await bot.send_file(int(RUNTIME["storage_chat"]), path, caption=caption,
                            force_document=True)
    except (RPCError, ValueError):
        pass

async def deliver(path, caption, one_time, kind, src):
    head = f"{'1x ' if one_time else ''}{kind} · {src}"
    await bot.send_file(owner(), path, caption=f"{head}\n\n{caption}".strip())
    await mirror(path, caption)

# ───────────────────────── ui ─────────────────────────

CANCEL_ROW = [[Button.inline("✖ Cancel", b"cancel")]]

def panel():
    return [[Button.inline("📥 Save link", b"link"),
             Button.inline("📡 Scan chnls", b"scan")],
            [Button.inline("🔐 Login", b"login"),
             Button.inline("📊 Stats", b"stats")],
            [Button.inline("🗂 Storage", b"storage"),
             Button.inline("🗑 Delete session", b"kill")],
            [Button.inline("❌ Close", b"close")]]

HELP = (
    "🗂 <b>" + sc("saver") + "</b>\n\n"
    "▸ forward or send media here → saved\n"
    "▸ view-once &amp; spoilers supported\n"
    "▸ <code>/save &lt;link&gt;</code> — public or private channel, then pick all or one\n"
    "▸ <code>/clone &lt;link&gt; [n]</code> — archive last n posts\n"
    "▸ 📡 <b>" + sc("scan chnls") + "</b> — list your channels, pick one\n\n"
    "🔓 <b>" + sc("in any chat") + "</b>\n"
    "▸ reply to a 1x photo/video/voice with <code>.vv</code> → Saved Messages\n"
    "▸ <code>.vvx</code> — same, then deletes the original\n\n"
    "⚙️ <b>" + sc("setup") + "</b>\n"
    "▸ <code>/login</code> — connect a user session\n"
    "▸ <code>/storage &lt;link|id|off&gt;</code> — archive target\n"
    "▸ <code>/logout</code>, <code>/stats</code>, <code>/id</code>, <code>/scan</code>"
)

async def cancel(e):
    STATE.clear()
    try:
        await e.edit("✖ cancelled", buttons=[[Button.inline("↩️ Back", b"back")]])
    except RPCError:
        await e.reply("✖ cancelled")

@bot.on(events.NewMessage(pattern=r"^/(start|help)$", incoming=True))
async def cmd_help(e):
    if not owner():
        RUNTIME["owner"] = e.sender_id
        cfg_save()
        await e.reply(f"👑 claimed by <code>{e.sender_id}</code>", parse_mode="html")
    if not allowed(e.sender_id):
        return await e.reply(f"🔒 not for you\n<code>{e.sender_id}</code>",
                             parse_mode="html")
    if await need_user():
        await e.reply(HELP, parse_mode="html", buttons=panel())
    else:
        await e.reply("👋 <b>" + sc("welcome") + "</b>\n\nconnect an account first.",
                      parse_mode="html",
                      buttons=[[Button.inline("🔐 Login now", b"login")],
                               [Button.inline("❌ Close", b"close")]])

@bot.on(events.NewMessage(pattern=r"^/cancel$", incoming=True))
async def cmd_cancel(e):
    if allowed(e.sender_id):
        STATE.clear()
        await e.reply("✖ cancelled")

@bot.on(events.CallbackQuery())
async def on_click(e):
    if not allowed(e.sender_id):
        return await e.answer("not for you", alert=True)
    d = e.data.decode()
    if d == "close":
        return await e.delete()
    await e.answer()
    if d == "cancel":
        return await cancel(e)
    if d.startswith("scp:"):
        p = int(d.split(":")[1])
        return await e.edit(f"📡 <b>{len(SCAN['items'])}</b> channels — pick one",
                            parse_mode="html",
                            buttons=scan_page(p, len(SCAN["items"])))
    if d.startswith("sc:"):
        i = int(d.split(":")[1])
        if i >= len(SCAN["items"]):
            return await e.edit("⌛️ expired — rescan",
                                buttons=[[Button.inline("🔄 Rescan", b"scan"),
                                          Button.inline("↩️ Back", b"back")]])
        cid, name = SCAN["items"][i]
        try:
            ent = await user.get_entity(cid)
        except (ValueError, RPCError) as ex:
            return await e.edit(f"❌ {ex.__class__.__name__}")
        STATE.clear()
        return await ask_mode(ent, e)
    if d == "scan":
        return await do_scan(e)
    if d == "login":
        return await start_login(e)
    if d == "kill":
        return await delete_session(e)
    if d == "stats":
        t, o, r = stats()
        return await e.edit(f"📊 <b>{sc('totals')}</b>\n\n▸ saved <b>{t}</b>\n"
                            f"▸ one-time <b>{o}</b>\n▸ restricted <b>{r}</b>",
                            parse_mode="html",
                            buttons=[[Button.inline("↩️ Back", b"back")]])
    if d == "storage":
        cur = RUNTIME.get("storage_chat") or "—"
        STATE["step"] = "storage"
        return await e.edit(f"🗂 <b>{sc('archive target')}</b>\n\ncurrent: <code>{cur}</code>"
                            "\n\nsend a channel link, id, or `off`", parse_mode="html",
                            buttons=CANCEL_ROW)
    if d == "link":
        if not await need_user():
            return await e.edit("🔐 no session yet",
                                buttons=[[Button.inline("Login", b"login")],
                                         [Button.inline("↩️ Back", b"back")]])
        STATE["step"] = "link"
        return await e.edit("🔗 <b>" + sc("send the link") + "</b>\n\n"
                            "public or private/invite channel link",
                            parse_mode="html", buttons=CANCEL_ROW)
    if d == "all":
        ent = await current_ent()
        if not ent:
            return await e.edit("⌛️ expired — try again",
                                buttons=[[Button.inline("↩️ Back", b"back")]])
        prot = bool(getattr(ent, "has_protected_content", False))
        STATE.clear()
        await e.edit(f"🗂 archiving everything from <b>{title_of(ent)}</b>…",
                     parse_mode="html")
        return await archive(ent, None, e, prot)
    if d == "one":
        if not STATE.get("ent_id") and not STATE.get("link"):
            return await e.edit("⌛️ expired — try again",
                                buttons=[[Button.inline("↩️ Back", b"back")]])
        STATE["step"] = "msgid"
        return await e.edit("🔢 <b>send the message id</b>\n\n"
                            "<i>a full link to the post works too</i>",
                            parse_mode="html", buttons=CANCEL_ROW)
    if d == "back":
        STATE.clear()
        return await e.edit(HELP, parse_mode="html", buttons=panel())

# ───────────────────────── scan ─────────────────────────

def scan_page(page, total):
    rows, start = [], page * PER_PAGE
    for i, (cid, name) in enumerate(SCAN["items"][start:start + PER_PAGE], start):
        label = ("📡 " + name)[:46]
        rows.append([Button.inline(label, f"sc:{i}".encode())])
    nav = []
    if page > 0:
        nav.append(Button.inline("◀️", f"scp:{page - 1}".encode()))
    if start + PER_PAGE < total:
        nav.append(Button.inline("▶️", f"scp:{page + 1}".encode()))
    if nav:
        rows.append(nav)
    rows.append([Button.inline("🔄 Rescan", b"scan"),
                 Button.inline("↩️ Back", b"back")])
    return rows

async def do_scan(e):
    if not await need_user():
        return await e.edit("🔐 no session yet",
                            buttons=[[Button.inline("🔐 Login", b"login")],
                                     [Button.inline("↩️ Back", b"back")]])
    await e.edit("📡 scanning your channels…")
    SCAN["items"] = []
    try:
        async for d in user.iter_dialogs(limit=300):
            if not d.is_channel:
                continue
            SCAN["items"].append((d.id, d.title or d.name or str(d.id)))
    except FloodWaitError as ex:
        await asyncio.sleep(ex.seconds + 2)
    except RPCError as ex:
        return await e.edit(f"❌ {ex.__class__.__name__}",
                            buttons=[[Button.inline("↩️ Back", b"back")]])
    SCAN["items"].sort(key=lambda x: x[1].lower())
    if not SCAN["items"]:
        return await e.edit("📡 no channels found",
                            buttons=[[Button.inline("🔄 Rescan", b"scan"),
                                      Button.inline("↩️ Back", b"back")]])
    await e.edit(f"📡 <b>{len(SCAN['items'])}</b> channels — pick one",
                 parse_mode="html",
                 buttons=scan_page(0, len(SCAN["items"])))

@bot.on(events.NewMessage(pattern=r"^/scan$", incoming=True))
async def cmd_scan(e):
    if allowed(e.sender_id):
        await do_scan(e)

# ───────────────────────── session ─────────────────────────

async def build_user(session_str=""):
    global user
    if user is not None:
        try:
            await user.disconnect()
        except Exception:
            pass
    user = TelegramClient(StringSession(session_str),
                          int(RUNTIME["api_id"]), RUNTIME["api_hash"],
                          device_model="Saver", system_version="Android 13")
    user.on(events.NewMessage(outgoing=True, pattern=r"^\.vvx?$"))(cmd_vv)
    await user.connect()
    return user

async def delete_session(e):
    global user
    STATE.clear()
    if user is not None:
        try:
            if await user.is_user_authorized():
                await user.log_out()
        except RPCError:
            pass
        try:
            await user.disconnect()
        except Exception:
            pass
        user = None
    for f in (USER_SESS, USER_SESS + "-journal"):
        try:
            os.remove(f)
        except OSError:
            pass
    RUNTIME.update(session="", api_id=0, api_hash="")
    cfg_save()
    await e.edit("🗑 <b>" + sc("session deleted") + "</b>\n\ncredentials wiped, "
                 "logged out.", parse_mode="html",
                 buttons=[[Button.inline("🔐 Login again", b"login")],
                          [Button.inline("↩️ Back", b"back")]])

async def start_login(e):
    STATE.clear()
    STATE["step"] = "api_id"
    note = "\n\n<i>a session already exists — finishing will replace it</i>" \
        if await need_user() else ""
    await e.edit("🔐 <b>" + sc("login") + "</b>  <i>1/4</i>\n\n"
                 "send your <code>api_id</code>\n<i>from my.telegram.org</i>" + note,
                 parse_mode="html", buttons=CANCEL_ROW)

async def finish_login(e):
    me = await user.get_me()
    RUNTIME["session"] = user.session.save()
    cfg_save()
    STATE.clear()
    uname = f"@{me.username}" if me.username else me.first_name
    await e.reply(f"✅ <b>{sc('connected')}</b>\n\nlogged in as <b>{uname}</b>\n"
                  f"id <code>{me.id}</code>\n\n"
                  f"reply to any 1x media with <code>.vv</code> in any chat.\n\n"
                  f"🔗 <b>now send the link to save from</b>", parse_mode="html",
                  buttons=CANCEL_ROW)
    STATE["step"] = "link"

@bot.on(events.NewMessage(pattern=r"^/login$", incoming=True))
async def cmd_login(e):
    if allowed(e.sender_id):
        await start_login(e)

@bot.on(events.NewMessage(pattern=r"^/logout$", incoming=True))
async def cmd_logout(e):
    if allowed(e.sender_id):
        await delete_session(e)

@bot.on(events.NewMessage(pattern=r"^/storage(?:\s+(.+))?$", incoming=True))
async def cmd_storage(e):
    if not allowed(e.sender_id):
        return
    v = (e.pattern_match.group(1) or "").strip()
    if not v:
        return await e.reply(f"current: <code>{RUNTIME.get('storage_chat') or '—'}</code>",
                             parse_mode="html")
    if v.lower() in ("off", "none", "-"):
        RUNTIME["storage_chat"] = ""
        cfg_save()
        return await e.reply("🗂 cleared")
    if not await need_user():
        return await e.reply("🔐 login first")
    ent, _, err = await resolve(v)
    if not ent:
        return await e.reply(f"❌ {err}")
    RUNTIME["storage_chat"] = str(ent.id)
    cfg_save()
    await e.reply("🗂 set")

@bot.on(events.NewMessage(pattern=r"^/id$", incoming=True))
async def cmd_id(e):
    await e.reply(f"<code>{e.sender_id}</code>", parse_mode="html")

@bot.on(events.NewMessage(pattern=r"^/stats$", incoming=True))
async def cmd_stats(e):
    if not allowed(e.sender_id):
        return
    t, o, r = stats()
    await e.reply(f"📊 saved <b>{t}</b> · one-time <b>{o}</b> · restricted <b>{r}</b>",
                  parse_mode="html")

# ───────────────────────── links ─────────────────────────

LINK = re.compile(r"(?:https?://)?(?:www\.)?t(?:elegram)?\.me/"
                  r"(?:c/(\d+)|([A-Za-z0-9_+]+))(?:/(\d+))?", re.I)

async def resolve(arg):
    """(entity, message_id, error) — error is '' on success."""
    m = LINK.search(arg or "")
    if not m:
        return None, None, "not a t.me link"
    internal, username, mid = m.group(1), m.group(2), m.group(3)
    mid = int(mid) if mid else None
    try:
        if internal:
            cid = int(f"-100{internal}")
            try:
                ent = await user.get_entity(cid)
            except (ValueError, RPCError):
                await user.get_dialogs()
                ent = await user.get_entity(cid)
        elif username.startswith("+"):
            inv = await user(functions.messages.CheckChatInviteRequest(username))
            if isinstance(inv, types.ChatInviteAlready):
                ent = inv.chat
            else:
                return None, None, ("invite not joined — join with the session "
                                    "account first")
        else:
            ent = await user.get_entity(username)
    except FloodWaitError as ex:
        await asyncio.sleep(ex.seconds + 2)
        return None, None, "flood wait, retry"
    except RPCError as ex:
        return None, None, f"{ex.__class__.__name__} — join it with the session account"
    except ValueError:
        return None, None, "not found — join the channel first"
    return ent, mid, ""

async def current_ent():
    if STATE.get("ent_id"):
        try:
            return await user.get_entity(STATE["ent_id"])
        except (ValueError, RPCError):
            return None
    if STATE.get("link"):
        ent, _, _ = await resolve(STATE["link"])
        return ent
    return None

async def ask_mode(ent, status):
    STATE["step"] = "mode"
    STATE["ent_id"] = ent.id
    try:
        await status.edit(f"🗂 <b>{title_of(ent)}</b>\n\nwhat do you want to save?",
                          parse_mode="html",
                          buttons=[[Button.inline("📥 All media", b"all"),
                                    Button.inline("1️⃣ One message", b"one")],
                                   [Button.inline("✖ Cancel", b"cancel")]])
    except RPCError:
        pass

async def save_one(ent, mid, prot, status):
    try:
        msg = await user.get_messages(ent, ids=mid)
    except FloodWaitError as ex:
        await asyncio.sleep(ex.seconds + 2)
        msg = await user.get_messages(ent, ids=mid)
    except RPCError as ex:
        return await status.edit(f"❌ {ex.__class__.__name__}")
    if not msg or not msg.media:
        return await status.edit("❌ no media there")
    ttl = bool(getattr(msg.media, "ttl_seconds", None))
    path = await grab(user, msg, status, ttl, prot)
    if not path:
        return await status.edit("❌ download failed <i>(already opened?)</i>",
                                 parse_mode="html")
    try:
        await status.delete()
    except RPCError:
        pass
    await deliver(path, safe(msg.text), ttl, kind_of(msg), title(msg))

async def do_save(link, reply):
    if not await need_user():
        return await reply("🔐 login first")
    status = await reply("🔎 resolving…")
    ent, mid, err = await resolve(link)
    if not ent:
        return await status.edit(f"❌ {err}")
    prot = bool(getattr(ent, "has_protected_content", False))
    if mid:
        return await save_one(ent, mid, prot, status)
    STATE.clear()
    STATE["link"] = link
    await ask_mode(ent, status)

@bot.on(events.NewMessage(pattern=r"^/save\s+(.+)", incoming=True))
async def cmd_save(e):
    if not allowed(e.sender_id):
        return
    await do_save(e.pattern_match.group(1), e.reply)

@bot.on(events.NewMessage(incoming=True,
                          func=lambda e: e.is_private and not STATE.get("step")
                          and plain_text(e.message)
                          and not e.raw_text.startswith("/")
                          and bool(LINK.search(e.raw_text or ""))))
async def on_link(e):
    if not allowed(e.sender_id):
        return
    await do_save(e.raw_text, e.reply)

# ───────────────────────── clone ─────────────────────────

async def flush_album(buf, prot):
    paths = []
    for m in buf:
        p = await grab(user, m, None, False, prot)
        if p:
            paths.append(p)
    if not paths:
        return 0, len(buf)
    cap = safe(buf[0].text)
    await bot.send_file(owner(), paths,
                        caption=f"{len(paths)} files · {title(buf[0])}")
    for p in paths:
        await mirror(p, cap)
    return len(paths), len(buf) - len(paths)

async def archive(ent, limit, status, prot):
    """limit=None walks the whole channel oldest → newest."""
    done = fail = 0
    buf, gid = [], None
    try:
        async for msg in user.iter_messages(ent, limit=limit, reverse=True):
            if not msg.media:
                continue
            if msg.grouped_id and msg.grouped_id == gid:
                buf.append(msg)
                continue
            if buf:
                d, f = await flush_album(buf, prot)
                done, fail = done + d, fail + f
                buf = []
            if msg.grouped_id:
                buf = [msg]
                gid = msg.grouped_id
            else:
                gid = None
                p = await grab(user, msg, None, False, prot)
                if p:
                    done += 1
                    await bot.send_file(owner(), p,
                                        caption=f"{kind_of(msg)} · {title(msg)}\n\n"
                                                f"{safe(msg.text)}")
                    await mirror(p, safe(msg.text))
                else:
                    fail += 1
            if (done + fail) % 5 == 0:
                f = FRAMES[(done + fail) // 5 % 4]
                try:
                    await status.edit(f"{f} <b>{done}</b> saved · <b>{fail}</b> failed")
                except RPCError:
                    pass
        if buf:
            d, f = await flush_album(buf, prot)
            done, fail = done + d, fail + f
    except FloodWaitError as ex:
        await asyncio.sleep(ex.seconds + 2)
    except RPCError as ex:
        return await status.edit(f"⚠️ stopped — {ex.__class__.__name__} · "
                                 f"<b>{done}</b> saved · <b>{fail}</b> failed",
                                 parse_mode="html")
    await status.edit(f"✅ done — <b>{done}</b> saved · <b>{fail}</b> failed",
                      parse_mode="html")

@bot.on(events.NewMessage(pattern=r"^/clone\s+(\S+)(?:\s+(\d+))?", incoming=True))
async def cmd_clone(e):
    if not allowed(e.sender_id):
        return
    if not await need_user():
        return await e.reply("🔐 login first")
    ent, _, err = await resolve(e.pattern_match.group(1))
    if not ent:
        return await e.reply(f"❌ {err}")
    limit = min(int(e.pattern_match.group(2) or 50), 500)
    prot = bool(getattr(ent, "has_protected_content", False))
    status = await e.reply(f"🗂 fetching <b>{limit}</b> from {title_of(ent)}…",
                           parse_mode="html")
    await archive(ent, limit, status, prot)

# ───────────────────────── .vv userbot ─────────────────────────

async def cmd_vv(e):
    erase = e.raw_text.strip().lower() == ".vvx"
    try:
        await e.delete()
    except RPCError:
        pass
    src = await e.get_reply_message()
    if (not src or not src.media) and e.reply_to_msg_id:
        try:
            src = await user.get_messages(e.chat_id, ids=e.reply_to_msg_id)
        except RPCError:
            src = None
    if not src or not src.media:
        return await user.send_message("me", "⚠️ nothing to grab — reply to a 1x media")

    ttl = bool(getattr(src.media, "ttl_seconds", None))
    note = await user.send_message("me", f"<b>{FRAMES[0]} grabbing</b> "
                                         f"{'1x ' if ttl else ''}{kind_of(src)}",
                                   parse_mode="html")
    path = await grab(user, src, note, ttl, False)
    if not path:
        return await note.edit("❌ failed — <i>already opened?</i>", parse_mode="html")
    await note.delete()
    await user.send_file("me", path,
                         caption=f"<b>{'1x ' if ttl else ''}{kind_of(src)}</b> · "
                                 f"{title(src)}\n<i>{safe(src.text, 600)}</i>",
                         parse_mode="html")
    if erase:
        try:
            await user.delete_messages(e.chat_id, [src.id])
        except RPCError:
            pass

# ───────────────────────── incoming ─────────────────────────

ALBUM = {}

@bot.on(events.NewMessage(incoming=True))
async def on_media(e):
    if not allowed(e.sender_id) or plain_text(e.message):
        return
    ttl = bool(getattr(e.message.media, "ttl_seconds", None))
    gid = e.message.grouped_id
    if not gid:
        note = await e.reply(f"<b>{FRAMES[0]}</b> saving…", parse_mode="html")
        path = await grab(user or bot, e.message, note, ttl, False)
        if not path:
            return await note.edit("❌ failed")
        await note.delete()
        await deliver(path, safe(e.message.text), ttl, kind_of(e.message), "bot")
        return
    ALBUM.setdefault(gid, {"msgs": [], "ttl": ttl})
    ALBUM[gid]["msgs"].append(e.message)
    await asyncio.sleep(1.2)
    bucket = ALBUM.pop(gid, None)
    if not bucket:
        return
    files = []
    for m in bucket["msgs"]:
        p = await grab(user or bot, m, None, bucket["ttl"], False)
        if p:
            files.append(p)
    if files:
        await bot.send_file(owner(), files, caption=f"{len(files)} files · album")
    else:
        await e.reply("❌ failed")

@bot.on(events.NewMessage(incoming=True,
                          func=lambda e: e.is_private and not e.media
                          and not e.raw_text.startswith("/") and bool(STATE.get("step"))))
async def router(e):
    if not allowed(e.sender_id):
        return
    step, text = STATE.get("step"), e.raw_text.strip()

    if text.lower() == "cancel":
        STATE.clear()
        return await e.reply("✖ cancelled")

    if step == "api_id":
        if not text.isdigit():
            return await e.reply("❗️ digits only", buttons=CANCEL_ROW)
        STATE["api_id"] = int(text)
        STATE["step"] = "api_hash"
        return await e.reply("🔐 2/4 — send your <code>api_hash</code>",
                             parse_mode="html", buttons=CANCEL_ROW)

    if step == "api_hash":
        STATE["api_hash"] = text
        STATE["step"] = "phone"
        return await e.reply("📱 3/4 — send the number in international format\n"
                             "<i>e.g. +15551234567</i>", parse_mode="html",
                             buttons=CANCEL_ROW)

    if step == "phone":
        RUNTIME["api_id"] = STATE["api_id"]
        RUNTIME["api_hash"] = STATE["api_hash"]
        cfg_save()
        note = await e.reply(f"<b>{FRAMES[1]}</b> requesting code…",
                             parse_mode="html", buttons=CANCEL_ROW)
        try:
            await build_user("")
            sent = await user.send_code_request(text)
        except (PhoneNumberInvalidError, FloodWaitError, RPCError) as ex:
            STATE["step"] = "phone"
            return await note.edit(f"❌ {ex.__class__.__name__} — send the number again",
                                   buttons=CANCEL_ROW)
        STATE["phone"] = text
        STATE["hash"] = sent.phone_code_hash
        STATE["step"] = "code"
        return await note.edit("🔑 4/4 — send the login code\n"
                               "<i>spaces are fine, e.g. 1 2 3 4 5</i>",
                               parse_mode="html", buttons=CANCEL_ROW)

    if step == "code":
        code = re.sub(r"\D", "", text)
        try:
            await user.sign_in(phone=STATE["phone"], code=code,
                               phone_code_hash=STATE["hash"])
        except SessionPasswordNeededError:
            STATE["step"] = "password"
            return await e.reply("🔒 2FA enabled — send your password",
                                 buttons=CANCEL_ROW)
        except (PhoneCodeInvalidError, PhoneCodeExpiredError):
            return await e.reply("❌ bad or expired code — send it again",
                                 buttons=CANCEL_ROW)
        except RPCError as ex:
            return await e.reply(f"❌ {ex.__class__.__name__}", buttons=CANCEL_ROW)
        return await finish_login(e)

    if step == "password":
        try:
            await user.sign_in(password=text)
        except RPCError as ex:
            return await e.reply(f"❌ {ex.__class__.__name__} — try again",
                                 buttons=CANCEL_ROW)
        return await finish_login(e)

    if step == "storage":
        STATE.clear()
        if text.lower() in ("off", "none", "-"):
            RUNTIME["storage_chat"] = ""
            cfg_save()
            return await e.reply("🗂 cleared")
        ent, _, err = await resolve(text)
        if not ent:
            return await e.reply(f"❌ {err}")
        RUNTIME["storage_chat"] = str(ent.id)
        cfg_save()
        return await e.reply(f"🗂 set to <code>{RUNTIME['storage_chat']}</code>",
                             parse_mode="html")

    if step == "msgid":
        m = re.search(r"(\d+)\s*$", text)
        if not m:
            return await e.reply("❗️ send the message id", buttons=CANCEL_ROW)
        mid = int(m.group(1))
        ent = await current_ent()
        STATE.clear()
        if not ent:
            return await e.reply("⌛️ lost the channel — start again")
        prot = bool(getattr(ent, "has_protected_content", False))
        status = await e.reply("⬇️ fetching…")
        return await save_one(ent, mid, prot, status)

    if step in ("link", "mode"):
        return await do_save(text, e.reply)

# ───────────────────────── main ─────────────────────────

async def main():
    global user
    await bot.connect()
    if not await bot.is_user_authorized():
        await bot.start(bot_token=BOT_TOKEN)
    else:
        me = await bot.get_me()
        if not me.bot:
            await bot.log_out()
            await bot.start(bot_token=BOT_TOKEN)

    if RUNTIME.get("session") and RUNTIME.get("api_id"):
        try:
            await build_user(RUNTIME["session"])
            if not await need_user():
                user = None
                RUNTIME.update(session="", api_id=0, api_hash="")
                cfg_save()
        except Exception:
            user = None
    await bot.run_until_disconnected()

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
