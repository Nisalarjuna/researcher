"""
Overnight CLI runner (used by GitHub Actions 24/7 cron or local Windows Task Scheduler).
Reads env vars (for GitHub Secrets) or data/config.json, runs research + synthesis,
writes data/latest_briefing.json, and optionally pings Telegram.
"""

from __future__ import annotations

import json
import os
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from researcher import run_research
from synthesizer import synthesize_briefing


def load_config() -> dict:
    cfg_path = ROOT / "data" / "config.json"
    example_path = ROOT / "data" / "config.example.json"
    if cfg_path.exists():
        cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    elif example_path.exists():
        cfg = json.loads(example_path.read_text(encoding="utf-8"))
    else:
        cfg = {}

    env_map = {
        "AI_PROVIDER": "ai_provider",
        "META_API_KEY": "meta_api_key",
        "GEMINI_API_KEY": "gemini_api_key",
        "GROQ_API_KEY": "groq_api_key",
        "OPENAI_API_KEY": "openai_api_key",
        "YOUTUBE_API_KEY": "youtube_api_key",
        "APIFY_TOKEN": "apify_token",
        "TELEGRAM_BOT_TOKEN": "telegram_bot_token",
        "TELEGRAM_CHAT_ID": "telegram_chat_id",
    }
    for env_k, cfg_k in env_map.items():
        val = os.environ.get(env_k, "").strip()
        if val:
            cfg[cfg_k] = val
    return cfg


def send_telegram_digest(briefing: dict, token: str, chat_id: str) -> None:
    if not token or not chat_id:
        return
    lines = ["MUSE CONTROL ROOM — MORNING BRIEFING READY", f"Engine: {briefing.get('engine', '')}", ""]
    for p in briefing.get("pages", []):
        ideas = p.get("ideas", [])
        if ideas:
            lines.append(f"• {p['page_name']}: {ideas[0].get('title', '')}")
    text = "\n".join(lines)[:3900]
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = json.dumps({"chat_id": chat_id, "text": text}).encode("utf-8")
    req = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json"}, method="POST")
    try:
        urllib.request.urlopen(req, timeout=15).read()
    except Exception as exc:
        print(f"Telegram notify skipped: {exc}")


def main() -> None:
    pages_doc = json.loads((ROOT / "data" / "pages.json").read_text(encoding="utf-8"))
    config = load_config()
    only_page = sys.argv[1] if len(sys.argv) > 1 else None

    print("[1/3] Running internet-wide research...")
    research = run_research(pages_doc["pages"], config)
    print(f"      Collected {len(research['global_signals'])} global signals.")

    print("[2/3] Synthesizing Master Prompts...")
    briefing = synthesize_briefing(
        pages_doc["pages"],
        pages_doc.get("global_rules", []),
        research,
        config,
        only_page_id=only_page,
    )

    out_path = ROOT / "data" / "latest_briefing.json"
    out_path.write_text(json.dumps(briefing, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"[3/3] Saved {out_path}")

    send_telegram_digest(briefing, config.get("telegram_bot_token", ""), config.get("telegram_chat_id", ""))


if __name__ == "__main__":
    main()
