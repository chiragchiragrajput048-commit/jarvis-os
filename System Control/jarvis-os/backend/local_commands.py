"""Instant 100% offline built-in PC automation parser (English, Hindi & Hinglish).

Executes common desktop commands locally with zero network and zero external model needed.
"""

from __future__ import annotations

import datetime
import re
import urllib.parse
from dataclasses import dataclass, field
from typing import Any, Optional

WEBSITE_SHORTCUTS: dict[str, str] = {
    "youtube": "https://www.youtube.com",
    "google": "https://www.google.com",
    "gmail": "https://mail.google.com",
    "github": "https://github.com",
    "whatsapp": "https://web.whatsapp.com",
    "instagram": "https://www.instagram.com",
    "twitter": "https://x.com",
    "x": "https://x.com",
    "reddit": "https://www.reddit.com",
    "linkedin": "https://www.linkedin.com",
    "netflix": "https://www.netflix.com",
    "spotify web": "https://open.spotify.com",
    "maps": "https://maps.google.com",
    "google maps": "https://maps.google.com",
    "drive": "https://drive.google.com",
    "google drive": "https://drive.google.com",
    "calendar": "https://calendar.google.com",
}

KNOWN_APPS = [
    "google chrome",
    "microsoft edge",
    "visual studio code",
    "file explorer",
    "command prompt",
    "windows terminal",
    "task manager",
    "chrome",
    "edge",
    "firefox",
    "vscode",
    "vs code",
    "code",
    "notepad",
    "calculator",
    "calc",
    "explorer",
    "files",
    "terminal",
    "powershell",
    "cmd",
    "paint",
    "settings",
    "spotify",
    "discord",
    "slack",
    "notion",
    "obsidian",
    "word",
    "excel",
    "powerpoint",
    "finder",
    "safari",
    "notes",
]

_URL_RE = re.compile(r"\b(?:https?://)?([a-zA-Z0-9-]+\.(?:com|org|net|io|in|co|ai|dev|app|edu|gov)(?:/[^\s]*)?)\b", re.I)


@dataclass
class LocalCommandPlan:
    reply: str
    actions: list[tuple[str, dict[str, Any]]] = field(default_factory=list)
    summarize_system: bool = False
    summarize_clipboard: bool = False
    summarize_monitors: bool = False
    summarize_drives: bool = False
    special: str = ""  # "macro_start" | "macro_stop" | "macro_list" | "macro_delete" | "circle_ask" | "guide_me" | "guide_next" | "guide_stop"
    special_arg: str = ""


def parse_local_command(raw_text: str) -> Optional[LocalCommandPlan]:
    """Return a LocalCommandPlan if raw_text matches a direct offline command, else None."""
    text = (raw_text or "").strip()
    if not text:
        return None
    low = re.sub(r"[?!.,।]+$", "", text.lower()).strip()

    # 1. Greetings & Identity
    if low in {"hi", "hello", "hey", "namaste", "hello zypher code", "hi zypher code", "hey zypher code"}:
        return LocalCommandPlan(
            reply="Hi! I am Zypher Code AI Voice Assistant. Tell me what you want to open, record, circle, or learn."
        )
    if any(
        p in low
        for p in (
            "what is your name",
            "what's your name",
            "who are you",
            "tumhara naam kya hai",
            "tera naam kya hai",
            "aap kaun ho",
            "tum kaun ho",
            "apna naam batao",
        )
    ):
        return LocalCommandPlan(
            reply="I am Zypher Code AI Voice Assistant — your desktop automation companion."
        )
    if low in {"what can you do", "help", "kya kar sakte ho", "madad", "commands"}:
        return LocalCommandPlan(
            reply=(
                "I can open apps and websites, search Google or YouTube, type text (English & Hindi), "
                "record & replay routines ('ye record karo'), explain any screen area ('Circle to Ask'), "
                "and spotlight settings step-by-step ('Guide me...')."
            )
        )

    # 1b. Show Once, Repeat Forever (Voice Macro Recorder)
    m_rec_named = re.match(r"^(?:record macro|start recording|record routine|record)\s+(.+)$", low)
    if low in {"ye record karo", "record karo", "start recording", "record macro", "isko record karo", "recording start karo"}:
        return LocalCommandPlan(reply="Recording started.", special="macro_start")
    if m_rec_named and m_rec_named.group(1).strip() not in {"this", "screen", "audio", "voice"}:
        return LocalCommandPlan(
            reply="Recording started.",
            special="macro_start",
            special_arg=m_rec_named.group(1).strip(),
        )
    m_save = re.match(r"^(?:stop recording|recording band karo|save macro|save routine)(?:\s+(?:as|named|naam)\s+(.+))?$", low)
    m_save_only = re.match(r"^save as\s+(.+)$", low)
    if m_save:
        return LocalCommandPlan(reply="", special="macro_stop", special_arg=(m_save.group(1) or "").strip())
    if m_save_only:
        return LocalCommandPlan(reply="", special="macro_stop", special_arg=m_save_only.group(1).strip())
    if low in {"list macros", "show macros", "saved macros", "mere macros", "routines"}:
        return LocalCommandPlan(reply="", special="macro_list")
    m_del_mac = re.match(r"^(?:delete macro|remove macro)\s+(.+)$", low)
    if m_del_mac:
        return LocalCommandPlan(reply="", special="macro_delete", special_arg=m_del_mac.group(1).strip())

    # 1c. Circle to Ask (Instant Screen X-Ray)
    if any(
        p in low
        for p in (
            "circle to ask",
            "screen x-ray",
            "screen xray",
            "select area",
            "is hisse ko samjhao",
            "area select karo",
        )
    ):
        return LocalCommandPlan(reply="Drag or circle any area on your screen.", special="circle_ask")

    # 1d. Guide Me Spotlight Mode (On-Screen Teacher)
    if low in {"next step", "agla step"}:
        return LocalCommandPlan(reply="Moving to next step.", special="guide_next")
    if low in {"stop guide", "close guide", "guide band karo", "exit spotlight"}:
        return LocalCommandPlan(reply="Closed Guide Me.", special="guide_stop")
    m_guide = re.match(r"^(?:guide me|show me where|spotlight|find on screen)\s*[:,-]?\s*(.+)$", text, re.I)
    if m_guide:
        return LocalCommandPlan(reply="", special="guide_me", special_arg=m_guide.group(1).strip())
    if re.search(r"\b(?:kahan hai|kaha hai)\b.*\b(?:dikhao|batao)\b", low) or (
        low.startswith("mujhe ") and ("dikhao" in low or "kahan hai" in low)
    ):
        return LocalCommandPlan(reply="", special="guide_me", special_arg=text.strip())

    # 1e. Multi-Monitor & Instant 4-Window Browser Grid (Skydive speed)
    if any(p in low for p in ("list monitors", "show monitors", "kitne monitor", "connected displays", "monitors dikhao")):
        return LocalCommandPlan(
            reply="Displays check kar raha hoon.",
            actions=[("list_monitors", {})],
            summarize_monitors=True,
        )

    if any(
        p in low
        for p in (
            "chaaro band",
            "charo band",
            "saari window band",
            "grid band",
            "close grid",
            "close all 4",
            "close managed",
            "close the 4",
        )
    ):
        return LocalCommandPlan(
            reply="Chaaro windows band kar di.",
            actions=[("close_windows", {"target": "managed_grid"})],
        )
    if any(p in low for p in ("all browser band", "close all browser", "saare browser band")):
        return LocalCommandPlan(
            reply="Saare browser windows band kar diye.",
            actions=[("close_windows", {"target": "all_browser"})],
        )

    # Detect multi-slot URL steering in one breath (e.g. "pehle wale mein gmail, dusre mein instagram, teesre youtube, chauthe netflix")
    slot_specs = [
        ("top_left", r"(?:pehle|first|top[ _]?left|slot\s*1)\s*(?:wale|window|slot)?\s*(?:mein|me|pe|in|:)?\s*([a-zA-Z0-9._-]+)"),
        ("top_right", r"(?:dusre|doosre|second|top[ _]?right|slot\s*2)\s*(?:wale|window|slot)?\s*(?:mein|me|pe|in|:)?\s*([a-zA-Z0-9._-]+)"),
        ("bottom_left", r"(?:teesre|tisre|third|bottom[ _]?left|slot\s*3)\s*(?:wale|window|slot)?\s*(?:mein|me|pe|in|:)?\s*([a-zA-Z0-9._-]+)"),
        ("bottom_right", r"(?:chauthe|fourth|bottom[ _]?right|slot\s*4)\s*(?:wale|window|slot)?\s*(?:mein|me|pe|in|:)?\s*([a-zA-Z0-9._-]+)"),
    ]
    slot_actions: list[tuple[str, dict[str, Any]]] = []
    for slot_id, pat in slot_specs:
        sm = re.search(pat, low)
        if sm:
            dest = sm.group(1).strip()
            if dest in {"gmail", "instagram", "insta", "youtube", "yt", "netflix", "google", "github"} or "." in dest:
                dest = "instagram" if dest == "insta" else "youtube" if dest == "yt" else dest
                slot_actions.append(("open_url_in_slot", {"slot": slot_id, "url": dest}))
    if slot_actions:
        return LocalCommandPlan(
            reply=f"{len(slot_actions)} slot update kar raha hoon.",
            actions=slot_actions,
        )

    # Open 4-window / 4-tab / 4-custom-screen grid (Roman Hinglish + Devanagari Hindi + Chrome profile support!)
    has_grid_count = bool(
        re.search(
            r"(?:(?:\b(?:4|four|chaar|char)\b|चार)\s*(?:custom|customize|कस्टमाइज़|कस्टमाइज|अलग)?\s*(?:window|windows|tab|tabs|screen|screens|टैब|विंडो|स्क्रीन)|\b2x2\b|\bgrid\b)",
            low,
        )
    )
    has_open_verb = any(
        v in low for v in ("open", "khol", "launch", "tile", "start", "chala", "खोल", "बनाओ")
    )
    if has_grid_count and (has_open_verb or "custom" in low or "कस्टमाइज़" in low or "id" in low):
        browser = "chrome" if any(k in low for k in ("chrome", "क्रोम", "id", "आईडी", "profile", "प्रोफाइल")) else "brave"
        for b in ("edge", "firefox", "brave"):
            if b in low:
                browser = b
                break
        mon = "4k" if "4k" in low else "secondary" if any(k in low for k in ("second", "dusre", "external")) else "primary"
        layout = "1x2" if "1x2" in low or "side by side" in low else "2x1" if "2x1" in low else "2x2"

        profile: Optional[str] = None
        if any(k in low for k in ("random", "koi bhi", "रैंडम", "any id", "any profile")):
            profile = "random"
        else:
            pm = re.search(r"(?:profile|id|आईडी)\s*(\d+|[a-zA-Z0-9_-]+)", low)
            if pm and pm.group(1) not in {"se", "me", "mein", "par", "pe", "ke", "ki", "ko", "hai", "hain", "char", "chaar", "4"}:
                profile = pm.group(1)

        urls: list[str] = []
        for site, url in (
            ("gmail", "https://mail.google.com"),
            ("instagram", "https://www.instagram.com"),
            ("insta", "https://www.instagram.com"),
            ("youtube", "https://www.youtube.com"),
            ("netflix", "https://www.netflix.com"),
            ("github", "https://github.com"),
            ("google", "https://www.google.com"),
        ):
            if site in low and url not in urls:
                urls.append(url)
        return LocalCommandPlan(
            reply=f"{browser.title()} में 4 विंडो ग्रिड खोल रही हूँ।",
            actions=[("open_browser_grid", {
                "browser": browser,
                "monitor": mon,
                "layout": layout,
                "urls": urls or None,
                "profile": profile,
            })],
        )

    if any(p in low for p in ("chrome id", "chrome profile", "list profile", "kitni id", "profiles dikhao")):
        return LocalCommandPlan(
            reply="Chrome profiles check kar rahi hoon.",
            actions=[("list_browser_profiles", {"browser": "chrome"})],
        )

    # 1f. Drives, External SSD & Local Video Player
    if any(p in low for p in ("list drives", "show drives", "ssd dikhao", "drives dikhao", "connected drives", "kitne drive")):
        return LocalCommandPlan(
            reply="Drives check kar raha hoon.",
            actions=[("list_drives", {})],
            summarize_drives=True,
        )

    if any(p in low for p in ("close video", "close player", "video band", "vlc band", "player band", "close media player")):
        return LocalCommandPlan(
            reply="Media player band kar diya.",
            actions=[("close_media_player", {})],
        )

    # e.g., "max studio mein videos folder kholo" / "open videos folder on max studio"
    m_drv_hi = re.match(r"^(.+?)\s+(?:mein|me|pe|drive me|ssd me)\s+(.+?)\s+folder\s*(?:kholo|khol do|open karo)?$", low)
    m_drv_en = re.match(r"^open\s+(?:the\s+)?(.+?)\s+folder\s+(?:on|in|from)\s+(.+)$", low)
    if m_drv_hi:
        drv, fld = m_drv_hi.group(1).strip(), m_drv_hi.group(2).strip()
        return LocalCommandPlan(
            reply=f"{drv} mein {fld} khol raha hoon.",
            actions=[("open_folder", {"folder_name": fld, "drive_name": drv})],
        )
    if m_drv_en:
        fld, drv = m_drv_en.group(1).strip(), m_drv_en.group(2).strip()
        return LocalCommandPlan(
            reply=f"{drv} mein {fld} khol raha hoon.",
            actions=[("open_folder", {"folder_name": fld, "drive_name": drv})],
        )

    m_vid = re.match(r"^(?:play local video|local video chalao|play video)(?:\s+(?:from|in)\s+(.+))?$", low)
    if m_vid:
        folder_hint = (m_vid.group(1) or "").strip() or None
        return LocalCommandPlan(
            reply="Local video chala raha hoon.",
            actions=[("play_local_video", {"folder_name": folder_hint, "fullscreen": True, "mute": "unmute" not in low})],
        )

    # 1g. Fast In-App Media Controls (Zero Latency)
    m_seek = re.search(r"(\d{1,2})\s*%\s*(?:forward|seek|par|pe|aage)?", low)
    if m_seek and any(w in low for w in ("forward", "seek", "jump", "skip", "aage", "pe", "par", "%")):
        pct = float(m_seek.group(1))
        return LocalCommandPlan(
            reply=f"{int(pct)}% pe le gaya.",
            actions=[("control_media", {"action": "seek_percent", "value": pct})],
        )
    if any(p in low for p in ("aawaz mute", "awaz mute", "mute kar de", "mute kar do", "video mute", "mute")):
        if "volume" not in low and "mic" not in low:
            return LocalCommandPlan(reply="Mute kar diya.", actions=[("control_media", {"action": "mute"})])
    if any(p in low for p in ("unmute kar", "aawaz chalu", "unmute")):
        return LocalCommandPlan(reply="Unmute kar diya.", actions=[("control_media", {"action": "unmute"})])
    if any(p in low for p in ("fullscreen kar", "full screen kar", "make fullscreen", "fullscreen mode")):
        return LocalCommandPlan(reply="Fullscreen kar diya.", actions=[("control_media", {"action": "fullscreen"})])
    if any(p in low for p in ("exit fullscreen", "fullscreen band", "fullscreen hata")):
        return LocalCommandPlan(reply="Fullscreen band.", actions=[("control_media", {"action": "exit_fullscreen"})])
    if low in {"play pause", "pause video", "resume video", "video pause", "video play", "pause karo"}:
        return LocalCommandPlan(reply="Play/Pause toggle kar diya.", actions=[("control_media", {"action": "play_pause"})])
    m_fwd = re.search(r"(\d{1,3})\s*(?:sec|second|seconds)?\s*(?:aage|forward)", low)
    if m_fwd:
        secs = int(m_fwd.group(1))
        return LocalCommandPlan(reply=f"{secs}s aage kar diya.", actions=[("control_media", {"action": "forward_seconds", "value": secs})])
    m_bwd = re.search(r"(\d{1,3})\s*(?:sec|second|seconds)?\s*(?:peeche|piche|back|backward|rewind)", low)
    if m_bwd:
        secs = int(m_bwd.group(1))
        return LocalCommandPlan(reply=f"{secs}s peeche kar diya.", actions=[("control_media", {"action": "backward_seconds", "value": secs})])

    # 1h. Five Standout Pro Features (Clipboard Memory, Focus Guardian, Desktop Butler, Daily Briefing, Live Rewrite)
    if any(
        p in low
        for p in (
            "clipboard history",
            "copy history",
            "purane copy",
            "purana copy",
            "copied list",
            "clipboard dikhao",
            "क्लिपबोर्ड हिस्ट्री",
            "पुराने कॉपी",
        )
    ):
        return LocalCommandPlan(reply="क्लिपबोर्ड हिस्ट्री देख रही हूँ।", special="clipboard_history")

    m_clip_paste = re.search(
        r"(?:paste|पेस्ट)\s*(?:item|snippet|wala|number|#)?\s*(\d+)",
        low,
    )
    if any(
        p in low
        for p in (
            "mera purana copy paste",
            "pichla copy paste",
            "paste previous copy",
            "last copy paste",
            "dusra wala paste",
            "doosra wala paste",
            "second copy paste",
            "teesra wala paste",
            "pehla wala paste",
        )
    ):
        idx = 2 if any(k in low for k in ("dusra", "doosra", "second", "pichla", "purana", "previous")) else 3 if "teesra" in low else 1
        return LocalCommandPlan(reply=f"क्लिपबोर्ड #{idx} पेस्ट कर रही हूँ।", special="paste_history", special_arg=str(idx))
    if m_clip_paste and any(k in low for k in ("history", "clipboard", "wala", "item", "snippet")):
        return LocalCommandPlan(reply="", special="paste_history", special_arg=m_clip_paste.group(1))

    if any(
        p in low
        for p in (
            "focus mode band",
            "stop focus",
            "end focus",
            "focus band",
            "फोकस मोड बंद",
            "फोकस बंद",
        )
    ):
        return LocalCommandPlan(reply="फोकस मोड बंद कर रही हूँ।", special="focus_stop")

    if any(
        p in low
        for p in (
            "focus mode",
            "start focus",
            "फोकस मोड",
            "focus chalu",
            "focus start",
        )
    ):
        m_min = re.search(r"(\d{1,3})\s*(?:min|minute|minutes|मिनट)", low)
        mins = m_min.group(1) if m_min else "25"
        return LocalCommandPlan(reply="", special="focus_start", special_arg=mins)

    if any(
        p in low
        for p in (
            "undo organize",
            "organize undo",
            "wapas pehle jaisa",
            "desktop undo",
            "downloads undo",
            "ऑर्गेनाइज़ अनडू",
        )
    ):
        return LocalCommandPlan(reply="पिछला ऑर्गेनाइज़ वापस कर रही हूँ।", special="undo_organize")

    if any(
        p in low
        for p in (
            "desktop organize",
            "organize desktop",
            "desktop saaf",
            "desktop clean",
            "डेस्कटॉप ऑर्गेनाइज़",
            "डेस्कटॉप साफ",
        )
    ):
        return LocalCommandPlan(reply="", special="organize_folder", special_arg="desktop")

    if any(
        p in low
        for p in (
            "downloads organize",
            "organize downloads",
            "download folder saaf",
            "downloads folder saaf",
            "downloads clean",
            "डाउनलोड्स साफ",
        )
    ):
        return LocalCommandPlan(reply="", special="organize_folder", special_arg="downloads")

    if any(
        p in low
        for p in (
            "daily briefing",
            "aaj ka briefing",
            "aaj ki briefing",
            "morning briefing",
            "pc pulse",
            "pc kaisa chal raha",
            "mera pc kaisa",
            "pc health",
            "computer kaisa chal raha",
            "ब्रीफिंग",
            "पीसी कैसा चल रहा",
        )
    ):
        return LocalCommandPlan(reply="", special="daily_briefing")

    if any(
        p in low
        for p in (
            "english mein likho",
            "english me likho",
            "translate to english",
            "english mein translate",
            "इंग्लिश में लिखो",
        )
    ):
        return LocalCommandPlan(reply="", special="rewrite_selection", special_arg="Translate accurately to clear, natural English")

    if any(
        p in low
        for p in (
            "hindi mein likho",
            "hindi me likho",
            "hindi mein translate",
            "translate to hindi",
            "aasan hindi mein",
            "हिंदी में लिखो",
        )
    ):
        return LocalCommandPlan(reply="", special="rewrite_selection", special_arg="Translate to simple, natural Hindi")

    if any(
        p in low
        for p in (
            "professional bana do",
            "professional likho",
            "make it professional",
            "rewrite professionally",
            "improve this text",
            "polish this text",
            "प्रोफेशनल बना दो",
        )
    ):
        return LocalCommandPlan(reply="", special="rewrite_selection", special_arg="Rewrite clearly in a polite, concise, professional tone (keep the same language)")

    # 2. Time & Date
    if any(p in low for p in ("what time", "current time", "time kya hua", "samay kya hua", "kitne baje")):
        now_str = datetime.datetime.now().strftime("%I:%M %p")
        return LocalCommandPlan(reply=f"It is {now_str}.")
    if any(p in low for p in ("what date", "today's date", "todays date", "aaj ki date", "aaj kya tarikh", "aaj ki tarikh")):
        date_str = datetime.datetime.now().strftime("%A, %d %B %Y")
        return LocalCommandPlan(reply=f"Today is {date_str}.")

    # 3. System info / active window / resolution
    if any(
        p in low
        for p in (
            "system info",
            "check system",
            "pc info",
            "active window",
            "screen resolution",
            "display resolution",
            "kaunsi window khuli",
            "screen size",
        )
    ):
        return LocalCommandPlan(
            reply="Checking your system details.",
            actions=[("get_system_info", {})],
            summarize_system=True,
        )

    # 4. Clipboard read
    if any(p in low for p in ("read clipboard", "what is in my clipboard", "clipboard padho", "check clipboard")):
        return LocalCommandPlan(
            reply="Reading your clipboard.",
            actions=[("read_clipboard", {})],
            summarize_clipboard=True,
        )

    # 5. Copy specific text to clipboard
    m_clip = re.match(r"^(?:copy|clipboard par likho)\s+(.+?)(?:\s+to clipboard)?$", text, re.I)
    if m_clip and low not in {"copy", "copy karo", "copy this", "copy that", "copy selection"}:
        value = m_clip.group(1).strip().strip('"\'')
        if value and not any(value.lower() == w for w in ("it", "this", "that", "karo", "kar do")):
            return LocalCommandPlan(
                reply="Copied that to your clipboard.",
                actions=[("write_clipboard", {"text": value})],
            )

    # 6. Typing (English & Hindi/Hinglish)
    m_type_en = re.match(r"^(?:type|write)\s+(?:text\s+)?(.+)$", text, re.I)
    m_type_hi = re.match(r"^(?:likho|likh do)\s+(.+)$", text, re.I)
    m_type_post = re.match(r"^(.+?)\s+(?:type karo|likh do|likho)$", text, re.I)
    typed_val = None
    press_enter = False
    if m_type_en:
        typed_val = m_type_en.group(1).strip()
    elif m_type_hi:
        typed_val = m_type_hi.group(1).strip()
    elif m_type_post:
        typed_val = m_type_post.group(1).strip()
    if typed_val:
        if re.search(r"\b(?:and press enter|with enter|enter ke sath)\s*$", typed_val, re.I):
            typed_val = re.sub(r"\s*(?:and press enter|with enter|enter ke sath)\s*$", "", typed_val, flags=re.I).strip()
            press_enter = True
        typed_val = typed_val.strip('"\'')
        if typed_val:
            return LocalCommandPlan(
                reply=f'Typed "{typed_val}".',
                actions=[("type_text", {"text": typed_val, "press_enter": press_enter})],
            )

    # 7. Smart YouTube playback / search & Google search
    m_yt = re.match(r"^(?:search|play|find)\s+(.+?)\s+(?:on|in)\s+youtube(?:\s+(.*))?$", text, re.I)
    m_yt_hi = re.match(r"^youtube\s+(?:par|pe|me|mein)\s+(.+?)(?:\s+(?:search karo|chalao|play karo|dhundho))?$", text, re.I)
    if m_yt or m_yt_hi:
        q = (m_yt or m_yt_hi).group(1).strip()  # type: ignore[union-attr]
        is_play = "play" in low or "chalao" in low
        if is_play:
            browser = "chrome" if "chrome" in low else "edge" if "edge" in low else "brave"
            mon = "4k" if "4k" in low else "primary"
            mute_flag = "mute" in low or "silent" in low or "aawaz band" in low
            seek_m = re.search(r"(\d{1,2})\s*%", low)
            seek_pct = float(seek_m.group(1)) if seek_m else None
            return LocalCommandPlan(
                reply=f'YouTube pe "{q}" chala raha hoon.',
                actions=[("play_youtube", {
                    "query": re.sub(r"\s*(?:mute|fullscreen|4k|50%|in brave|in chrome)\s*", " ", q, flags=re.I).strip(),
                    "browser": browser,
                    "monitor": mon,
                    "fullscreen": "no fullscreen" not in low,
                    "mute": mute_flag,
                    "seek_percent": seek_pct,
                })],
            )
        url = f"https://www.youtube.com/results?search_query={urllib.parse.quote_plus(q)}"
        return LocalCommandPlan(
            reply=f'YouTube pe "{q}" search kar raha hoon.',
            actions=[("open_url", {"url": url})],
        )

    m_gg = re.match(r"^(?:google|search google for|search for|search)\s+(.+)$", text, re.I)
    m_gg_hi = re.match(r"^google\s+(?:par|pe|me|mein)\s+(.+?)(?:\s+(?:search karo|dhundho))?$", text, re.I)
    if m_gg or m_gg_hi:
        q = (m_gg or m_gg_hi).group(1).strip()  # type: ignore[union-attr]
        if not any(w in q.lower() for w in ("my screen", "desktop", "folder", "file")):
            url = f"https://www.google.com/search?q={urllib.parse.quote_plus(q)}"
            return LocalCommandPlan(
                reply=f'Searching for "{q}".',
                actions=[("open_url", {"url": url})],
            )

    # 8. Scroll controls
    if any(p in low for p in ("scroll down", "niche scroll", "neeche scroll", "page down")):
        amt = 6 if "page" in low or "lot" in low or "zyada" in low else 4
        return LocalCommandPlan(reply="Scrolled down.", actions=[("scroll_screen", {"direction": "down", "amount": amt})])
    if any(p in low for p in ("scroll up", "upar scroll", "page up")):
        amt = 6 if "page" in low or "lot" in low or "zyada" in low else 4
        return LocalCommandPlan(reply="Scrolled up.", actions=[("scroll_screen", {"direction": "up", "amount": amt})])
    if any(p in low for p in ("scroll left", "left scroll", "baaye scroll")):
        return LocalCommandPlan(reply="Scrolled left.", actions=[("scroll_screen", {"direction": "left", "amount": 4})])
    if any(p in low for p in ("scroll right", "right scroll", "daaye scroll")):
        return LocalCommandPlan(reply="Scrolled right.", actions=[("scroll_screen", {"direction": "right", "amount": 4})])

    # 9. Volume controls
    if any(p in low for p in ("volume up", "increase volume", "awaz badhao", "sound badhao")):
        return LocalCommandPlan(reply="Turned volume up.", actions=[("press_hotkey", {"keys": ["volumeup"]})])
    if any(p in low for p in ("volume down", "decrease volume", "awaz kam karo", "sound kam karo")):
        return LocalCommandPlan(reply="Turned volume down.", actions=[("press_hotkey", {"keys": ["volumedown"]})])
    if any(p in low for p in ("mute volume", "mute audio", "awaz band", "sound mute")):
        return LocalCommandPlan(reply="Toggled mute.", actions=[("press_hotkey", {"keys": ["volumemute"]})])

    # 10. Common keyboard shortcuts & window controls (plus instant tab switching!)
    m_tab_sw = re.match(r"^(?:switch to tab|tab)\s*(\d+)$", low)
    if m_tab_sw and 1 <= int(m_tab_sw.group(1)) <= 8:
        n = int(m_tab_sw.group(1))
        return LocalCommandPlan(reply=f"Tab {n} pe aa gayi.", actions=[("press_hotkey", {"keys": ["ctrl", str(n)]})])

    shortcut_map: list[tuple[tuple[str, ...], list[str], str]] = [
        (("show desktop", "minimize all", "desktop dikhao", "sab minimize karo"), ["win", "d"], "Showing desktop."),
        (("switch window", "next window", "alt tab", "window badlo"), ["alt", "tab"], "Switched window."),
        (("new tab", "naya tab", "tab kholo"), ["ctrl", "t"], "Opened a new tab."),
        (("close tab", "tab band karo"), ["ctrl", "w"], "Closed the tab."),
        (("refresh", "reload", "page refresh"), ["ctrl", "r"], "Refreshed the page."),
        (("select all", "sab select"), ["ctrl", "a"], "Selected all."),
        (("undo", "undo karo", "wapas lao"), ["ctrl", "z"], "Undone."),
        (("redo", "redo karo"), ["ctrl", "y"], "Redone."),
        (("save", "save karo", "file save"), ["ctrl", "s"], "Saved."),
        (("paste", "paste karo"), ["ctrl", "v"], "Pasted."),
        (("cut", "cut karo"), ["ctrl", "x"], "Cut."),
        (("copy", "copy karo", "copy this", "copy that", "copy selection"), ["ctrl", "c"], "Copied."),
        (("press enter", "enter dabao", "hit enter"), ["enter"], "Pressed Enter."),
        (("press escape", "escape dabao"), ["escape"], "Pressed Escape."),
        (("take screenshot", "screenshot lo"), ["win", "shift", "s"], "Opened screenshot tool."),
        (("close window", "close app", "window band karo", "app band karo"), ["alt", "f4"], "Closing the active window."),
        (("lock screen", "lock pc", "pc lock karo", "screen lock karo"), ["win", "l"], "Locking the screen."),
    ]
    for triggers, keys, reply in shortcut_map:
        if low in triggers:
            return LocalCommandPlan(reply=reply, actions=[("press_hotkey", {"keys": keys})])

    # 11. Open apps / websites / URLs (supports English + Hindi/Hinglish verbs)
    open_match = re.match(r"^(?:open|launch|start|run)\s+(.+)$", low)
    open_hi_match = re.match(r"^(.+?)\s+(?:kholo|khol do|open karo|open kar do|chalao|chala do|start karo)$", low)
    target = None
    if open_match:
        target = open_match.group(1).strip()
    elif open_hi_match:
        target = open_hi_match.group(1).strip()

    if target:
        cleaned = re.sub(r"^(?:the|my|app|application|website)\s+", "", target).strip()
        cleaned = re.sub(r"\s+(?:app|application|in my default browser|in browser|please)$", "", cleaned).strip()

        if cleaned in WEBSITE_SHORTCUTS:
            return LocalCommandPlan(
                reply=f"Opening {cleaned.title()}.",
                actions=[("open_url", {"url": WEBSITE_SHORTCUTS[cleaned]})],
            )
        for app_alias in KNOWN_APPS:
            if cleaned == app_alias:
                pretty = "VS Code" if "code" in app_alias else app_alias.title()
                return LocalCommandPlan(
                    reply=f"Opening {pretty}.",
                    actions=[("open_application", {"app_name": app_alias})],
                )
        url_hit = _URL_RE.search(cleaned)
        if url_hit:
            raw_url = url_hit.group(0)
            if not raw_url.startswith(("http://", "https://")):
                raw_url = f"https://{raw_url}"
            return LocalCommandPlan(
                reply=f"Opening {url_hit.group(1)}.",
                actions=[("open_url", {"url": raw_url})],
            )

    return None
