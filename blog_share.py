"""Zajednički deo za Bluesky i Tumblr bota: kad izađe novi blog post, jednom se objavi link ka njemu.
Ništa se ne pamti u fajlu: bot pre objave proverava da li je taj link već na profilu."""
import datetime
import glob
import html
import os
import re

SITE = "https://petzzz.world"
MAX_AGE_DAYS = 4          # deli samo postove iz poslednja 4 dana
SALES_RE = re.compile(r"\b(stickers?|t-shirts?|hoodies?|shop|browse|apparel|designs?|gear|merch)\b", re.I)


def _meta(page, name):
    m = re.search(rf'<meta (?:name|property)="{re.escape(name)}" content="([^"]*)"', page)
    return html.unescape(m.group(1)).strip() if m else ""


def recent_posts(today=None):
    """Noviji postovi koje Google sme da indeksira, najnoviji prvi."""
    today = today or datetime.date.today()
    out = []
    for path in glob.glob("blog/*.html"):
        with open(path, encoding="utf-8") as f:
            page = f.read()
        try:
            date = datetime.date.fromisoformat(_meta(page, "article:published_time")[:10])
        except ValueError:
            continue
        if not 0 <= (today - date).days <= MAX_AGE_DAYS or "noindex" in _meta(page, "robots"):
            continue
        slug = os.path.basename(path)[:-5]
        desc = _meta(page, "description")
        info = " ".join(s for s in re.split(r"(?<=[.!?])\s+", desc) if not SALES_RE.search(s))
        img = f"blog/images/{slug}.jpg"
        animal = _meta(page, "petzzz:animal")
        out.append({
            "slug": slug, "date": date, "url": f"{SITE}/blog/{slug}.html", "title": _meta(page, "og:title"),
            "description": desc, "info": info, "image": img if os.path.exists(img) else None,
            "tags": [t for t in (re.sub(r"[^A-Za-z0-9]", "", animal.title()), "Animals", "AnimalFacts") if t],
        })
    return sorted(out, key=lambda p: (p["date"], p["slug"]), reverse=True)


def next_post_to_share(profile_text):
    """Najnoviji post čiji link još nije na profilu. profile_text = poslednje objave kao tekst."""
    for p in recent_posts():
        if p["slug"] + ".html" not in profile_text:
            return p
    return None
