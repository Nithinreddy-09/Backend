import os
import redis.asyncio as redis
from dotenv import load_dotenv

# Load .env file
load_dotenv()

url = os.getenv("REDIS_URL")
print(f"🔍 Redis URL: {url!r}")  # Debug

if not url:
    raise ValueError("REDIS_URL is not set or empty")

redis_client = redis.from_url(
    url,
    decode_responses=True
)
