"""Register this app's Telegram webhook after the site is deployed."""
import json
import os
import sys
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError


def main():
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    site_url = os.getenv("SITE_URL", "").strip().rstrip("/")
    secret = os.getenv("TELEGRAM_WEBHOOK_SECRET", "").strip()
    if not token or not site_url or not secret:
        print("Set TELEGRAM_BOT_TOKEN, SITE_URL and TELEGRAM_WEBHOOK_SECRET first.")
        return 2
    payload = {
        "url": site_url + "/telegram/webhook",
        "secret_token": secret,
        "allowed_updates": ["message"],
        "drop_pending_updates": True,
    }
    request = Request(
        f"https://api.telegram.org/bot{token}/setWebhook",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urlopen(request, timeout=20) as response:
            result = json.loads(response.read().decode("utf-8"))
        if result.get("ok"):
            print("Telegram webhook registered successfully:", payload["url"])
            return 0
        print("Telegram returned an error:", result.get("description", "unknown error"))
        return 1
    except (HTTPError, URLError, TimeoutError, ValueError) as exc:
        print("Could not register webhook:", exc)
        return 1


if __name__ == "__main__":
    sys.exit(main())
