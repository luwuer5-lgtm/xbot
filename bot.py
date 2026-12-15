"""xbot: Playwright 版 X 机器人（回复 @提及、点赞、发帖），每日限量。
环境变量见 .env.example。"""
import asyncio, json, os, random, re, time, datetime, threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from playwright.async_api import async_playwright
from openai import OpenAI

E = os.environ.get
X_COOKIE = E("X_COOKIE", "").strip().strip("'\"")
LLM = OpenAI(base_url=E("LLM_BASE_URL", "https://api.groq.com/openai/v1"), api_key=E("LLM_API_KEY", ""))
MODEL = E("LLM_MODEL", "openai/gpt-oss-120b")
PERSONA = E("PERSONA", "你是一个友好、简短、真诚的中文用户，说话自然，不推销，不谈政治。")
MAX_LIKES = int(E("MAX_LIKES", "10"))
MAX_REPLIES = int(E("MAX_REPLIES", "5"))
MAX_POSTS = int(E("MAX_POSTS", "2"))
LOOP_MIN = int(E("LOOP_MINUTES", "45"))
ACTIVE = E("ACTIVE_HOURS", "9-23")   # 本地时区小时
TZ_OFFSET = int(E("TZ_OFFSET", "8"))
DRY_RUN = E("DRY_RUN", "0") == "1"
STATE_FILE = E("STATE_FILE", "/data/state.json" if os.path.isdir("/data") else "state.json")
UA = E("USER_AGENT", "Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
STATUS = {"started": time.time(), "last": "启动中"}

def log(*a):
    msg = " ".join(str(x) for x in a)
    STATUS["last"] = msg
    print(datetime.datetime.now().strftime("%m-%d %H:%M:%S"), msg, flush=True)

def now_local():
    return datetime.datetime.utcnow() + datetime.timedelta(hours=TZ_OFFSET)

def load_state():
    try:
        s = json.load(open(STATE_FILE))
    except Exception:
        s = {}
    today = now_local().strftime("%Y-%m-%d")
    if s.get("day") != today:
        s.update(day=today, likes=0, replies=0, posts=0)
    s.setdefault("seen", [])
    return s

def save_state(s):
    s["seen"] = s["seen"][-2000:]
    json.dump(s, open(STATE_FILE, "w"), ensure_ascii=False)

def parse_cookies(raw):
    out = []
    for part in raw.split(";"):
        if "=" not in part:
            continue
        k, v = part.strip().split("=", 1)
        if not k or k == "g_state":
            continue
        out.append({"name": k, "value": v, "domain": ".x.com", "path": "/", "secure": True,
                    "httpOnly": k in ("auth_token",), "sameSite": "None"})
    return out

def ask(prompt, max_tokens=200):
    r = LLM.chat.completions.create(model=MODEL, max_tokens=max_tokens, temperature=0.8,
        messages=[{"role": "system", "content": PERSONA}, {"role": "user", "content": prompt}])
    return (r.choices[0].message.content or "").strip()

def clean(t):
    t = re.sub(r"<think>.*?</think>", "", t, flags=re.S).strip().strip('"“”')
    return t[:270]

async def pause(a=3, b=8):
    await asyncio.sleep(random.uniform(a, b))

async def tweets_on(page, url, n=15):
    await page.goto(url, wait_until="domcontentloaded")
    await pause(5, 8)
    for _ in range(2):
        await page.mouse.wheel(0, 1500); await pause(2, 4)
    items = []
    for art in (await page.query_selector_all('article[data-testid="tweet"]'))[:n]:
        link = await art.query_selector('a[href*="/status/"]')
        txt = await art.query_selector('[data-testid="tweetText"]')
        if not link:
            continue
        href = await link.get_attribute("href")
        m = re.search(r"/status/(\d+)", href or "")
        if m:
            items.append({"id": m.group(1), "url": "https://x.com" + href.split("?")[0],
                          "text": (await txt.inner_text()) if txt else "", "el": art})
    return items

async def logged_in(page):
    await page.goto("https://x.com/home", wait_until="domcontentloaded")
    await pause(5, 8)
    if "login" in page.url or "logout" in page.url:
        return False
    return await page.query_selector('[data-testid="SideNav_NewTweet_Button"], [data-testid="AppTabBar_Home_Link"]') is not None

async def do_likes(page, s):
    if s["likes"] >= MAX_LIKES:
        return
    for t in await tweets_on(page, "https://x.com/home"):
        if s["likes"] >= MAX_LIKES:
            break
        key = "L" + t["id"]
        if key in s["seen"] or not t["text"]:
            continue
        s["seen"].append(key)
        ans = clean(ask(f"这条推文你会点赞吗？只回答 是 或 否。\n推文：{t['text'][:500]}", 10))
        if "是" not in ans:
            continue
        btn = await t["el"].query_selector('[data-testid="like"]')
        if btn:
            if not DRY_RUN:
                await btn.click()
            s["likes"] += 1; save_state(s)
            log("点赞", t["url"]); await pause(20, 60)

async def do_replies(page, s):
    if s["replies"] >= MAX_REPLIES:
        return
    for t in await tweets_on(page, "https://x.com/notifications/mentions", 10):
        if s["replies"] >= MAX_REPLIES:
            break
        key = "R" + t["id"]
        if key in s["seen"] or not t["text"]:
            continue
        s["seen"].append(key); save_state(s)
        reply = clean(ask(f"有人在 X 上提到你，请用一两句话自然回复（不超过 100 字，不加引号）：\n{t['text'][:500]}"))
        if not reply:
            continue
        await page.goto(t["url"], wait_until="domcontentloaded"); await pause(4, 7)
        box = await page.query_selector('[data-testid="tweetTextarea_0"]')
        if not box:
            continue
        await box.click(); await page.keyboard.type(reply, delay=random.randint(40, 90)); await pause(2, 4)
        btn = await page.query_selector('[data-testid="tweetButtonInline"], [data-testid="tweetButton"]')
        if btn and not DRY_RUN:
            await btn.click()
        s["replies"] += 1; save_state(s)
        log("回复", t["url"], reply); await pause(60, 180)

async def do_post(page, s):
    if s["posts"] >= MAX_POSTS or random.random() > 0.5:
        return
    text = clean(ask(f"写一条自然的中文推文（不超过 120 字，不加话题标签，不加引号），今天是 {now_local():%m月%d日}。"))
    if not text:
        return
    await page.goto("https://x.com/compose/post", wait_until="domcontentloaded"); await pause(4, 7)
    box = await page.query_selector('[data-testid="tweetTextarea_0"]')
    if not box:
        log("找不到发帖输入框"); return
    await box.click(); await page.keyboard.type(text, delay=random.randint(40, 90)); await pause(2, 4)
    btn = await page.query_selector('[data-testid="tweetButton"]')
    if btn and not DRY_RUN:
        await btn.click()
    s["posts"] += 1; save_state(s)
    log("发帖", text)

def in_active_hours():
    a, b = (int(x) for x in ACTIVE.split("-"))
    return a <= now_local().hour < b

async def main():
    if not X_COOKIE or "auth_token" not in X_COOKIE:
        log("缺少 X_COOKIE（需含 auth_token 和 ct0）"); return
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True, args=["--no-sandbox", "--disable-dev-shm-usage"])
        ctx = await browser.new_context(user_agent=UA, locale="zh-CN", viewport={"width": 1280, "height": 900})
        await ctx.add_cookies(parse_cookies(X_COOKIE))
        page = await ctx.new_page()
        while True:
            try:
                if not in_active_hours():
                    log("休息时段"); await asyncio.sleep(1800); continue
                if not await logged_in(page):
                    log("cookie 失效或未登录，请重新取 cookie 更新 X_COOKIE"); await asyncio.sleep(3600); continue
                s = load_state()
                tasks = [do_replies, do_likes, do_post]; random.shuffle(tasks)
                for f in tasks:
                    await f(page, s); await pause(10, 30)
                log(f"本轮完成：今日 点赞{s['likes']}/{MAX_LIKES} 回复{s['replies']}/{MAX_REPLIES} 发帖{s['posts']}/{MAX_POSTS}")
            except Exception as e:
                log("出错：", repr(e)[:300])
            await asyncio.sleep(LOOP_MIN * 60 * random.uniform(0.7, 1.3))

class H(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200); self.send_header("Content-Type", "text/plain; charset=utf-8"); self.end_headers()
        self.wfile.write(f"xbot ok\n{STATUS['last']}\n".encode())
    def log_message(self, *a): pass

if __name__ == "__main__":
    port = int(E("PORT", E("SERVER_PORT", "8080")))
    threading.Thread(target=lambda: HTTPServer(("0.0.0.0", port), H).serve_forever(), daemon=True).start()
    asyncio.run(main())
