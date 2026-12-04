# Researcher (Public Template)

24/7 \$0/month internet-wide trend research + pinpoint AI video Master Prompt generator & SEO pack builder, with a standalone Windows `.exe` (`Researcher.exe`).

> Edit `data/pages.json` with your own pages, niches, rules, and prompt formats before running.

## Features
- **Internet-Wide Research:** Google Trends, Google News, Reddit, Hacker News, Wikipedia Most-Read, live YouTube & Google Autocomplete, plus optional YouTube Data API v3 & Apify (TikTok/IG/FB/X).
- **Multi-AI Failover:** Gemini (free tier + live web search), Groq (free tier), Meta Model API, and OpenAI.
- **Interactive SEO Inspector:** Click any title or caption to inspect its SEO score against live autocomplete keywords.
- **24/7 Cloud Automation:** Runs daily via GitHub Actions (`.github/workflows/overnight.yml`) and syncs straight into `Researcher.exe`.

## Quick Start
```powershell
python src/app.py
```

## Build Windows `.exe`
```powershell
powershell -ExecutionPolicy Bypass -File build_exe.ps1
```
Output: `dist\Researcher.exe`
