import os,json,time,pathlib
from playwright.sync_api import sync_playwright
PENDING=pathlib.Path(os.getenv('PENDING_TG_PATH','pending_tg.json'))
def main():
    with sync_playwright() as pw:
        _proxy=os.getenv('BROWSER_PROXY','').strip()
        ctx=pw.chromium.launch_persistent_context(os.getenv('TG_PROFILE_DIR','./tg_profile'),headless=True,channel='chromium',proxy=({'server':_proxy} if _proxy else None),args=['--no-sandbox'])
        page=ctx.pages[0] if ctx.pages else ctx.new_page()
        page.goto('https://web.telegram.org/a/',wait_until='domcontentloaded',timeout=60000)
        page.wait_for_timeout(6000)
        print('[TG] 页面',page.url,flush=True)
        while True:
            if PENDING.exists():
                try:
                    d=json.loads(PENDING.read_text()); PENDING.unlink()
                    print('[TG] 收到后台登录提交',flush=True)
                    if d.get('phone') and not d.get('code'):
                        # click log in by phone if present
                        for t in ['Log in by phone Number','使用手机号登录','Log in by phone']:
                            try: page.get_by_text(t).first.click(timeout=2000); break
                            except Exception: pass
                        page.wait_for_timeout(1500)
                        page.keyboard.press('Escape'); page.wait_for_timeout(800); inputs=page.locator('input:not([type=checkbox])'); inp=inputs.nth(inputs.count()-1); inp.fill(d['phone'],timeout=5000)
                        page.keyboard.press('Enter'); page.wait_for_timeout(4000)
                        print('[TG] 已填手机号，等待验证码',page.url,flush=True)
                    elif d.get('code'):
                        page.keyboard.type(d['code']); page.wait_for_timeout(4000)
                        if d.get('password'):
                            try:
                                page.locator('input[type=password]').first.fill(d['password']); page.keyboard.press('Enter')
                            except Exception: pass
                            page.wait_for_timeout(4000)
                        print('[TG] 已填验证码',page.url,page.title(),flush=True)
                except Exception as e:
                    print('[TG] 登录处理失败',e,flush=True)
            time.sleep(5)
if __name__=='__main__': main()
