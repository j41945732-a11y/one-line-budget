"""할부·자동완성·배지의 경계 조건 점검 (mock localStorage)."""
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

PORT = 8833
url = "http://127.0.0.1:%d/index.html" % PORT


def main():
    srv = subprocess.Popen([sys.executable, "-m", "http.server", str(PORT), "--bind", "127.0.0.1"],
                           cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(1.2)
    errs, out = [], {}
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

            def pv(text):
                page.fill("#entryInput", text)
                page.wait_for_timeout(220)
                return page.evaluate("""() => ({
                    pv: document.querySelector('#preview').innerText.replace(/\\s+/g,' ').trim(),
                    inst: document.querySelector('#instLine').hidden ? '' : document.querySelector('#instLine').innerText.replace(/\\s+/g,' ').trim(),
                    btn: document.querySelector('#submitBtn').textContent,
                    disabled: document.querySelector('#submitBtn').disabled })""")

            out["months_alone"] = pv("6개월")
            out["one_month"] = pv("노트북 120만 1개월")
            out["remainder"] = pv("노트북 100만 3개월")
            out["with_acct"] = pv("에어팟 30만 3개월 할부 토스")
            out["multi_plus_months"] = pv("커피 4500 택시 12000 3개월")
            out["loan_plus_months"] = pv("손기택 2만 빌려줌 6개월")
            out["income_months"] = pv("알바 30만 3개월")

            # 나머지 금액이 1회차로 몰리는지 실제 기록으로 확인
            page.fill("#entryInput", "노트북 100만 3개월")
            page.wait_for_timeout(250)
            page.click("#submitBtn")
            page.wait_for_timeout(700)
            out["recorded_100"] = page.evaluate("""() => {
                const r = [];
                for (let i = 0; i < localStorage.length; i++) {
                    const k = localStorage.key(i);
                    if (k.indexOf('tx:') === 0) {
                        const t = JSON.parse(localStorage.getItem(k));
                        if (t.instOf) r.push([t.name, t.amount, t.date, t.accountId || '']);
                    }
                }
                return r.sort((a,b) => a[2].localeCompare(b[2]));
            }""")
            out["sum_ok"] = sum(x[1] for x in out["recorded_100"])
            page.click("#undoBtn")
            page.wait_for_timeout(600)

            # 12월 31일 기준: 월말 보정 (31 → 2월 28)
            page.click("#dateBtn")
            page.wait_for_timeout(500)
            page.fill("#entryDate", "2026-12-31")
            page.click("#entryDateSave")
            page.wait_for_timeout(500)
            page.fill("#entryInput", "이어폰 60만 3개월")
            page.wait_for_timeout(300)
            page.click("#submitBtn")
            page.wait_for_timeout(700)
            out["month_end_clamp"] = page.evaluate("""() => {
                const r = [];
                for (let i = 0; i < localStorage.length; i++) {
                    const k = localStorage.key(i);
                    if (k.indexOf('tx:') === 0) {
                        const t = JSON.parse(localStorage.getItem(k));
                        if (t.instOf) r.push([t.name, t.amount, t.date]);
                    }
                }
                return r.sort((a,b) => a[2].localeCompare(b[2]));
            }""")
            page.click("#undoBtn")
            page.wait_for_timeout(500)

            # 자산 이름을 적은 할부는 1회차가 그 자산에서 나가는지
            page.fill("#entryInput", "에어팟 30만 3개월 할부 토스")
            page.wait_for_timeout(250)
            page.click("#submitBtn")
            page.wait_for_timeout(700)
            out["acct_installment"] = page.evaluate("""() => {
                const r = [];
                for (let i = 0; i < localStorage.length; i++) {
                    const k = localStorage.key(i);
                    if (k.indexOf('tx:') === 0) {
                        const t = JSON.parse(localStorage.getItem(k));
                        if (t.instOf) r.push([t.name, t.amount, t.date, t.accountId || '']);
                    }
                }
                return r.sort((a,b) => a[2].localeCompare(b[2]));
            }""")
            page.click("#undoBtn")
            page.wait_for_timeout(500)

            # 빚을 모두 정산하면 배지가 사라지는지
            out["badge_before"] = page.evaluate("() => document.querySelector('#loanBadge').hidden")
            page.click('[data-tab="fixed"]')
            page.wait_for_timeout(500)
            page.evaluate("""() => {
                const v = (id) => JSON.parse(localStorage.getItem('loan:' + id));
                ['ln-1','ln-2'].forEach(id => {
                    const l = v(id); l.settled = true; l.settledAt = '2026-12-15';
                    localStorage.setItem('loan:' + id, JSON.stringify(l));
                });
            }""")
            page.reload(wait_until="load")
            page.wait_for_timeout(700)
            out["badge_after_settle"] = page.evaluate("() => document.querySelector('#loanBadge').hidden")

            # 분류 필터만 걸었을 때 배너
            page.click('[data-tab="list"]')
            page.wait_for_timeout(400)
            page.click('#typeFilters [data-cat="food"]')
            page.wait_for_timeout(450)
            out["cat_filter_badge"] = page.evaluate("""() => {
                const el = document.querySelector('#listSearchSum');
                return { hidden: el.hidden, text: el.innerText.replace(/\\s+/g,' ').trim() };
            }""")

            out["errors"] = errs
            b.close()
    finally:
        srv.terminate()
    print(json.dumps(out, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
