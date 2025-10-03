# backend/main.py — WhiskerVetCare (service-account aligned)

from fastapi import FastAPI, Request, Query
from fastapi.responses import JSONResponse, PlainTextResponse, StreamingResponse
from fastapi.middleware.cors import CORSMiddleware
from openai import OpenAI
from dotenv import load_dotenv
import logging, logging.config, os
import os, json, asyncio, httpx, redis
from fastapi.responses import PlainTextResponse, HTMLResponse, StreamingResponse, RedirectResponse
from fastapi import FastAPI, Response
# if you already have: from fastapi.responses import JSONResponse, keep it too



# ✅ Calendar + Tara logic (service-account mode inside calendar_parser)
from calendar_parser import router as calendar_router, process_with_tara
from redis_client import redis_client

load_dotenv()
client = OpenAI(api_key=os.getenv("OPENAI_API_KEY"))

ALLOWED_ORIGINS = [
    "http://localhost:4000",
    "http://127.0.0.1:4000",
    "http://localhost:3000",
    # add prod origins when needed:
    # "https://whiskervetcare.com",
    # "https://www.whiskervetcare.com",
]
app = FastAPI()
# ✅ CORS for Whisker VetCare + local dev
app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=False,   # keep False unless you use cookies/auth
    allow_methods=["*"],
    allow_headers=["*"],
)

VERIFY_TOKEN = os.getenv("META_VERIFY_TOKEN")
PHONE_NUMBER_ID = os.getenv("META_PHONE_NUMBER_ID")
ACCESS_TOKEN = os.getenv("META_WA_ACCESS_TOKEN")

# # ✅ CORS for Whisker VetCare + local dev
# app.add_middleware(
    # CORSMiddleware,
    # allow_origins=[
        # # dev
        # "http://localhost:4000",
        # "http://127.0.0.1:4000",
        # "https://localhost:4000",       # only if you run https locally
        # "https://127.0.0.1:4000",
        # # prod
        # "https://whiskervetcare.com",
        # "https://www.whiskervetcare.com",
    # ],
    # allow_credentials=False,  # set True only if you actually use cookies
    # allow_methods=["*"],
    # allow_headers=["*"],
# )




LOG_DIR = os.path.join(os.getcwd(), "logs")
os.makedirs(LOG_DIR, exist_ok=True)

logging.config.dictConfig({
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "std": {"format": "%(asctime)s [%(levelname)s] %(name)s: %(message)s"}
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "std",
            "level": "DEBUG",
        },
        "file": {
            "class": "logging.handlers.RotatingFileHandler",
            "filename": os.path.join(LOG_DIR, "app.log"),
            "maxBytes": 2_000_000,
            "backupCount": 5,
            "encoding": "utf-8",
            "formatter": "std",
            "level": "DEBUG",
        },
    },
    "loggers": {
        # your route/module logger
        "calendar": {"handlers": ["console", "file"], "level": "DEBUG", "propagate": False},
        # uvicorn logs too (helpful to see requests & tracebacks)
        "uvicorn.error": {"handlers": ["console", "file"], "level": "INFO", "propagate": False},
        "uvicorn.access": {"handlers": ["console", "file"], "level": "INFO", "propagate": False},
    },
    "root": {"handlers": ["console", "file"], "level": "WARNING"},
})

app = FastAPI(title="Whisker VetCare API")
@app.middleware("http")
async def _ensure_cors(request: Request, call_next):
    resp = await call_next(request)
    origin = request.headers.get("Origin")
    if origin and (origin in ALLOWED_ORIGINS):
        resp.headers["Access-Control-Allow-Origin"] = origin
        resp.headers.setdefault("Access-Control-Allow-Methods", "GET,POST,PUT,DELETE,OPTIONS")
        # reflect requested headers if present
        acrh = request.headers.get("Access-Control-Request-Headers")
        resp.headers.setdefault("Access-Control-Allow-Headers", acrh or "*")
        resp.headers["Vary"] = "Origin"
    return resp

# Handle preflight explicitly (helps some proxies)
@app.options("/{path:path}")
def options_handler():
    return Response(status_code=204)
# @app.get("/debug/cors")
# def debug(request: Request):
    # return {
        # "origin_header_seen": request.headers.get("Origin"),
        # "host": request.headers.get("Host"),
        # "path": str(request.url),
    # }
@app.get("/")
def root():
    return {"ok": True, "app": "Whisker VetCare API", "docs": "/docs", "redoc": "/redoc"}

# Optional: avoid favicon 404 noise
@app.get("/favicon.ico")
def favicon():
    return Response(status_code=204)

# your API
app.include_router(calendar_router, prefix="/api")

@app.get("/routes")
def list_routes():
    return [route.path for route in app.routes]

@app.get("/redis/version")
def redis_version():
    return {"redis-py version": redis.__version__}

@app.get("/redis/type")
async def redis_type_check():
    try:
        return {"type": str(type(redis_client)), "repr": repr(redis_client)}
    except Exception as e:
        return {"error": "Failed to inspect redis client", "details": str(e)}

@app.get("/redis/test")
async def redis_test():
    try:
        await redis_client.set("hello", "world", ex=10)
        value = await redis_client.get("hello")
        return {"status": "✅ connected", "value": value}
    except Exception as e:
        return {"status": "❌ failed", "error": str(e)}
@app.get("/healthz")
def healthz():
    return {"status": "ok"}
# ✅ Mount the calendar routes (already SA-aware)
app.include_router(calendar_router)

# --- Appointments stored by your flows (Redis helper endpoints) ---

@app.get("/redis/appointments")
async def get_appointments(email: str = None, phone: str = None):
    if not email and not phone:
        return {"error": "Please provide an email or phone number."}

    key = f"appointments:{email.lower()}" if email else f"appointments:{phone}"
    items = await redis_client.lrange(key, 0, -1)
    if not items:
        return {"message": f"No appointments found for {email or phone}."}

    out = []
    for item in items:
        try:
            s = item.decode() if isinstance(item, (bytes, bytearray)) else item
            out.append(json.loads(s))
        except Exception:
            continue
    return {"appointments": out}

@app.get("/redis/debug/keys")
async def list_redis_keys(pattern: str = "*"):
    keys = await redis_client.keys(pattern)
    return {"keys": keys}

@app.get("/redis/debug/get")
async def get_redis_key(key: str):
    data = await redis_client.get(key)
    if isinstance(data, (bytes, bytearray)):
        try:
            data = data.decode()
        except Exception:
            pass
    return {"key": key, "value": data}

# -----------------------
# ✅ Website chat endpoints
# -----------------------

@app.post("/chat")
async def chat(request: Request):
    print("💬 /chat endpoint hit")

    data = await request.json()
    message = (data.get("message") or "").strip()
    session_id = data.get("session_id") or data.get("user_id") or "site"

    if not message:
        return JSONResponse(content={"reply": "⚠️ Please enter a message."})

    try:
        # Prefer GPT-3.5-turbo for this endpoint, but don't break if your function
        # doesn't accept a model override. We try kwargs first, then fallback.
        try:
            final_text = await process_with_tara(
                message,
                session_id,
                model_override="gpt-3.5-turbo"  # adjust if your function expects a different kwarg
            )
        except TypeError:
            # If process_with_tara doesn't accept model_override, just call it plainly.
            final_text = await process_with_tara(message, session_id)

        # Return the same shape your frontend expects
        return JSONResponse(content={"reply": final_text})

    except Exception as e:
        # Mirror your existing error style so the frontend logic stays unchanged
        print("❌ Chat Error:", str(e))
        return JSONResponse(status_code=500, content={"error": str(e)})

# Streaming endpoint (reuses process_with_tara output, streamed char-by-char)
@app.post("/chat/stream")
async def chat_stream(request: Request):
    data = await request.json()
    user_msg = data.get("message", "")
    session_id = data.get("session_id") or data.get("user_id") or "site"

    async def token_generator():
        try:
            final_text = await process_with_tara(user_msg, session_id)
        except Exception as e:
            final_text = f"Sorry, something went wrong: {e}"
        for ch in final_text:
            yield ch
            await asyncio.sleep(0.005)

    return StreamingResponse(token_generator(), media_type="text/plain")

# -----------------------
# ✅ WhatsApp webhooks
# -----------------------

@app.get("/whatsapp/webhook")
async def verify_webhook(
    hub_mode: str = Query(None, alias="hub.mode"),
    hub_verify_token: str = Query(None, alias="hub.verify_token"),
    hub_challenge: str = Query(None, alias="hub.challenge"),
):
    print("🔍 Webhook verification hit!")
    print("💡 VERIFY_TOKEN from .env:", VERIFY_TOKEN)
    print("📩 hub_verify_token from Meta:", hub_verify_token)
    if hub_mode == "subscribe" and hub_verify_token == VERIFY_TOKEN:
        return PlainTextResponse(hub_challenge)
    return PlainTextResponse("Verification failed", status_code=403)

@app.post("/whatsapp/webhook")
async def receive_whatsapp_message(request: Request):
    try:
        data = await request.json()
        print("📥 Incoming webhook payload:", json.dumps(data, indent=2))

        entry = (data.get("entry") or [{}])[0]
        changes = (entry.get("changes") or [{}])[0]
        value = changes.get("value", {})

        if "messages" not in value or "contacts" not in value:
            print("ℹ️ Skipping non-message event.")
            return JSONResponse(content={"status": "ignored"})

        wa_id = value["contacts"][0]["wa_id"]
        message = value["messages"][0]["text"]["body"]

        # Reuse Tara flow
        reply = await process_with_tara(message, wa_id)
        print(f"🤖 Tara reply: {reply}")

        # Send via Meta
        url = f"https://graph.facebook.com/v17.0/{PHONE_NUMBER_ID}/messages"
        headers = {
            "Authorization": f"Bearer {ACCESS_TOKEN}",
            "Content-Type": "application/json",
        }
        payload = {
            "messaging_product": "whatsapp",
            "to": wa_id,
            "type": "text",
            "text": {"body": reply},
        }

        async with httpx.AsyncClient() as http:
            res = await http.post(url, headers=headers, json=payload)
            print(f"📤 Meta API response: {res.status_code}")
            print(await res.aread())

        return JSONResponse(content={"status": "sent"})

    except Exception as e:
        print("❌ Error in WhatsApp webhook:", str(e))
        return JSONResponse(status_code=500, content={"error": str(e)})
