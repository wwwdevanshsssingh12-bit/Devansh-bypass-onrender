import re
import asyncio
import aiohttp
import logging
from urllib.parse import urlparse, quote_plus

logger = logging.getLogger("routing")

BYPASS_VIP = "https://api.bypass.vip/bypass?url="
KEYRBLX = "https://api.keyrblx.com/solve?url="
VALYSE = "https://api.valyse.best/bypass?url="

LINKVERTISE_DOMAINS = {
    "linkvertise.com", "link-to.net", "linkvertise.net",
    "up-to-down.net", "direct-link.net", "paste-drop.com",
    "sub2unlock.com", "sub2get.com", "sub4unlock.com",
    "exe.io", "oke.io", "fc.lc", "linkbucks.com",
    "bc.vc", "relationship.rs", "shrinkme.io",
    "shrink.pe", "shrinkforearn.in", "shrinkme.org",
    "earnow.online", "mgnet.me", "gplinks.co",
    "gplinks.in", "clk.ink", "adf.ly",
    "adfoc.us", "ad.fly", "bit.ly",
    "tinyurl.com", "cutt.ly",
}

PLATBOOST_DELTA_DOMAINS = {
    "platoboost.com", "delta.rip",
    "deltax.cc", "getdelta.co",
    "deltaroblox.com", "deltaexecutor.cc",
    "loot.link", "lootlabs.gg",
}

LOOTLABS_HYDROGEN_DOMAINS = {
    "lootlabs.gg", "loot.link",
    "hydrogen.sh", "hydrogenexploit.com",
    "gethydrogen.org", "valyse.gg",
    "valyse.best", "pastebin.com",
    "paste-drop.com", "paster.so",
    "rentry.co", "pastehere.xyz",
    "paste.ee",
}

PASTE_DOMAINS = {
    "pastebin.com", "paste-drop.com", "paster.so",
    "rentry.co", "pastehere.xyz", "paste.ee",
    "hastebin.com", "toptal.com",
}

ALL_SUPPORTED_DOMAINS = (
    LINKVERTISE_DOMAINS |
    PLATBOOST_DELTA_DOMAINS |
    LOOTLABS_HYDROGEN_DOMAINS |
    PASTE_DOMAINS
)

REQUEST_TIMEOUT = aiohttp.ClientTimeout(total=30)


def _get_domain(url: str) -> str:
    try:
        parsed = urlparse(url)
        host = parsed.netloc.lower()
        host = re.sub(r"^www\.", "", host)
        return host
    except Exception:
        return ""


def _classify_url(url: str) -> str:
    domain = _get_domain(url)
    if domain in PASTE_DOMAINS:
        return "paste"
    if domain in PLATBOOST_DELTA_DOMAINS:
        return "platboost_delta"
    if domain in LOOTLABS_HYDROGEN_DOMAINS:
        return "lootlabs_hydrogen"
    if domain in LINKVERTISE_DOMAINS:
        return "linkvertise"
    if "linkvertise" in domain or "sub2" in domain or "sub4" in domain:
        return "linkvertise"
    if "delta" in domain or "platoboost" in domain:
        return "platboost_delta"
    if "loot" in domain or "hydrogen" in domain:
        return "lootlabs_hydrogen"
    return "linkvertise"


async def _do_request(
    session: aiohttp.ClientSession,
    api_url: str,
    extra_headers: dict | None = None,
) -> str | None:
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/124.0.0.0 Safari/537.36"
        ),
        "Accept": "application/json, text/plain, */*",
        "Accept-Language": "en-US,en;q=0.9",
    }
    if extra_headers:
        headers.update(extra_headers)

    max_retries = 3
    backoff = 1.0
    for attempt in range(max_retries):
        try:
            async with session.get(
                api_url,
                headers=headers,
                timeout=REQUEST_TIMEOUT,
                ssl=False,
            ) as resp:
                if resp.status == 429:
                    wait = backoff * (2 ** attempt)
                    logger.warning("Rate-limited by %s; retrying in %.1fs", api_url, wait)
                    await asyncio.sleep(wait)
                    continue
                if resp.status != 200:
                    text = await resp.text()
                    logger.warning("Non-200 from %s: %d %s", api_url, resp.status, text[:200])
                    return None
                content_type = resp.headers.get("Content-Type", "")
                if "json" in content_type:
                    data = await resp.json(content_type=None)
                    for key in ("result", "url", "bypass", "link", "data", "success"):
                        if isinstance(data, dict) and key in data:
                            val = data[key]
                            if isinstance(val, str) and val.startswith("http"):
                                return val
                    return str(data) if data else None
                text = await resp.text()
                text = text.strip()
                if text.startswith("http"):
                    return text
                return None
        except asyncio.TimeoutError:
            logger.warning("Timeout on attempt %d for %s", attempt + 1, api_url)
        except aiohttp.ClientError as exc:
            logger.warning("Client error on attempt %d: %s", attempt + 1, exc)
        if attempt < max_retries - 1:
            await asyncio.sleep(backoff * (2 ** attempt))
    return None


async def _bypass_paste(url: str, session: aiohttp.ClientSession) -> str | None:
    domain = _get_domain(url)
    parsed = urlparse(url)
    path = parsed.path

    if domain == "pastebin.com":
        raw_path = path.replace("/", "/raw/", 1) if not path.startswith("/raw/") else path
        raw_url = f"https://pastebin.com{raw_path}"
    elif domain == "paste-drop.com":
        raw_url = url.rstrip("/") + "/raw"
    elif domain == "paster.so":
        raw_url = url.rstrip("/") + "/raw"
    else:
        raw_url = url

    try:
        async with session.get(
            raw_url,
            headers={"User-Agent": "Mozilla/5.0"},
            timeout=REQUEST_TIMEOUT,
            ssl=False,
        ) as resp:
            if resp.status == 200:
                return await resp.text()
    except Exception as exc:
        logger.warning("Paste fetch failed for %s: %s", raw_url, exc)
    return None


async def route(url: str) -> dict:
    url = url.strip()
    link_type = _classify_url(url)
    encoded = quote_plus(url)

    async with aiohttp.ClientSession() as session:
        result = None
        api_used = None

        if link_type == "paste":
            result = await _bypass_paste(url, session)
            api_used = "Paste Fetcher"

        elif link_type == "platboost_delta":
            api_url = f"{KEYRBLX}{encoded}"
            result = await _do_request(session, api_url, extra_headers={
                "X-Requested-With": "XMLHttpRequest",
                "Origin": "https://platoboost.com",
                "Referer": "https://platoboost.com/",
            })
            api_used = "KeyRBLX (MITM)"

        elif link_type == "lootlabs_hydrogen":
            api_url = f"{VALYSE}{encoded}"
            result = await _do_request(session, api_url)
            api_used = "Valyse"

        else:
            api_url = f"{BYPASS_VIP}{encoded}"
            result = await _do_request(session, api_url, extra_headers={
                "Cache-Control": "no-cache",
                "Pragma": "no-cache",
            })
            api_used = "Bypass.vip"

        if result:
            return {
                "success": True,
                "result": result,
                "link_type": link_type,
                "api_used": api_used,
            }
        return {
            "success": False,
            "result": None,
            "link_type": link_type,
            "api_used": api_used,
            "error": "All bypass attempts failed or timed out.",
        }


def get_all_supported_domains() -> list[str]:
    return sorted(ALL_SUPPORTED_DOMAINS)
