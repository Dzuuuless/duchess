import hashlib
import hmac
import json
from urllib.parse import parse_qsl
from typing import Any, Dict, Optional

from fastapi import Header, HTTPException, status
from app.core.config import settings


def validate_init_data(init_data: str, bot_token: str) -> Dict[str, Any]:
    """Validate Telegram Mini App initData using HMAC-SHA256.

    See Telegram docs: https://core.telegram.org/bots/webapps#validating-data-received-via-the-mini-app
    """
    if not init_data:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing initData")

    parsed = dict(parse_qsl(init_data, keep_blank_values=True))
    received_hash = parsed.pop("hash", None)
    if not received_hash:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing hash")

    data_check_string = "\n".join(f"{k}={v}" for k, v in sorted(parsed.items()))
    secret_key = hmac.new(b"WebAppData", bot_token.encode("utf-8"), hashlib.sha256).digest()
    calculated_hash = hmac.new(secret_key, data_check_string.encode("utf-8"), hashlib.sha256).hexdigest()

    if not hmac.compare_digest(calculated_hash, received_hash):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid initData hash")

    # Parse user JSON if present
    user_raw = parsed.get("user")
    user = json.loads(user_raw) if user_raw else None
    parsed["user"] = user
    return parsed


async def get_telegram_user(x_telegram_init_data: Optional[str] = Header(default=None)) -> Dict[str, Any]:
    data = validate_init_data(x_telegram_init_data or "", settings.bot_token)
    user = data.get("user")
    if not user or "id" not in user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="No Telegram user in initData")
    return user
