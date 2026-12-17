"""Display strings for English, Hindi and Hinglish. Listings remain source-authored."""
LANGUAGES = ("en", "hi", "hinglish")
LANGUAGE_NAMES = {"en": "English", "hi": "हिन्दी", "hinglish": "Hinglish"}
STRINGS = {
    "en": {
        "new": "Ready to review", "reviewed": "Details viewed", "saved": "Saved", "skipped": "Skipped",
        "review": "Review", "decide": "Decide", "follow": "Follow up",
        "details": "Details", "save": "Save", "skip": "Skip", "source": "Official source",
        "demo_title": "Sample internship card", "demo_body": "Demo only. No live internship or application link.",
        "deadline": "Deadline", "unknown": "Not verified", "expired": "expired",
        "empty": "No current listings in the catalog. Try /demo.",
        "radar_page_usage": "Use /radar or /radar 2 to select a page.",
        "radar_page_missing": "No such page. Choose a page from 1 to {total} with /radar <page>.",
        "radar_page_status": "Current listings: page {page} of {total}. Use /radar <page> to switch pages.",
        "private": "Open the bot privately to view your saved list or change language.",
        "empty_saved": "No saved opportunities yet.",
        "saved_page_usage": "Use /saved or /saved 2 to select a bookmark page.",
        "saved_page_missing": "No such bookmark page. Choose a page from 1 to {total} with /saved <page>.",
        "saved_page_status": "Saved bookmarks: page {page} of {total}. Use /saved <page> to switch pages.",
        "choose": "Choose your language",
        "changed": "Language saved: {language}. New replies will use it.",
        "usage": "Use /lang en, /lang hi, or /lang hinglish.",
        "unavailable": "This card is unavailable or belongs to another user.",
        "retry": "Could not update. Tap again to retry.",
        "help": "Opportunity Radar\n/radar – Browse current listings\n/demo – Try a message card\n/widget – Open an interactive flowchart\n/saved – View your saved list\n/lang – Change language\n/tools – QR, video & public profiles",
    },
    "hi": {
        "new": "समीक्षा के लिए तैयार", "reviewed": "विवरण देख लिया", "saved": "सेव हो गया", "skipped": "छोड़ दिया",
        "review": "जाँचें", "decide": "निर्णय लें", "follow": "अगला कदम",
        "details": "विवरण", "save": "सेव करें", "skip": "छोड़ें", "source": "आधिकारिक लिंक",
        "demo_title": "इंटर्नशिप का नमूना", "demo_body": "सिर्फ़ डेमो। यह असली इंटर्नशिप या आवेदन लिंक नहीं है।",
        "deadline": "अंतिम तारीख", "unknown": "पुष्टि नहीं हुई", "expired": "समय समाप्त",
        "empty": "फ़िलहाल कोई खुली लिस्टिंग नहीं है। /demo आज़माएँ।",
        "radar_page_usage": "पहले पेज के लिए /radar या दूसरे के लिए /radar 2 भेजें।",
        "radar_page_missing": "यह पेज नहीं है। /radar के बाद 1 से {total} तक कोई पेज नंबर भेजें।",
        "radar_page_status": "खुले अवसर: पेज {page} / {total}। दूसरा पेज देखने के लिए /radar के बाद उसका नंबर भेजें।",
        "private": "सेव की गई सूची देखने या भाषा बदलने के लिए बॉट की निजी चैट खोलें।",
        "empty_saved": "अभी कोई अवसर सेव नहीं है।",
        "saved_page_usage": "पहले पेज के लिए /saved या दूसरे के लिए /saved 2 भेजें।",
        "saved_page_missing": "यह बुकमार्क पेज नहीं है। /saved के बाद 1 से {total} तक कोई पेज नंबर भेजें।",
        "saved_page_status": "सेव किए अवसर: पेज {page} / {total}। दूसरा पेज देखने के लिए /saved के बाद उसका नंबर भेजें।",
        "choose": "अपनी भाषा चुनें",
        "changed": "भाषा सेट हो गई: {language}। नए जवाब इसी भाषा में आएँगे।",
        "usage": "/lang en, /lang hi या /lang hinglish लिखें।",
        "unavailable": "यह कार्ड उपलब्ध नहीं है या किसी और का है।",
        "retry": "अपडेट नहीं हुआ। फिर से दबाएँ।",
        "help": "Opportunity Radar\n/radar – खुले अवसर देखें\n/demo – मैसेज का नमूना\n/widget – इंटरैक्टिव फ़्लोचार्ट\n/saved – सेव किए अवसर\n/lang – भाषा बदलें\n/tools – QR, video & public profiles",
    },
    "hinglish": {
        "new": "Review ke liye ready", "reviewed": "Details dekh li", "saved": "Save ho gaya", "skipped": "Skip kar diya",
        "review": "Dekho", "decide": "Choose karo", "follow": "Next step",
        "details": "Details", "save": "Save karo", "skip": "Skip karo", "source": "Official link",
        "demo_title": "Sample internship card", "demo_body": "Sirf demo hai. Koi live internship ya apply link nahi hai.",
        "deadline": "Deadline", "unknown": "Confirm nahi hui", "expired": "expire ho gayi",
        "empty": "Abhi koi open listing nahi hai. /demo try karo.",
        "radar_page_usage": "Page select karne ke liye /radar ya /radar 2 bhejo.",
        "radar_page_missing": "Yeh page available nahi hai. /radar ke baad 1 se {total} tak ka page number bhejo.",
        "radar_page_status": "Current listings: page {page} / {total}. Dusre page ke liye /radar ke baad page number bhejo.",
        "private": "Saved list dekhne ya language change karne ke liye bot ki private chat kholo.",
        "empty_saved": "Abhi kuch save nahi hua.",
        "saved_page_usage": "Bookmark page select karne ke liye /saved ya /saved 2 bhejo.",
        "saved_page_missing": "Yeh bookmark page nahi hai. /saved ke baad 1 se {total} tak ka page number bhejo.",
        "saved_page_status": "Saved bookmarks: page {page} / {total}. Dusre page ke liye /saved ke baad page number bhejo.",
        "choose": "Apni language choose karo",
        "changed": "Language set ho gayi: {language}. Ab naye replies isi language mein aayenge.",
        "usage": "/lang en, /lang hi ya /lang hinglish bhejo.",
        "unavailable": "Yeh card available nahi hai ya kisi aur ka hai.",
        "retry": "Update nahi hua. Dobara tap karo.",
        "help": "Opportunity Radar\n/radar – Current listings dekho\n/demo – Sample card try karo\n/widget – Interactive flowchart\n/saved – Apni saved list\n/lang – Language change karo\n/tools – QR, video & public profiles",
    },
}


def tr(locale: str, key: str) -> str:
    return STRINGS.get(locale, STRINGS["en"])[key]


def auto_language(value: str | None, default: str = "en") -> str:
    if not value:
        return default
    stem = value.lower().replace("_", "-").split("-", 1)[0]
    return stem if stem in ("en", "hi") else default
