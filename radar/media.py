"""Private-chat utilities. The bot never fetches user-supplied URLs itself."""
from html import escape
from io import BytesIO
import re
from urllib.parse import urlsplit, urlunsplit


MESSAGES = {
    "headline": (
        "QR & Video Toolbox\n\nChoose a tool below, paste a public X or Reddit MP4 link, or send @username.\n\nFor your opportunity list, use /radar.",
        "QR और वीडियो टूलबॉक्स\n\nनीचे टूल चुनो, X या Reddit का public MP4 लिंक पेस्ट करो, या @username भेजो।\n\nखुले अवसर देखने के लिए /radar।",
        "QR & Video Toolbox\n\nNeeche tool chuno, X ya Reddit ka public MP4 link paste karo, ya @username bhejo.\n\nCurrent listings dekho: /radar.",
    ),
    "label_qr": ("Make a QR code", "QR बनाओ", "QR banao"),
    "label_video": ("Send a video", "वीडियो भेजो", "Video bhejo"),
    "label_profile": ("Find profile links", "प्रोफ़ाइल लिंक", "Profile links"),
    "prompt_qr": ("Reply here with the text or link you want in your QR code.",
                  "QR के लिए इसी मैसेज के जवाब में टेक्स्ट या लिंक भेजो।",
                  "QR ke liye isi message ko text ya link se reply karo."),
    "prompt_video": ("Reply here with a public direct X or Reddit MP4 link you have permission to save.",
                     "इसी मैसेज के जवाब में X या Reddit का public direct MP4 लिंक भेजो जिसे सेव करने की अनुमति हो।",
                     "Isi message ko authorized X ya Reddit public direct MP4 link se reply karo."),
    "prompt_profile": ("Reply here with a public username, with or without @.",
                       "इसी मैसेज के जवाब में public username भेजो। @ लगाना ज़रूरी नहीं।",
                       "Isi message ko public username se reply karo. @ optional hai."),

    "tools": (
        "Media tools\n/qr <text or URL> — Generate a QR image\n/video <public direct MP4 URL> — Send an authorized video\n/profile <username> — Open possible public profiles",
        "मीडिया टूल्स\n/qr <टेक्स्ट या लिंक> — QR बनाओ\n/video <public direct MP4> — अनुमति वाला वीडियो लो\n/profile <username> — सार्वजनिक प्रोफ़ाइल लिंक",
        "Media tools\n/qr <text ya link> — QR banao\n/video <public direct MP4> — Authorized video lo\n/profile <username> — Public profile links kholo",
    ),
    "qr_usage": ("Use /qr followed by up to 1,000 UTF-8 bytes of text or a link.",
                 "/qr के बाद टेक्स्ट या लिंक डालो (अधिकतम 1,000 UTF-8 बाइट)।",
                 "/qr ke baad text ya link daalo (max 1,000 UTF-8 bytes)."),
    "qr_unavailable": ("QR support isn't installed. Ask the operator to install requirements-media.txt.",
                       "QR support अभी install नहीं है। Operator को requirements-media.txt install करना होगा।",
                       "QR support install nahi hai. Operator ko requirements-media.txt install karna hoga."),
    "video_usage": ("Send /video followed by a public direct MP4 link from X or Reddit. Post pages, private videos and stories aren't supported. Use only videos you're allowed to download.",
                    "/video के बाद X या Reddit का public direct MP4 लिंक डालो। Post pages, private videos और stories supported नहीं हैं।",
                    "/video ke baad X ya Reddit ka public direct MP4 link daalo. Post pages, private videos aur stories supported nahi hain."),
    "video_page": ("That's a post page, not a video file. Send the public direct MP4 link, or use /qr with this URL.",
                   "ये post का पेज है, MP4 फ़ाइल नहीं। Public direct MP4 लिंक भेजो या इस लिंक के लिए /qr इस्तेमाल करो।",
                   "Yeh post page hai, MP4 file nahi. Public direct MP4 link bhejo ya is link ke liye /qr use karo."),
    "video_provider": ("This site isn't supported for video. Send a public direct MP4 from X or Reddit. For this link, you can use /qr.",
                       "इस साइट से वीडियो supported नहीं है। X या Reddit का public direct MP4 भेजो। इस लिंक के लिए /qr इस्तेमाल कर सकते हो।",
                       "Yeh site video ke liye supported nahi hai. X ya Reddit ka public direct MP4 bhejo; is link ke liye /qr use karo."),
    "video_refused": ("Telegram couldn't fetch this MP4. The link may be expired, inaccessible or too large.",
                      "Telegram MP4 नहीं ला पाया। लिंक expire हो सकता है, या file बड़ी या inaccessible हो सकती है।",
                      "Telegram MP4 nahi la paaya. Link expired, inaccessible ya file badi ho sakti hai."),
    "profile_usage": ("Use /profile followed by a username: 1–30 letters, numbers, dots, hyphens or underscores.",
                      "/profile के बाद 1–30 अक्षरों वाला username डालो: A–Z, 0–9, dot, hyphen या underscore।",
                      "/profile ke baad 1–30 characters ka username daalo: A–Z, 0–9, dot, hyphen ya underscore."),
    "profiles": ("Possible public profile links. Account existence and identity aren't verified.",
                 "संभावित public profile links। Account और पहचान verify नहीं किए गए हैं।",
                 "Possible public links. Account aur identity verify nahi ki gayi hai."),
}
X_MP4 = re.compile(r"/(?:ext_tw_video|amplify_video|tweet_video)/[A-Za-z0-9_/-]+\.mp4", re.ASCII)
REDDIT_MP4 = re.compile(r"/[A-Za-z0-9]+/DASH_[0-9]+\.mp4", re.ASCII)


class MediaError(ValueError):
    pass


def media_text(locale: str, key: str) -> str:
    return MESSAGES[key][{"hi": 1, "hinglish": 2}.get(locale, 0)]


def qr_png(text: str) -> bytes:
    if not text or len(text.encode("utf-8")) > 1000:
        raise MediaError("qr_usage")
    try:
        import qrcode
        import png
    except ImportError:
        raise MediaError("qr_unavailable") from None
    qr = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_Q, border=4)
    qr.add_data(text)
    qr.make()
    matrix = qr.get_matrix()
    scale = 8 if len(matrix) <= 80 else 5
    size = len(matrix) * scale

    def pixels():
        # Both stops are dark on white; keep every finder pattern and the full quiet zone.
        for y, row in enumerate(matrix):
            scanline = []
            for x, active in enumerate(row):
                i = (x + y) / (2 * (len(matrix) - 1))
                color = (int(55 - 28 * i), int(26 + 32 * i), int(105 + 26 * i)) if active else (255, 255, 255)
                scanline.extend(color * scale)
            for _ in range(scale):
                yield scanline

    buffer = BytesIO()
    png.Writer(size, size, greyscale=False).write(buffer, pixels())
    return buffer.getvalue()


def video_url(raw: str) -> str:
    # Exact provider hosts and direct asset paths only; no credentials, ports,
    # encoded paths or URL redirects issued by the bot.
    if not raw or len(raw) > 2048 or not raw.isascii() or any(ord(c) <= 32 or ord(c) == 127 for c in raw):
        raise MediaError("video_usage")
    try:
        url = urlsplit(raw)
    except ValueError:
        raise MediaError("video_usage") from None
    hosts = {"video.twimg.com": X_MP4, "v.redd.it": REDDIT_MP4}
    rule = hosts.get(url.netloc.lower())
    if url.scheme != "https" or url.fragment or not url.netloc or url.username is not None:
        raise MediaError("video_usage")
    if url.netloc.lower() in {"x.com", "www.x.com", "twitter.com", "www.twitter.com",
                             "reddit.com", "www.reddit.com", "old.reddit.com", "redd.it"}:
        raise MediaError("video_page")
    if not rule:
        raise MediaError("video_provider")
    if not rule.fullmatch(url.path):
        raise MediaError("video_usage")
    # Keep standard X CDN tag parameters, but never accept signed/private asset credentials.
    if url.query and (url.netloc.lower() != "video.twimg.com" or not re.fullmatch(r"tag=[0-9]{1,5}", url.query)):
        raise MediaError("video_usage")
    return urlunsplit(("https", url.netloc.lower(), url.path, url.query, ""))


def profile_links(raw: str) -> list[tuple[str, str]]:
    name = raw.removeprefix("@")
    if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,29}", name):
        raise MediaError("profile_usage")
    links = []
    if re.fullmatch(r"[A-Za-z0-9_]{1,15}", name):
        links.append(("X", f"https://x.com/{name}"))
    if re.fullmatch(r"[A-Za-z0-9_-]{3,20}", name):
        links.append(("Reddit", f"https://www.reddit.com/user/{name}/"))
    if re.fullmatch(r"[A-Za-z0-9_.]{1,30}", name):
        links.append(("Instagram", f"https://www.instagram.com/{name}/"))
    if not links:
        raise MediaError("profile_usage")
    return links


def menu(locale: str) -> dict:
    return {
        "text": "<b>" + escape(media_text(locale, "headline").split("\n", 1)[0]) + "</b>" +
                escape("\n" + media_text(locale, "headline").split("\n", 1)[1]),
        "parse_mode": "HTML",
        "reply_markup": {"inline_keyboard": [
            [{"text": media_text(locale, "label_" + tool), "callback_data": "home:" + tool}]
            for tool in ("video", "qr", "profile")
        ]},
    }


def menu_action(prompt: str) -> str | None:
    return next((tool for tool in ("video", "qr", "profile")
                 if prompt in MESSAGES["prompt_" + tool]), None)
