"""빚 자연어 등록 + 스와이프 제스처 테스트 (mock 데이터만 사용)."""
import json
import os
import subprocess
import sys
import time
import urllib.request

os.environ["LD_LIBRARY_PATH"] = "/workspace/work/libs/sysroot/usr/lib/x86_64-linux-gnu:" + os.environ.get("LD_LIBRARY_PATH", "")

from playwright.sync_api import sync_playwright

PORT = 8801
ROOT = "/workspace/work/one-line-budget-site"
SHOTS = "/workspace/downloads/one-line-budget-2026-12-14"
UA = ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 "
      "(KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1")


def seed():
    data = {
        "acct:acc-kb": json.dumps({"id": "acc-kb", "name": "국민은행", "alias": "국민", "kind": "bank",
                                   "opening": 500000, "color": "#2461E7"}, ensure_ascii=False),
        "acct:acc-toss": json.dumps({"id": "acc-toss", "name": "토스뱅크", "alias": "토스", "kind": "bank",
                                     "opening": 80000, "color": "#12945F"}, ensure_ascii=False),
        "budget:2026-12": "400000",
        "loan:ln-1": json.dumps({"id": "ln-1", "dir": "lend", "name": "손기택", "amount": 18000,
                                 "date": "2026-12-05", "accountId": "acc-kb", "settled": False, "created": 1},
                                ensure_ascii=False),
        "meta.startedAt": "2026-12-01",
    }
    tx = [("t1", "알바", 300000, "in", "income", "2026-12-14", "09:00"),
          ("t2", "치킨", 20000, "out", "food", "2026-12-14", "20:30")]
    for i, (tid, name, amt, typ, cat, date, hm) in enumerate(tx):
        data["tx:" + tid] = json.dumps({"id": tid, "name": name, "amount": amt, "type": typ, "cat": cat,
                                        "date": date, "time": hm, "created": 1000 + i,
                                        "accountId": "acc-kb" if typ == "in" else "acc-toss"}, ensure_ascii=False)
    return data


def loans(page):
    return page.evaluate("""() => Object.keys(localStorage).filter(k => k.startsWith('loan:'))
        .map(k => JSON.parse(localStorage.getItem(k)))""")


def acct_rows(page):
    return page.evaluate("""() => [...document.querySelectorAll('#acctRows .acct-row')].map(r => ({
        name: r.querySelector('.acct-name').textContent.trim(),
        bal: r.querySelector('.acct-bal').textContent.trim() }))""")


def set_input(page, text):
    page.fill("#entryInput", "")
    page.click("#entryInput")
    page.fill("#entryInput", text)
    page.wait_for_timeout(320)


def main():
    srv = subprocess.Popen([sys.executable, "-m", "http.server", str(PORT), "--bind", "127.0.0.1"],
                           cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(1.2)
    os.makedirs(SHOTS, exist_ok=True)
    errs = []
    try:
        urllib.request.urlopen("http://127.0.0.1:%d/index.html" % PORT, timeout=5).read()
        with sync_playwright() as p:
            b = p.chromium.launch()
            ctx = b.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2,
                                is_mobile=True, has_touch=True, user_agent=UA,
                                locale="ko-KR", timezone_id="Asia/Seoul")
            page = ctx.new_page()
            page.on("pageerror", lambda e: errs.append("pageerror: " + str(e)))
            page.on("console", lambda m: errs.append("console." + m.type + ": " + m.text) if m.type == "error" else None)
            page.goto("http://127.0.0.1:%d/index.html" % PORT, wait_until="load")
            page.evaluate("""(data) => { localStorage.clear();
                Object.keys(data).forEach(k => localStorage.setItem(k, data[k])); }""", seed())
            page.reload(wait_until="load")
            page.wait_for_timeout(800)

            cdp = ctx.new_cdp_session(page)

            def swipe(x0, y0, x1, y1, steps=10):
                cdp.send("Input.dispatchTouchEvent", {"type": "touchStart",
                        "touchPoints": [{"x": x0, "y": y0, "radiusX": 6, "radiusY": 6, "force": 1}]})
                for i in range(1, steps + 1):
                    x = x0 + (x1 - x0) * i / steps
                    y = y0 + (y1 - y0) * i / steps
                    cdp.send("Input.dispatchTouchEvent", {"type": "touchMove",
                            "touchPoints": [{"x": x, "y": y, "radiusX": 6, "radiusY": 6, "force": 1}]})
                    page.wait_for_timeout(18)
                cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})

            print("BASE ROWS:", json.dumps(acct_rows(page), ensure_ascii=False))
            print("BASE LOANS:", json.dumps(loans(page), ensure_ascii=False))

            # ---- 스와이프: 세로 스크롤은 드로어를 열지 않는다 ----
            before_scroll = page.evaluate("window.scrollY")
            swipe(200, 620, 205, 260, 12)
            page.wait_for_timeout(600)
            print("VERTICAL SWIPE -> drawer open?", page.evaluate("document.querySelector('#drawer').classList.contains('open')"),
                  "scrollY:", page.evaluate("window.scrollY"), "was", before_scroll)
            page.evaluate("window.scrollTo(0,0)")
            page.wait_for_timeout(400)

            # ---- 스와이프: 왼쪽→오른쪽으로 열기 (최근 내역 위에서) ----
            swipe(14, 690, 250, 695, 14)
            page.wait_for_timeout(700)
            print("RIGHT SWIPE -> drawer open?", page.evaluate("document.querySelector('#drawer').classList.contains('open')"),
                  "| left:", page.evaluate("Math.round(document.querySelector('#drawer').getBoundingClientRect().left)"),
                  "| sheet stayed closed:", page.evaluate("document.querySelector('#overlay').hidden"))
            page.screenshot(path=SHOTS + "/10-swipe-open.png")

            # ---- 스와이프: 오른쪽→왼쪽으로 닫기 ----
            swipe(300, 430, 30, 432, 14)
            page.wait_for_timeout(700)
            print("LEFT SWIPE -> closed?", page.evaluate("!document.querySelector('#drawer').classList.contains('open')"),
                  "| bodyLock:", page.evaluate("document.body.style.overflow"))

            # ---- 빌림 ----
            set_input(page, "손기택 2만 빌림")
            print("PREVIEW(빌림):", page.evaluate("document.querySelector('#preview').innerText.replace(/\\n/g,' ')"),
                  "| BTN:", page.evaluate("document.querySelector('#submitBtn').textContent"),
                  "| LINE:", page.evaluate("document.querySelector('#loanLine').innerText"))
            page.screenshot(path=SHOTS + "/11-preview-borrow.png")
            page.click("#submitBtn")
            page.wait_for_timeout(900)
            print("TOAST:", page.evaluate("document.querySelector('#toast').innerText"))
            print("AFTER BORROW LOANS:", json.dumps([{k: l[k] for k in ('dir', 'name', 'amount', 'accountId')} for l in loans(page)], ensure_ascii=False))
            page.click('[data-tab="fixed"]')
            page.wait_for_timeout(600)
            print("ROWS AFTER BORROW:", json.dumps(acct_rows(page), ensure_ascii=False))
            page.screenshot(path=SHOTS + "/12-acct-after-borrow.png")
            page.click('[data-tab="home"]')
            page.wait_for_timeout(500)

            # 되돌리기
            has_undo = page.evaluate("!!document.querySelector('#toast [data-undo]')")
            print("UNDO BUTTON:", has_undo)
            if has_undo:
                page.click("#undoBtn")
                page.wait_for_timeout(900)
                print("AFTER UNDO LOANS:", len(loans(page)), "| TOAST:", page.evaluate("document.querySelector('#toast').innerText"))
            page.click('[data-tab="fixed"]'); page.wait_for_timeout(500)
            print("ROWS AFTER UNDO:", json.dumps(acct_rows(page), ensure_ascii=False))
            page.click('[data-tab="home"]'); page.wait_for_timeout(400)

            # ---- 빌려줌 ----
            set_input(page, "손기택 2만 빌려줌")
            print("PREVIEW(빌려줌):", page.evaluate("document.querySelector('#preview').innerText.replace(/\\n/g,' ')"),
                  "| BTN:", page.evaluate("document.querySelector('#submitBtn').textContent"))
            page.screenshot(path=SHOTS + "/13-preview-lend.png")
            page.click("#submitBtn")
            page.wait_for_timeout(900)
            print("TOAST:", page.evaluate("document.querySelector('#toast').innerText"))
            print("LOANS:", json.dumps([{k: l[k] for k in ('dir', 'name', 'amount', 'accountId')} for l in loans(page)], ensure_ascii=False))
            page.click('[data-tab="fixed"]'); page.wait_for_timeout(600)
            print("ROWS AFTER LEND:", json.dumps(acct_rows(page), ensure_ascii=False))
            page.click('[data-tab="home"]'); page.wait_for_timeout(400)

            # ---- 빌려옴 / 빌렸 / 빌려줬 변형 ----
            set_input(page, "민수에게 1.8 빌려옴")
            print("PREVIEW(빌려옴):", page.evaluate("document.querySelector('#preview').innerText.replace(/\\n/g,' ')"))
            set_input(page, "주환 3만 빌렸")
            print("PREVIEW(빌렸):", page.evaluate("document.querySelector('#preview').innerText.replace(/\\n/g,' ')"))
            set_input(page, "민수 5천 빌려줬")
            print("PREVIEW(빌려줬):", page.evaluate("document.querySelector('#preview').innerText.replace(/\\n/g,' ')"))
            page.fill("#entryInput", "")
            page.dispatch_event("#entryInput", "input")
            page.wait_for_timeout(250)

            # ---- 빚 정산(키워드 없이 이름+금액)은 그대로 ----
            set_input(page, "손기택 18000")
            print("PREVIEW(정산):", page.evaluate("document.querySelector('#preview').innerText.replace(/\\n/g,' ')"),
                  "| BTN:", page.evaluate("document.querySelector('#submitBtn').textContent"),
                  "| LINE:", page.evaluate("document.querySelector('#loanLine').innerText"))

            # ---- 일반 기록은 그대로 ----
            set_input(page, "치킨 2만")
            print("PREVIEW(일반):", page.evaluate("document.querySelector('#preview').innerText.replace(/\\n/g,' ')"))
            set_input(page, "급식 4500 3명")
            print("PREVIEW(더치페이):", page.evaluate("document.querySelector('#preview').innerText.replace(/\\n/g,' ')"))
            page.fill("#entryInput", "")
            page.dispatch_event("#entryInput", "input")

            b.close()
    finally:
        srv.terminate()
    print("ERRORS:", errs)
    print("SHOTS:", SHOTS)


if __name__ == "__main__":
    main()
