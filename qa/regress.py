"""기존 기능 회귀: 설정 시트의 모든 항목이 열리고 콘솔 에러가 없는지."""
import json
import os
import subprocess
import sys
import time
import urllib.request

os.environ["LD_LIBRARY_PATH"] = "/workspace/work/libs/sysroot/usr/lib/x86_64-linux-gnu:" + os.environ.get("LD_LIBRARY_PATH", "")
from playwright.sync_api import sync_playwright

PORT = 8813
ROOT = "/workspace/work/one-line-budget-site"
UA = ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 "
      "(KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1")

SEED = {
    "acct:acc-kb": json.dumps({"id": "acc-kb", "name": "국민은행", "alias": "국민", "kind": "bank",
                               "opening": 500000, "color": "#2461E7"}, ensure_ascii=False),
    "acct:acc-sv": json.dumps({"id": "acc-sv", "name": "적금", "kind": "savings",
                               "opening": 100000, "color": "#8B5CF6"}, ensure_ascii=False),
    "tx:t1": json.dumps({"id": "t1", "name": "치킨", "amount": 20000, "type": "out", "cat": "food",
                         "date": "2026-12-14", "time": "20:30", "created": 1, "accountId": "acc-kb"},
                        ensure_ascii=False),
    "budget:2026-12": "400000",
    "loan:ln-1": json.dumps({"id": "ln-1", "dir": "lend", "name": "손기택", "amount": 18000,
                             "date": "2026-12-05", "accountId": "acc-kb", "settled": False, "created": 1},
                            ensure_ascii=False),
    "goal:g1": json.dumps({"id": "g1", "name": "아이패드", "target": 800000, "saved": 200000,
                           "emoji": "📱", "color": "#12945F", "created": 1}, ensure_ascii=False),
    "alias:a1": json.dumps({"id": "a1", "key": "학식", "text": "급식 4500 식비", "created": 1}, ensure_ascii=False),
    "recur:r1": json.dumps({"id": "r1", "name": "통신비", "amount": 33000, "type": "out", "cat": "life",
                            "day": 25, "created": 1}, ensure_ascii=False),
    "fav:f1": json.dumps({"id": "f1", "name": "급식", "amount": 4500, "type": "out", "cat": "food",
                          "created": 1}, ensure_ascii=False),
    "meta.startedAt": "2026-12-01",
}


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
                                is_mobile=True, has_touch=True, user_agent=UA, locale="ko-KR",
                                timezone_id="Asia/Seoul")
            page = ctx.new_page()
            page.on("pageerror", lambda e: errs.append("pageerror: " + str(e)))
            page.on("console", lambda m: errs.append("console." + m.type + ": " + m.text) if m.type == "error" else None)
            page.goto("http://127.0.0.1:%d/index.html" % PORT, wait_until="load")
            page.evaluate("""(d) => { localStorage.clear();
                Object.keys(d).forEach(k => localStorage.setItem(k, d[k])); }""", SEED)
            page.reload(wait_until="load")
            page.wait_for_timeout(900)

            def visible_sheet():
                return page.evaluate("""() => { const s = [...document.querySelectorAll('#overlay .sheet')]
                    .filter(x => !x.hidden); return s.length ? s[0].getAttribute('data-sheet') : null; }""")

            items = ["budget", "catmgr", "acct", "loan", "alias", "fixed", "fav", "date", "month"]
            for m in items:
                page.click("#menuBtn"); page.wait_for_timeout(450)
                page.click('[data-dw-sheet="menu"]'); page.wait_for_timeout(500)
                page.click('[data-menu="%s"]' % m)
                page.wait_for_timeout(650)
                sheet = visible_sheet()
                tab = page.evaluate("document.querySelector('#viewFixed').hidden ? '?' : 'fixed'")
                print(m, "->", sheet, "| fixed view:", tab)
                page.keyboard.press("Escape")
                page.evaluate("document.querySelectorAll('#overlay .sheet').forEach(s => { if(!s.hidden) s.querySelector('.sheet-x').click(); })")
                page.wait_for_timeout(400)

            # 목표 저축통은 뺐다 — 메뉴에도, 자산 탭에도 남아 있으면 안 된다
            print("goal menu item:", page.evaluate("() => !!document.querySelector('[data-menu=goal]')"))
            print("goal home card:", page.evaluate("() => !!document.querySelector('#goalListHome')"))
            print("loan home card:", page.evaluate("() => !!document.querySelector('#loanHomeCard')"))

            # 이체 시트/예산 저장 등 핵심 동작
            page.click('[data-tab="fixed"]'); page.wait_for_timeout(500)
            page.click("#acctTransferBtn"); page.wait_for_timeout(600)
            print("transfer sheet:", visible_sheet())
            page.evaluate("document.querySelector('[data-sheet=transfer] .sheet-x').click()")
            page.wait_for_timeout(300)

            # 달력 날짜 선택 + 내역 편집 시트
            page.click('[data-tab="analysis"]'); page.wait_for_timeout(600)
            page.click(".cal-cell:not(.blank) >> nth=10")
            page.wait_for_timeout(500)
            print("analysis ok:", page.evaluate("!document.querySelector('#viewAnalysis').hidden"))

            page.click('[data-tab="home"]'); page.wait_for_timeout(400)
            page.click("#recentRows .row >> nth=0")
            page.wait_for_timeout(600)
            print("edit sheet:", visible_sheet())
            page.evaluate("document.querySelector('[data-sheet=edit] .sheet-x').click()")
            page.wait_for_timeout(300)

            # 빠른 입력 정상 기록
            page.click("#entryInput"); page.fill("#entryInput", "학식")
            page.wait_for_timeout(400)
            print("alias expand:", page.evaluate("document.querySelector('#preview').innerText.replace(/\\n/g,' ')"))
            page.fill("#entryInput", "")
            page.dispatch_event("#entryInput", "input")

            b.close()
    finally:
        srv.terminate()
    print("ERRORS:", errs)


if __name__ == "__main__":
    main()
