"""
Master Prompt Synthesizer for Muse Control Room.
Supports Meta Model API (api.meta.ai/v1), Google Gemini (free tier),
Groq (free tier), OpenAI, and a rule-locked offline template fallback.
"""

from __future__ import annotations

import json
import re
import urllib.request
from datetime import datetime, timezone
from typing import Any


def _post_json(url: str, payload: dict[str, Any], headers: dict[str, str]) -> dict[str, Any]:
    data = json.dumps(payload).encode("utf-8")
    req_headers = {"Content-Type": "application/json", "User-Agent": "MuseControlRoom/1.0"}
    req_headers.update(headers)
    req = urllib.request.Request(url, data=data, headers=req_headers, method="POST")
    with urllib.request.urlopen(req, timeout=120) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def _extract_json_block(text: str) -> dict[str, Any]:
    text = text.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, re.DOTALL)
    if fence:
        text = fence.group(1)
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end != -1 and end > start:
        text = text[start : end + 1]
    return json.loads(text)


def _pick_provider(config: dict[str, Any]) -> str:
    pref = (config.get("ai_provider") or "auto").lower()
    if pref != "auto":
        return pref
    if config.get("meta_api_key"):
        return "meta"
    if config.get("gemini_api_key"):
        return "gemini"
    if config.get("groq_api_key"):
        return "groq"
    if config.get("openai_api_key"):
        return "openai"
    return "fallback"


def _call_single_provider(provider: str, prompt: str, config: dict[str, Any]) -> tuple[str, str]:
    if provider == "meta" and config.get("meta_api_key"):
        model = config.get("meta_model") or "muse-wonder-1.0"
        res = _post_json(
            "https://api.meta.ai/v1/chat/completions",
            {
                "model": model,
                "messages": [
                    {"role": "system", "content": "You are an elite viral short-form & YouTube director. Return ONLY valid JSON."},
                    {"role": "user", "content": prompt},
                ],
                "temperature": 0.8,
            },
            {"Authorization": f"Bearer {config['meta_api_key']}"},
        )
        return res["choices"][0]["message"]["content"], f"Meta Model API ({model})"

    if provider == "gemini" and config.get("gemini_api_key"):
        primary = config.get("gemini_model") or "gemini-3.5-flash-lite"
        for use_search in (True, False):
            url = (
                f"https://generativelanguage.googleapis.com/v1beta/models/{primary}:generateContent"
                f"?key={config['gemini_api_key']}"
            )
            payload: dict[str, Any] = {
                "contents": [{"parts": [{"text": prompt}]}],
                "generationConfig": {"temperature": 0.8},
            }
            if use_search:
                payload["tools"] = [{"google_search": {}}]
            try:
                res = _post_json(url, payload, {})
                text = res["candidates"][0]["content"]["parts"][0]["text"]
                tag = f"Gemini + Live Web ({primary})" if use_search else f"Gemini ({primary})"
                return text, tag
            except Exception:
                continue

    if provider == "groq" and config.get("groq_api_key"):
        raw_model = config.get("groq_model") or "openai/gpt-oss-120b"
        primary = "openai/gpt-oss-120b" if raw_model == "llama-3.3-70b-versatile" else raw_model
        for model in (primary, "qwen/qwen3.8-27b", "openai/gpt-oss-20b"):
            try:
                res = _post_json(
                    "https://api.groq.com/openai/v1/chat/completions",
                    {
                        "model": model,
                        "messages": [
                            {"role": "system", "content": "Return ONLY valid JSON."},
                            {"role": "user", "content": prompt},
                        ],
                        "temperature": 0.85,
                    },
                    {"Authorization": f"Bearer {config['groq_api_key']}"},
                )
                return res["choices"][0]["message"]["content"], f"Groq ({model})"
            except Exception:
                continue

    if provider == "openai" and config.get("openai_api_key"):
        model = config.get("openai_model") or "gpt-4o-mini"
        res = _post_json(
            "https://api.openai.com/v1/chat/completions",
            {
                "model": model,
                "messages": [
                    {"role": "system", "content": "Return ONLY valid JSON."},
                    {"role": "user", "content": prompt},
                ],
                "temperature": 0.8,
            },
            {"Authorization": f"Bearer {config['openai_api_key']}"},
        )
        return res["choices"][0]["message"]["content"], f"OpenAI ({model})"

    return "", ""


def _call_llm_ideas(prompt: str, config: dict[str, Any]) -> tuple[list[dict[str, Any]], str]:
    pref = _pick_provider(config)
    order = ["gemini", "groq", "meta", "openai"] if pref == "auto" else [pref, "gemini", "groq", "meta", "openai"]
    seen: set[str] = set()
    for prov in order:
        if prov in seen or prov == "fallback":
            continue
        seen.add(prov)
        try:
            text, label = _call_single_provider(prov, prompt, config)
            if text:
                parsed = _extract_json_block(text)
                ideas = parsed.get("ideas", [])
                if ideas:
                    for it in ideas:
                        caps = it.get("captions") or {}
                        if isinstance(caps.get("fb"), str):
                            caps["fb"] = re.sub(r"\s*#\S+", "", caps["fb"]).strip()
                    return ideas, label
        except Exception:
            continue
    return [], "Offline Demo (Add free Gemini/Groq key in Settings)"


def _build_llm_prompt(
    page: dict[str, Any],
    global_rules: list[str],
    signals: list[dict[str, Any]],
    global_signals: list[dict[str, Any]],
    ideas_count: int,
    past_titles: list[str] | None = None,
    seo_keywords: list[str] | None = None,
) -> str:
    signal_lines = []
    for s in (signals[:10] + global_signals[:6]):
        signal_lines.append(f"- [{s.get('source')}] {s.get('title')} ({s.get('metric', '')}) -> {s.get('snippet', '')}")

    avoid_block = ""
    if past_titles:
        avoid_block = "\nALREADY USED IDEAS (DO NOT REPEAT, EDIT, OR REWORD THESE):\n" + "\n".join(f"- {t}" for t in past_titles[-20:])

    kw_block = ""
    if seo_keywords:
        kw_block = "\nLIVE YOUTUBE & GOOGLE AUTOCOMPLETE SEARCH KEYWORDS (REAL QUERIES PEOPLE TYPE RIGHT NOW):\n" + ", ".join(seo_keywords[:18])

    return f"""
You are generating {ideas_count} BRAND-NEW, completely original, high-virality video idea(s) and pinpoint-accurate Google Flow / production Master Prompts for the page "{page['name']}".

PAGE PROFILE:
- Niche: {page['niche']}
- Audience: {page['audience']}
- Tone: {page['tone']}
- Posting Slots: {', '.join(page.get('slots', []))}
- Tool & Format: {page.get('prompt_format', {}).get('tool', '')}
- Required Prompt Sections: {json.dumps(page.get('prompt_format', {}).get('sections', []))}

PAGE-SPECIFIC RULES (MUST OBEY 100%):
{chr(10).join('- ' + r for r in page.get('rules', []))}

GLOBAL RULES (MUST OBEY 100%):
{chr(10).join('- ' + r for r in global_rules)}

LIVE INTERNET RESEARCH SIGNALS (USE THESE TO INVENT COMPLETELY FRESH, NEVER-SEEN CONCEPTS — DO NOT COPY THEM AND DO NOT RECYCLE OLD PAGE EXAMPLES):
{chr(10).join(signal_lines) if signal_lines else '- Invent completely fresh, unexpected, high-retention concepts.'}{kw_block}{avoid_block}

TASK:
Generate {ideas_count} brand-new, distinct video idea(s) for "{page['name']}".
CRITICAL PROMPT QUALITY CHECKS (DO NOT VIOLATE ANY):
1. Start every prompt with the exact tool/format header (e.g. "Google Flow · Omni Flash · Text-to-video · 9:16 · 720p · 10 sec").
2. NEVER write "Begin with a static view" or "starts still" — movement/action MUST begin immediately in Frame 1.
3. NEVER contradict camera direction (never say "push-in toward the camera"; always "push-in forward into the scene").
4. For photorealistic pages, explicitly specify "Photorealistic, real professional DSLR camera, natural textures, no CGI, no plastic textures".
5. Facebook ("fb") captions MUST NEVER contain ANY `#` hashtags (zero `#` symbols anywhere in `fb`).
6. Every Master Prompt must be complete, copy-paste ready, pinpoint accurate, with strong 0-2s hooks, exact continuity locks, audio rules, and strict negative constraints.

CAPTION SEO OPTIMIZATION RULES (MAXIMIZE ORGANIC REACH & SEARCH RANKING):
- Facebook ("fb"): Zero hashtags. Write natural, high-retention social-search sentences weaving in the live autocomplete keywords + curiosity hook + share trigger so Facebook search & feed index it cleanly.
- Instagram ("ig"): Only populate if this page posts on IG. Put searchable niche keywords in the first line + save/share hook + 8-12 tiered hashtags (mix of broad, mid-size, and exact long-tail niche tags).
- YouTube ("yt"): Only populate if this page posts on YT. Include:
  1) Primary Target Keyword (from the live autocomplete list)
  2) 3 High-CTR Title Options (front-loaded with exact search keywords)
  3) Full SEO Description (hook in first 2 lines + keyword-rich summary + CTA)
  4) 15-20 comma-separated YouTube Tags.
- Pinned Comment ("pinned_comment"): High-reply question/debate trigger that drives comments.

Return ONLY valid JSON matching this exact schema:
{{
  "ideas": [
    {{
      "title": "Short catchy internal title",
      "series_tag": "Short 1-2 word series/category pill (e.g. Misty Path, Rain Window, Funny, Lovely)",
      "potential": "Very High or High",
      "hook": "Exact 0-2s visual/spoken hook",
      "why_it_hits": "Why this original angle beats the trend signals right now",
      "share_trigger": "What makes viewers tag/send/comment",
      "prompts": [
        {{
          "label": "Section/Clip label (e.g. BASE PROMPT, PAYOFF PROMPT, STORYBOARD, CLIP 1, FULL PROMPT)",
          "text": "Complete copy-paste-ready Master Prompt text"
        }}
      ],
      "captions": {{
        "fb": "Facebook caption (NO hashtags)",
        "ig": "Instagram caption (hashtags allowed if page posts on IG)",
        "yt": "YouTube title/description if applicable",
        "pinned_comment": "First comment to pin"
      }},
      "sources_used": ["Signal title or URL"]
    }}
  ]
}}
""".strip()


def _fallback_ideas(page: dict[str, Any], signals: list[dict[str, Any]], ideas_count: int) -> list[dict[str, Any]]:
    top_sig = signals[0]["title"] if signals else "Current internet trend"
    top_url = signals[0].get("url", "") if signals else ""
    base = {
        "title": f"Original Concept — {page['name']}",
        "series_tag": "Demo",
        "potential": "High",
        "hook": "0–2s: Immediate visual/story hook.",
        "why_it_hits": f"Inspired by {top_sig}",
        "share_trigger": "Comment/tag prompt in final beat.",
        "prompts": [{"label": "MASTER PROMPT", "text": f"Create a vertical 9:16 video for {page['name']} ({page['niche']})."}],
        "captions": {"fb": f"Fresh concept for {page['name']}.", "ig": "", "yt": "", "pinned_comment": "What do you think?"},
    }
    out = []
    for idx in range(max(1, ideas_count)):
        item = json.loads(json.dumps(base))
        if idx > 0:
            item["title"] = f"{item['title']} (Variant {idx + 1})"
        item["sources_used"] = [s for s in [top_sig, top_url] if s]
        out.append(item)
    return out

def synthesize_briefing(
    pages: list[dict[str, Any]],
    global_rules: list[str],
    research_data: dict[str, Any],
    config: dict[str, Any],
    only_page_id: str | None = None,
) -> dict[str, Any]:
    ideas_count = int(config.get("ideas_per_page") or 2)
    target_pages = [p for p in pages if not only_page_id or p["id"] == only_page_id]
    global_signals = research_data.get("global_signals", [])
    page_signals_map = research_data.get("page_signals", {})
    seo_keywords_map = research_data.get("seo_keywords", {})

    results: list[dict[str, Any]] = []
    engine_used = "Offline Demo (Add free Gemini/Meta/Groq key in Settings for fresh AI ideas)"

    from concurrent.futures import ThreadPoolExecutor, as_completed
    from pathlib import Path
    history_path = Path(__file__).resolve().parent.parent / "data" / "history.json"
    try:
        history = json.loads(history_path.read_text(encoding="utf-8")) if history_path.exists() else {}
    except Exception:
        history = {}

    for page in target_pages:
        pid = page["id"]
        sigs = page_signals_map.get(pid, [])
        kws = seo_keywords_map.get(pid, [])
        past_titles = list(history.get(pid, []))

        # Split large requests (e.g. 10 ideas) into parallel batches of 2 so LLM output never truncates
        batch_sizes: list[int] = []
        rem = max(1, ideas_count)
        while rem > 0:
            take = min(2, rem)
            batch_sizes.append(take)
            rem -= take

        ideas: list[dict[str, Any]] = []
        if len(batch_sizes) == 1:
            prompt = _build_llm_prompt(page, global_rules, sigs, global_signals, batch_sizes[0], past_titles=past_titles, seo_keywords=kws)
            batch_ideas, used_label = _call_llm_ideas(prompt, config)
            if batch_ideas:
                engine_used = used_label
                ideas.extend(batch_ideas)
        else:
            with ThreadPoolExecutor(max_workers=min(5, len(batch_sizes))) as pool:
                futs = []
                for b_idx, b_size in enumerate(batch_sizes):
                    batch_note = past_titles + [f"Batch {b_idx + 1}: pick completely distinct angles from other batches"]
                    p_str = _build_llm_prompt(page, global_rules, sigs, global_signals, b_size, past_titles=batch_note, seo_keywords=kws)
                    futs.append(pool.submit(_call_llm_ideas, p_str, config))
                for fut in as_completed(futs):
                    try:
                        batch_ideas, used_label = fut.result()
                        if batch_ideas:
                            engine_used = used_label
                            ideas.extend(batch_ideas)
                    except Exception:
                        continue

        # Deduplicate by title
        seen_t: set[str] = set()
        unique_ideas: list[dict[str, Any]] = []
        for it in ideas:
            t_key = (it.get("title") or "").strip().lower()
            if t_key and t_key not in seen_t:
                seen_t.add(t_key)
                unique_ideas.append(it)
        ideas = unique_ideas[:ideas_count]

        fallback_used = False
        page_engine = engine_used
        if ideas:
            history[pid] = (history.get(pid, []) + [i.get("title", "") for i in ideas if i.get("title")])[-80:]
        else:
            fallback_used = True
            page_engine = "Offline Fallback Template"
            ideas = _fallback_ideas(page, sigs or global_signals, ideas_count)

        results.append({
            "page_id": pid,
            "page_name": page["name"],
            "handles": page.get("handles", {}),
            "slots": page.get("slots", []),
            "signals_count": len(sigs),
            "fallback_used": fallback_used,
            "engine": page_engine,
            "ideas": ideas,
        })

    try:
        history_path.write_text(json.dumps(history, indent=2, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "engine": engine_used,
        "research": research_data,
        "pages": results,
    }
