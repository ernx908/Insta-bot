import os
import json
import time
import asyncio
import re
from datetime import datetime, timedelta
from threading import Thread
from fastapi import FastAPI, Request, Form
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from instagrapi import Client
from instagrapi.exceptions import LoginRequired

app = FastAPI()
templates = Jinja2Templates(directory="templates")

# ==========================================
# GLOBAL STATE & STORAGE (Render ki memory mein)
# ==========================================
BOT_STATE = {
    "running": False,
    "session_id": "",
    "group_id": "",
    "admins": [],
    "client": None,
    "last_welcome": {}, # {user_id: timestamp}
    "total_messages": 0,
    "active_users": set(),
    "joined_members": set(),
    "bad_target": None,
    "bad_word": "",
    "last_reset_date": datetime.now().date(),
}

# ==========================================
# BOT ENGINE (Background Thread)
# ==========================================
def bot_engine():
    cl = Client()
    try:
        # Session ID se login
        cl.login_by_sessionid(BOT_STATE["session_id"])
        BOT_STATE["client"] = cl
        print("[+] Bot Logged In via Session ID")
    except Exception as e:
        print(f"[-] Login Failed: {e}")
        BOT_STATE["running"] = False
        return

    group_id = BOT_STATE["group_id"]
    admins = BOT_STATE["admins"]

    while BOT_STATE["running"]:
        try:
            # Date reset for /total
            if datetime.now().date() != BOT_STATE["last_reset_date"]:
                BOT_STATE["total_messages"] = 0
                BOT_STATE["active_users"] = set()
                BOT_STATE["last_reset_date"] = datetime.now().date()

            # Check messages (Polling every 5s)
            messages = cl.direct_messages(group_id, amount=10)
            
            for msg in reversed(messages):
                if msg.user_id == cl.user_id:
                    continue # Apna hi message ignore karo

                user_id = str(msg.user_id)
                username = msg.user.username
                text = msg.text.strip()
                now = datetime.now()

                # Stats Update
                BOT_STATE["total_messages"] += 1
                BOT_STATE["active_users"].add(username)
                BOT_STATE["joined_members"].add(username)

                # --- NEW MEMBER DETECT ---
                if msg.item_type == "action_log" and msg.action_log and msg.action_log.action_type == "add_user":
                    for added_user in msg.action_log.users:
                        cl.direct_send(f"welcome to our gc @{added_user.username}", thread_ids=[group_id])
                    continue

                # --- ADMIN COMMANDS ---
                if username in admins:
                    if text.startswith("/spam "):
                        spam_msg = text.replace("/spam ", "")
                        for _ in range(15):
                            cl.direct_send(spam_msg, thread_ids=[group_id])
                            time.sleep(1)
                        continue
                    
                    elif text.startswith("/song "):
                        # Instagram GC mein direct music search nahi hota, so fake link bhejenge
                        song_name = text.replace("/song ", "")
                        cl.direct_send(f"Searching for song: {song_name}...", thread_ids=[group_id])
                        time.sleep(2)
                        cl.direct_send(f"https://open.spotify.com/search/{song_name.replace(' ', '%20')} (Found on Spotify)", thread_ids=[group_id])
                        continue

                    elif text.startswith("/bad @"):
                        parts = text.split(" ")
                        if len(parts) >= 3:
                            target = parts[1].replace("@", "")
                            word = " ".join(parts[2:])
                            BOT_STATE["bad_target"] = target
                            BOT_STATE["bad_word"] = word
                            cl.direct_send(f"Target set: @{target} will be called '{word}'", thread_ids=[group_id])
                        continue

                    elif text == "/stop":
                        BOT_STATE["bad_target"] = None
                        cl.direct_send("Stopped bad word spamming.", thread_ids=[group_id])
                        continue

                    elif text == "/menu":
                        menu = (
                            "🤖 **BOT COMMANDS** 🤖\n"
                            "/spam [msg] - Spam 15 times\n"
                            "/song [name] - Find song\n"
                            "/bad @user [word] - Set bad word\n"
                            "/stop - Stop bad word\n"
                            "/total - Today's stats\n"
                        )
                        cl.direct_send(menu, thread_ids=[group_id])
                        continue

                    elif text == "/total":
                        total_msg = (
                            f"📊 **TODAY'S STATS** 📊\n"
                            f"Total Messages: {BOT_STATE['total_messages']}\n"
                            f"Active Members: {len(BOT_STATE['active_users'])}\n"
                            f"Total Joined: {len(BOT_STATE['joined_members'])}"
                        )
                        cl.direct_send(total_msg, thread_ids=[group_id])
                        continue

                # --- BAD WORD SYSTEM ---
                if BOT_STATE["bad_target"] and BOT_STATE["bad_target"] in text:
                    cl.direct_send(f"@{BOT_STATE['bad_target']} {BOT_STATE['bad_word']}", thread_ids=[group_id])
                    continue

                # --- 12 HOUR WELCOME BACK SYSTEM ---
                last_seen = BOT_STATE["last_welcome"].get(user_id)
                if not last_seen or (now - last_seen).total_seconds() > 12 * 3600:
                    reply = f"Welcome back to our gc @{username} how are you? 🎈"
                    cl.direct_send(reply, thread_ids=[group_id])
                    BOT_STATE["last_welcome"][user_id] = now

        except Exception as e:
            print(f"[!] Loop Error: {e}")
        
        time.sleep(5) # Polling interval

# ==========================================
# WEB DASHBOARD (Routes)
# ==========================================
@app.get("/", response_class=HTMLResponse)
async def index(request: Request):
    return templates.TemplateResponse("index.html", {
        "request": request,
        "running": BOT_STATE["running"],
        "group": BOT_STATE["group_id"],
        "admins": ", ".join(BOT_STATE["admins"])
    })

@app.post("/start")
async def start_bot(
    session_id: str = Form(...),
    group_id: str = Form(...),
    admins: str = Form(...)
):
    admin_list = [a.strip().replace("@", "") for a in admins.split(",")][:5] # Max 5 admins
    
    BOT_STATE["session_id"] = session_id.strip()
    BOT_STATE["group_id"] = group_id.strip()
    BOT_STATE["admins"] = admin_list
    BOT_STATE["running"] = True

    # Start bot in background
    Thread(target=bot_engine, daemon=True).start()
    return RedirectResponse(url="/", status_code=303)

@app.post("/stop")
async def stop_bot():
    BOT_STATE["running"] = False
    return RedirectResponse(url="/", status_code=303)

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)