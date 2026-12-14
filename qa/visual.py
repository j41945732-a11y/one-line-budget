"""시각 확인용 스크린샷: 드로어(증가/감소), 각 시트, 다크 모드, 넓은 화면."""
import json
import os
import subprocess
import sys
import time
import urllib.request

os.environ["LD_LIBRARY_PATH"] = "/workspace/work/libs/sysroot/usr/lib/x86_64-linux-gnu:" + os.environ.get("LD_LIBRARY_PATH", "")

from playwright.sync_api import sync_playwright

PORT = 8807
ROOT = "/workspace/work/one-line-budget-site"
SHOTS = "/workspace/downloads/one-line-budget-2026-12-14"
UA = ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 "
      "(KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1")


def seed(mode):
    rows = [
        ("t1", "알바", 300000, "in", "income", "2026-12-14", "09:00"),
        ("t2", "치킨", 20000, "out", "food", "2026-12-14", "20:30"),
        ("t3", "버스", 1500, "out", "transport", "2026-12-13", "08:10"),
        ("t4", "스터디카페", 8000, "out", "fun", "2026-12-11", "19:00"),
        ("t5", "편의점", 4200, "out", "food", "2026-12-08", "21:40"),
        ("t6", "교재", 32000, "out", "life", "2026-12-02", "13:00"),
        ("t7", "치킨", 18000, "out", "food", "2026-11-20", "20:00"),
        ("t8", "버스", 3000, "out", "transport", "2026-11-14", "08:00"),
        ("t9", "옷", 45000, "out", "shop", "2026-11-10", "18:00"),
        ("t10", "커피", 4000, "out", "food", "2026-11-05", "10:00"),
    ]
    if mode == "down":  # 지난달보다 적게 쓴 달
        rows = [r for r in rows if r[0] not in ("t2", "t4")]
        rows.append(("t11", "옷", 90000, "out", "shop", "2026-11-06", "12:00"))
        rows.append(("t12", "교재", 70000, "out", "life", "2026-11-07", "12:00"))
    data = {
        "acct:acc-kb": json.dumps({"id": "acc-kb", "name": "국민은행", "alias": "국민", "kind": "bank",
                                   "opening": 500000, "color": "#2461E7"}, ensure_ascii=False),
        "budget:2026-12": "400000",
        "loan:ln-1": json.dumps({"id": "ln-1", "dir": "lend", "name": "손기택", "amount": 18000,
                                 "date": "2026-12-05", "accountId": "acc-kb", "settled": False, "created": 1},
                                ensure_ascii=False),
        "meta.startedAt": "2026-12-01",
        "cats:u_cafe": json.dumps({"id": "u_cafe", "name": "카페", "type": "out", "emoji": "☕",
                                   "color": "#8B5CF6", "created": 2}, ensure_ascii=False),
    }
    for i, (tid, name, amt, typ, cat, date, hm) in enumerate(rows):
        data["tx:" + tid] = json.dumps({"id": tid, "name": name, "amount": amt, "type": typ, "cat": cat,
                                        "date": date, "time": hm, "created": 1000 + i,
                                        "accountId": "acc-kb"}, ensure_ascii=False)
    return data


def load(page, data):
    page.evaluate("""(d) => { localStorage.clear();
        Object.keys(d).forEach(k => localStorage.setItem(k, d[k])); }""", data)
    page.reload(wait_until="load")
    page.wait_for_timeout(900)


def main():
    srv = subprocess.Popen([sys.executable, "-m", "http.server", str(PORT), "--bind", "127.0.0.1"],
                           cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(1.2)
    errs = []
    try:
        urllib.request.urlopen("http://127.0.0.1:%d/index.html" % PORT, timeout=5).read()
        with sync_playwright() as p:
            b = p.chromium.launch()
            ctx = b.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2,
                                is_mobile=True, has_touch=True, user_agent=UA,
                                locale="ko-KR", timezone_id="Asia/Seoul")
            page = ctx.new_page()
            page.on("pageerror", lambda e: errs.append(str(e)))
            page.on("console", lambda m: errs.append("console." + m.type + ": " + m.text) if m.type == "error" else None)
            page.goto("http://127.0.0.1:%d/index.html" % PORT, wait_until="load")

            load(page, seed("up"))
            page.click("#menuBtn"); page.wait_for_timeout(650)
            page.screenshot(path=SHOTS + "/20-drawer-up.png")
            page.mouse.click(370, 500); page.wait_for_timeout(400)

            load(page, seed("down"))
            page.click("#menuBtn"); page.wait_for_timeout(650)
            print("DOWN CMP:", page.evaluate("document.querySelector('#dwCmp').innerText"))
            page.screenshot(path=SHOTS + "/21-drawer-down.png")
            page.mouse.click(370, 500); page.wait_for_timeout(400)

            # 각 시트
            for sel, name, sheet in [('[data-dw-sheet="notify"]', "notify", "notify"),
                                      ('[data-dw-sheet="menu"]', "settings", "menu"),
                                      ('[data-dw-sheet="help"]', "help", "help"),
                                      ('[data-dw-sheet="about"]', "about", "about")]:
                page.click("#menuBtn"); page.wait_for_timeout(500)
                page.click(sel); page.wait_for_timeout(700)
                page.screenshot(path=SHOTS + "/22-sheet-%s.png" % name)
                page.click("[data-sheet=%s] .sheet-x" % sheet); page.wait_for_timeout(400)

            page.click("#menuBtn"); page.wait_for_timeout(500)
            page.click("#dwProfile"); page.wait_for_timeout(700)
            page.screenshot(path=SHOTS + "/23-sheet-profile.png")
            page.click("[data-sheet=profile] .sheet-x"); page.wait_for_timeout(400)

            # 다크: 홈 + 드로어 + 설정 시트
            page.evaluate("localStorage.setItem('theme','dark')")
            page.reload(wait_until="load"); page.wait_for_timeout(900)
            page.screenshot(path=SHOTS + "/24-home-dark.png")
            page.click("#menuBtn"); page.wait_for_timeout(650)
            page.screenshot(path=SHOTS + "/25-drawer-dark.png")
            page.click('[data-dw-sheet="menu"]'); page.wait_for_timeout(700)
            page.screenshot(path=SHOTS + "/26-settings-dark.png")
            page.click("[data-sheet=menu] .sheet-x"); page.wait_for_timeout(400)

            # 넓은 화면(태블릿/데스크톱)
            page2 = ctx.new_page()
            page2.set_viewport_size({"width": 900, "height": 800})
            page2.goto("http://127.0.0.1:%d/index.html" % PORT, wait_until="load")
            page2.wait_for_timeout(600)
            page2.click("#menuBtn"); page2.wait_for_timeout(650)
            print("WIDE drawer width:", page2.evaluate("Math.round(document.querySelector('#drawer').getBoundingClientRect().width)"))
            page2.screenshot(path=SHOTS + "/27-wide-drawer.png")

            b.close()
    finally:
        srv.terminate()
    print("ERRORS:", errs)


if __name__ == "__main__":
    main()
