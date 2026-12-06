import asyncio
import ipaddress
import json
import os
import socket
from pathlib import Path
from urllib.parse import urlparse
import httpx

from store import ROOT

def models():
    raw = os.environ.get("RESEARCH_MODELS", "[]")
    configured = json.loads(raw)
    if not isinstance(configured,list):
        raise ValueError("RESEARCH_MODELS must be a JSON list")
    available = []
    for item in configured:
        if not isinstance(item,dict):
            raise ValueError("Each RESEARCH_MODELS item must be an object")
        required = ("name","model","base_url","key_env")
        if any(not isinstance(item.get(key),str) or not item[key].strip() for key in required):
            raise ValueError("Each model requires name, model, base_url and key_env")
        if os.environ.get(item["key_env"]):
            available.append(item)
    return available

def ask(role, position, system, data, preferred=None):
    configs = [m for m in models() if role in m.get("roles", [role])]
    if preferred:
        configs = [m for m in configs if preferred in {m["name"],m["model"]}]
    if not configs:
        return None, "本地提取"
    selected = next((m for m in configs if m["model"] == preferred),None) if preferred else None
    if preferred and selected is None:
        raise ValueError("所选模型未配置或不支持当前任务")
    selected = selected or configs[position % len(configs)]
    response = httpx.post(selected["base_url"].rstrip("/") + "/chat/completions",
        headers={"Authorization": "Bearer " + os.environ[selected["key_env"]]},
        json={"model": selected["model"], "messages":[{"role":"system","content":system},
              {"role":"user","content":json.dumps(data,ensure_ascii=False)}]}, timeout=100)
    response.raise_for_status()
    content = response.json()["choices"][0]["message"]["content"].strip()
    if content.startswith("\x60\x60\x60"):
        content = content.split("\n", 1)[1].rsplit("\x60\x60\x60", 1)[0]
    return json.loads(content), selected["name"] + " / " + selected["model"]

def public_url(url):
    parsed = urlparse(url)
    if parsed.scheme not in {"https", "http"} or parsed.username or parsed.password or not parsed.hostname:
        raise ValueError("需要公开的 HTTP(S) 地址")
    for info in socket.getaddrinfo(parsed.hostname, parsed.port or 443, type=socket.SOCK_STREAM):
        if not ipaddress.ip_address(info[4][0]).is_global:
            raise ValueError("浏览器仅可访问公开网络")
    return url

def fetch_pdf(url, maximum=50 * 1024 * 1024):
    if not url:
        return None
    with httpx.Client(timeout=16, follow_redirects=False) as client:
        for _ in range(6):
            with client.stream("GET", public_url(url), headers={"User-Agent":"CloudResearch/1.0"}) as response:
                if response.is_redirect:
                    url = str(response.url.join(response.headers["location"]))
                    continue
                if response.status_code != 200:
                    return None
                buffer = bytearray()
                for chunk in response.iter_bytes():
                    buffer.extend(chunk)
                    if len(buffer) > maximum or (len(buffer) >= 5 and not buffer.startswith(b"%PDF-")):
                        return None
                return bytes(buffer) if buffer.startswith(b"%PDF-") else None
    return None

async def launch(playwright):
    channel = os.environ.get("RESEARCH_BROWSER_CHANNEL")
    if not channel and os.name == "nt":
        edge = Path("C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe")
        if edge.is_file():
            channel = "msedge"
    return await playwright.chromium.launch(channel=channel or None, headless=True)

async def attach(browser):
    context = await browser.new_context(viewport={"width":1120,"height":720}, accept_downloads=False,
                                       service_workers="block")
    allowed = {}
    async def route_handler(route):
        url = route.request.url
        host = urlparse(url).netloc
        if host not in allowed:
            try:
                await asyncio.to_thread(public_url, url)
                allowed[host] = True
            except (ValueError, OSError):
                allowed[host] = False
        if allowed[host]:
            await route.continue_()
        else:
            await route.abort()
    await context.route("**/*", route_handler)
    return await context.new_page()

async def browse(url, screenshot=None):
    from playwright.async_api import async_playwright
    await asyncio.to_thread(public_url, url)
    async with async_playwright() as p:
        browser = await launch(p)
        try:
            page = await attach(browser)
            await page.goto(url, wait_until="domcontentloaded", timeout=23000)
            if screenshot:
                await page.screenshot(path=str(screenshot), timeout=8000)
            links = await page.locator("a[href]").evaluate_all(
                "(links) => links.filter(a => /pdf|supplement|supporting|ancillary/i.test(a.href+' '+a.innerText)).slice(0,25).map(a=>({url:a.href,label:a.innerText.trim().slice(0,150)}))")
            return {"url":page.url,"title":await page.title(),"links":links}
        finally:
            await browser.close()
