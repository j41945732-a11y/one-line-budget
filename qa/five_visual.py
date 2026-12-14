"""5대 기능 화면 점검용 스크린샷 (mock localStorage)."""
import json
import os
import subprocess
import sys
import time
import urllib.request

os.environ["LD_LIBRARY_PATH"] = "/workspace/.libs/sysroot/usr/lib/x86_64-linux-gnu:" + os.environ.get("LD_LIBRARY_PATH", "")

from playwright.sync_api import sync_playwright

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from five import seed, UA, ROOT

PORT = 8832
OUT = "/workspace/downloads/olb-qa"
url = "http://127.0.0.1:%d/index.html" % PORT


def main():
    srv = subprocess.Popen([sys.executable, "-m", "http.server", str(PORT), "--bind", "127.0.0.1"],
                           cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(1.2)
    os.makedirs(OUT, exist_ok=True)
    errs = []
    try:
        urllib.request.urlopen(url, timeout=5).read()
        with sync_playwright() as p:
            b = p.chromium.launch()
            ctx = b.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2,
                                is_mobile=True, has_touch=True, user_agent=UA,
                                locale="ko-KR", timezone_id="Asia/Seoul")
            page = ctx.new_page()
            page.on("pageerror", lambda e: errs.append("pageerror: " + str(e)))
            page.on("console", lambda m: errs.append("console.error: " + m.text) if m.type == "error" else None)
            page.goto(url, wait_until="load")
            page.evaluate("""(data) => { localStorage.clear();
                Object.keys(data).forEach(k => localStorage.setItem(k, data[k])); }""", seed())
            page.reload(wait_until="load")
            page.wait_for_timeout(700)

            # 자동완성 칩이 뜬 모습
            page.click("#entryInput")
            page.type("#entryInput", "커", delay=60)
            page.wait_for_timeout(400)
            page.screenshot(path=OUT + "/ac-row.png")

            # 할부 미리보기
            page.fill("#entryInput", "에어팟 30만 3개월 할부")
            page.wait_for_timeout(350)
            page.screenshot(path=OUT + "/inst-preview.png")

            # 예산 초과 배너 (지출 늘리기)
            page.fill("#entryInput", "옷 250000")
            page.click("#submitBtn")
            page.wait_for_timeout(700)
            page.screenshot(path=OUT + "/bud-over.png")

            # 검색 배너
            page.click('[data-tab="list"]')
            page.wait_for_timeout(400)
            page.fill("#searchInput", "스타벅스")
            page.wait_for_timeout(450)
            page.screenshot(path=OUT + "/list-search.png")

            # 빚 배지 + 시트
            page.click('[data-tab="home"]')
            page.wait_for_timeout(350)
            page.click("#loanBadge")
            page.wait_for_timeout(700)
            page.screenshot(path=OUT + "/loan-sheet.png")
            page.click("[data-sheet=loanlist] .sheet-x")
            page.wait_for_timeout(300)

            # 다크 모드
            page.evaluate("() => { localStorage.setItem('theme','dark'); document.documentElement.setAttribute('data-theme','dark'); }")
            page.wait_for_timeout(400)
            page.screenshot(path=OUT + "/dark-home.png")
            page.fill("#entryInput", "노트북 120만 6개월")
            page.wait_for_timeout(400)
            page.screenshot(path=OUT + "/dark-inst.png")
            b.close()
    finally:
        srv.terminate()
    print("ERRORS:", errs)


if __name__ == "__main__":
    main()
