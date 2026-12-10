"""Static first-load data and responsive publisher-hosted news thumbnails."""

from html import escape
import json
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

# Only resize endpoints whose width parameters are supported. Signed/unknown URLs
# stay untouched; the browser always has the original as a fallback.
IMAGE_WIDTHS = (480, 800)
IMAGE_SIZES = ("(max-width: 640px) calc(100vw - 34px), "
               "(max-width: 1000px) calc((100vw - 54px) / 2), "
               "(max-width: 1240px) calc((100vw - 72px) / 3), 390px")


def responsive_variants(url: str) -> dict:
    """Return width -> URL for supported publisher CDNs, without rehosting images."""
    try:
        parsed = urlsplit(url)
    except ValueError:
        return {}
    if parsed.scheme != "https" or parsed.username or parsed.password:
        return {}
    params = dict(parse_qsl(parsed.query, keep_blank_values=True))
    host = parsed.hostname
    if host == "g.foolcdn.com" and parsed.path == "/image/" and params.get("op") == "resize":
        width_key, height_key = "w", None
    elif host == "cdn.benzinga.com" and parsed.path.startswith("/files/images/"):
        width_key, height_key = "width", "height"
    elif host == "image.cnbcfm.com" and parsed.path.startswith("/api/v1/image/"):
        width_key, height_key = "w", "h"
    elif (host == "static.seekingalpha.com" and parsed.path.startswith("/cdn/s3/uploads/getty_images/")
          and params.get("io") == "getty-c-og"):
        return {str(w): urlunsplit(parsed._replace(query=urlencode(dict(params, io=f"getty-c-w{w}"))))
                for w in (480, 750)}  # this CDN supports these specific presets
    else:
        return {}

    try:
        original_width = int(params[width_key])
        original_height = int(params[height_key]) if height_key else None
        if original_width <= 0 or (height_key and original_height <= 0):
            return {}
    except (KeyError, ValueError):
        return {}
    variants = {}
    for w in IMAGE_WIDTHS:
        if w >= original_width:
            continue
        scaled = dict(params, **{width_key: str(w)})
        if height_key:
            scaled[height_key] = str(max(1, round(original_height * w / original_width)))
        variants[str(w)] = urlunsplit(parsed._replace(query=urlencode(scaled)))
    # Retain the original in srcset when the original isn't much larger than
    # the device's high-density target (avoids pointless upscaling).
    if variants and original_width <= IMAGE_WIDTHS[-1]:
        variants[str(original_width)] = url
    return variants


def add_image_variants(groups: list) -> None:
    for group in groups:
        variants = responsive_variants(group.get("image") or "")
        if variants:
            group["image_variants"] = variants


def first_ranked_image(groups: list) -> tuple[dict, int] | None:
    """Match the client's default Top ordering and first row (max three cards)."""
    pool = sorted(groups, key=lambda g: (-g["size"], -len(g["symbols"]), -g["latest_ts"]))
    prev = None
    for position in range(min(3, len(pool))):
        idx = next((i for i, g in enumerate(pool) if (g["primary"].get("source") or "").lower() != prev), 0)
        g = pool.pop(idx)
        prev = (g["primary"].get("source") or "").lower()
        if (g.get("image") or "").startswith("https://"):
            return g, position
    return None


def embed_initial_data(html: str, news: dict, market: dict, reports: dict | None = None) -> str:
    """Keep the first render synchronous (and the JSON endpoints for refreshes).

    Escape '<' in JSON so publisher-controlled text cannot terminate the script.
    """
    initial = json.dumps({"news": news, "market": market, "reports": reports or {}},
                         ensure_ascii=False, separators=(",", ":")).replace("<", r"\u003c")
    # No duplicate responsive candidate request: the preload and <img> share the same sizes.
    first = first_ranked_image(news["groups"])
    preload = ""
    if first:
        group, position = first
        media = ["", ' media="(min-width: 641px)"', ' media="(min-width: 1001px)"'][position]
        variants = group.get("image_variants", {})
        if variants:
            srcset = ", ".join(f"{url} {w}w" for w, url in variants.items())
            preload = (f'<link rel="preload" as="image" imagesrcset="{escape(srcset, quote=True)}" '
                       f'imagesizes="{IMAGE_SIZES}" fetchpriority="high" referrerpolicy="no-referrer"{media}>')
        else:
            preload = (f'<link rel="preload" as="image" href="{escape(group["image"], quote=True)}" '
                       f'fetchpriority="high" referrerpolicy="no-referrer"{media}>')
    return html.replace("<!-- INITIAL_IMAGE_PRELOAD -->", preload).replace(
        '<script type="application/json" id="initial-data">{}</script>',
        f'<script type="application/json" id="initial-data">{initial}</script>', 1)
