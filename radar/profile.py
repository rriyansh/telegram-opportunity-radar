"""Publish original branding to an explicitly selected Telegram bot."""
from __future__ import annotations

import argparse
from io import BytesIO
import json

from .bot import ApiError, Telegram, resolve_token


NAME = "QR & Video Toolbox"
ABOUT = "Make QR codes, send public X or Reddit MP4s, and open social profile links."
DESCRIPTION = (
    "Make a QR code from text or a link, send a public direct MP4 from X or Reddit, "
    "or open profile links by username. Try /qr, /video, or /profile. "
    "Available in English, हिन्दी and Hinglish. No private stories or login credentials."
)
COMMANDS = (
    ("start", "Open QR & Video Toolbox"),
    ("qr", "Make a QR code from text or a link"),
    ("video", "Send an authorized public X or Reddit MP4"),
    ("profile", "Get public social profile links by username"),
    ("tools", "Open the media tools"),
    ("lang", "Select English, Hindi or Hinglish"),
    ("radar", "Browse curated opportunities"),
    ("saved", "View saved opportunities"),
    ("help", "Show all commands"),
)


def avatar_png() -> bytes:
    """Original violet toolbox mark with a bold white handle and latch."""
    import png

    def rounded(x, y, left, top, right, bottom, radius):
        if not left <= x <= right or not top <= y <= bottom:
            return False
        a = min(max(x, left + radius), right - radius)
        b = min(max(y, top + radius), bottom - radius)
        return (a - x) ** 2 + (b - y) ** 2 <= radius ** 2

    def rows():
        for y in range(512):
            row = []
            for x in range(512):
                k = (x + y) / 1022
                rgb = (int(42 + k * 34), int(31 + k * 16), int(97 + k * 68))
                if rounded(x, y, 183, 122, 329, 220, 32) and not rounded(x, y, 211, 149, 301, 221, 12):
                    rgb = (255, 255, 255)
                if rounded(x, y, 110, 181, 402, 374, 42):
                    rgb = (255, 255, 255) if y < 255 else (228, 221, 255)
                if 110 <= x <= 402 and 255 <= y <= 265 and rounded(x, y, 110, 181, 402, 374, 42):
                    rgb = (100, 73, 179)
                if rounded(x, y, 225, 242, 287, 295, 13):
                    rgb = (80, 52, 159)
                row.extend(rgb)
            yield row

    b = BytesIO()
    png.Writer(512, 512, greyscale=False).write(b, rows())
    return b.getvalue()


def publish(api: Telegram, expected: str) -> str:
    account = api.call("getMe")
    username = account.get("username") if isinstance(account, dict) else None
    if not isinstance(username, str) or not username.strip():
        raise ValueError("Telegram did not return the bot username; no profile fields were changed.")
    if username.casefold() != expected.removeprefix("@").casefold():
        raise ValueError("Token is for a different bot; no profile fields were changed.")
    picture = avatar_png()
    for method, params in (
        ("setMyName", {"name": NAME}),
        ("setMyShortDescription", {"short_description": ABOUT}),
        ("setMyDescription", {"description": DESCRIPTION}),
        ("setMyCommands", {"commands": [{"command": k, "description": v} for k, v in COMMANDS]}),
    ):
        if api.call(method, **params) is not True:
            raise ValueError(f"Telegram did not confirm {method}; earlier steps may already be saved.")
    if api.upload_png("setMyProfilePhoto", "avatar", "toolbox.png", picture,
                      {"photo": json.dumps({"type":"static", "photo":"attach://avatar"})}) is not True:
        raise ValueError("Telegram did not confirm the profile photo; text fields may already be saved.")
    for method, key, value in (("getMyName", "name", NAME),
                               ("getMyShortDescription", "short_description", ABOUT),
                               ("getMyDescription", "description", DESCRIPTION)):
        saved = api.call(method)
        if not isinstance(saved, dict) or saved.get(key) != value:
            raise ValueError(f"Telegram did not return the saved field from {method}.")
    if api.call("getMyCommands") != [{"command": k, "description": v} for k, v in COMMANDS]:
        raise ValueError("Telegram did not return the saved command list.")
    return username


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--expect", required=True, help="Expected bot username. Refuses writes on mismatch.")
    args = parser.parse_args()
    try:
        bot = publish(Telegram(resolve_token(force_prompt=True)), args.expect)
    except (ApiError, ValueError, ImportError) as error:
        parser.exit(1, f"Profile not fully verified: {error}\n")
    print(f"Profile published for @{bot}. Name, descriptions and commands verified; photo accepted.")


if __name__ == "__main__":
    main()
