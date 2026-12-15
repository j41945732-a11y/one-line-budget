"""이체·자산 내역 화면의 다크 모드·넓은 화면 확인용 스크린샷 (mock localStorage만 사용)."""
import json
import os
import subprocess
import sys
import time
import urllib.request

os.environ["LD_LIBRARY_PATH"] = "/workspace/work/libs/sysroot/usr/lib/x86_64-linux-gnu:" + os.environ.get("LD_LIBRARY_PATH", "")

from playwright.sync_api import sync_playwright

PORT = 8853
ROOT = "/workspace/work/one-line-budget-site"
SHOTS = "/workspace/downloads/one-line-budget-2026-12-15"
UA = ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 "
      "(KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1")


def seed():
    def j(v):
        return json.dumps(v, ensure_ascii=False)
    return {
        "acct:acc-kb": j({"id": "acc-kb", "name": "국민은행", "alias": "국민", "kind": "bank",
                          "opening": 500000, "color": "#2461E7", "created": 1}),
        "acct:acc-kb2": j({"id": "acc-kb2", "name": "케이뱅크", "alias": "케뱅", "kind": "bank",
                           "opening": 100000, "color": "#12945F", "created": 2}),
        "acct:acc-sv": j({"id": "acc-sv", "name": "청년 적금", "alias": "적금", "kind": "savings",
                          "opening": 300000, "color": "#8B5CF6", "created": 3, "excludeFromTotal": True}),
        "tx:t1": j({"id": "t1", "name": "치킨", "amount": 20000, "type": "out", "cat": "food",
                    "date": "2026-12-14", "time": "20:30", "created": 1001, "accountId": "acc-kb"}),
        "trf:a1": j({"id": "a1", "type": "transfer", "from": "acc-kb", "to": "acc-kb2", "amount": 50000,
                     "memo": "생활비", "date": "2026-12-15", "time": "12:10", "created": 9}),
        "budget:2026-12": "400000",
        "theme": "dark",
        "meta.startedAt": "2026-12-01",
    }


def main():
    srv = subprocess.Popen([sys.executable, "-m", "http.server", str(PORT), "--bind", "127.0.0.1"],
                           cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(1.2)
    os.makedirs(SHOTS, exist_ok=True)
    url = "http://127.0.0.1:%d/index.html" % PORT
    errs = []
    try:
        urllib.request.urlopen(url, timeout=5).read()
        with sync_playwright() as p:
            b = p.chromium.launch()
            # 1) 다크 모드 · 아이폰 크기
            ctx = b.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2,
                                is_mobile=True, has_touch=True, user_agent=UA,
                                locale="ko-KR", timezone_id="Asia/Seoul")
            page = ctx.new_page()
            page.on("pageerror", lambda e: errs.append("pageerror: " + str(e)))
            page.on("console", lambda m: errs.append("console.error: " + m.text) if m.type == "error" else None)
            page.goto(url, wait_until="load")
            page.evaluate("""(d) => { localStorage.clear();
                Object.keys(d).forEach(k => localStorage.setItem(k, d[k])); }""", seed())
            page.reload(wait_until="load")
            page.wait_for_timeout(900)

            page.click('[data-tab="fixed"]')
            page.wait_for_timeout(500)
            page.screenshot(path=SHOTS + "/08-dark-asset-tab.png")
            page.click('#acctRows [data-acct-view="acc-kb"]')
            page.wait_for_timeout(600)
            page.screenshot(path=SHOTS + "/09-dark-bank-history.png")
            page.evaluate("document.querySelector('#acctViewList [data-trf]').click()")
            page.wait_for_timeout(500)
            page.screenshot(path=SHOTS + "/10-dark-transfer-detail.png")
            page.evaluate("document.querySelector('[data-sheet=\"trfview\"] .sheet-x').click()")
            page.wait_for_timeout(300)

            page.click("#menuBtn")
            page.wait_for_timeout(450)
            page.click('[data-dw-sheet="menu"]')
            page.wait_for_timeout(550)
            page.click('[data-menu="acct"]')
            page.wait_for_timeout(600)
            page.screenshot(path=SHOTS + "/11-dark-settings-assets.png")
            ctx.close()

            # 2) 넓은 화면(태블릿)
            ctx2 = b.new_context(viewport={"width": 820, "height": 1100}, device_scale_factor=2,
                                 locale="ko-KR", timezone_id="Asia/Seoul")
            pg = ctx2.new_page()
            pg.on("pageerror", lambda e: errs.append("pageerror: " + str(e)))
            pg.goto(url, wait_until="load")
            pg.evaluate("""(d) => { localStorage.clear();
                Object.keys(d).forEach(k => localStorage.setItem(k, d[k])); }""", seed())
            pg.reload(wait_until="load")
            pg.wait_for_timeout(900)
            pg.click('[data-tab="fixed"]')
            pg.wait_for_timeout(500)
            pg.click('#acctRows [data-acct-view="acc-kb2"]')
            pg.wait_for_timeout(600)
            pg.screenshot(path=SHOTS + "/12-wide-bank-history.png")
            ctx2.close()
            b.close()
    finally:
        srv.terminate()
    print("ERRORS:", errs)
    print("SHOTS:", SHOTS)


if __name__ == "__main__":
    main()
