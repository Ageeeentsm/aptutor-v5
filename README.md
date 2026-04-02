# Aptutor — Aptitude Test Prep Platform

GMAT · SHL · Watson-Glaser · 364 questions · AI Tutor

## Deploy to Render (FREE — recommended)

1. Push this repo to GitHub
2. Go to [render.com](https://render.com) → New → Web Service
3. Connect your GitHub repo
4. Settings are auto-detected from `render.yaml`
5. Add environment variable: `ANTHROPIC_API_KEY` = your key
6. Click Deploy → get a free live URL

## Run Locally

```bash
pip install flask gunicorn
python app.py
# Open http://localhost:5000
```

## Why NOT Vercel?

Vercel only supports Node.js serverless functions and static sites.
Aptutor is a Flask (Python) app with session state — it needs Render, Railway, or Fly.io.

## Free Hosting Alternatives

| Platform | Free Tier | Speed |
|----------|-----------|-------|
| **Render** | Yes (sleeps after 15min) | ⭐⭐⭐ Best |
| Railway | $5 credit free | ⭐⭐⭐ Fast |
| Fly.io | 3 free VMs | ⭐⭐⭐ Fast |
| PythonAnywhere | Yes | ⭐⭐ Slower |
