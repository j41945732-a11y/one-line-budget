"""한 줄 가계부 5대 기능 검증 (예산 경고 · 자동완성 · 할부 · 검색 총합 · 미정산 빚 배지).

실제 Supabase 보관함(vault_key)은 절대 건드리지 않는다. 정적 서버 + mock localStorage만 쓴다.
"""
import json
import os
import subprocess
import sys
import time
import urllib.request

os.environ["LD_LIBRARY_PATH"] = "/workspace/.libs/sysroot/usr/lib/x86_64-linux-gnu:" + os.environ.get("LD_LIBRARY_PATH", "")

from playwright.sync_api import sync_playwright

PORT = 8831
ROOT = "/workspace/work/one-line-budget-site"
SHOTS = "/workspace/downloads"
UA = ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 "
      "(KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1")


def seed(budget="130000", extra_loans=None):
    tx = [
        ("t1", "알바", 300000, "in", "income", "2026-12-14", "09:00", "acc-kb"),
        ("t2", "커피", 4500, "out", "food", "2026-12-14", "08:20", "acc-kb"),
        ("t3", "커피", 4500, "out", "food", "2026-12-12", "08:10", "acc-kb"),
        ("t4", "커피", 4000, "out", "food", "2026-12-10", "08:05", "acc-toss"),
        ("t5", "GS25", 1800, "out", "food", "2026-12-13", "21:40", "acc-toss"),
        ("t6", "스타벅스", 6500, "out", "food", "2026-12-09", "15:00", "acc-kb"),
        ("t7", "스타벅스", 5800, "out", "food", "2026-12-05", "16:10", "acc-kb"),
        ("t8", "택시", 12000, "out", "transport", "2026-12-08", "23:10", "acc-toss"),
        ("t9", "치킨", 20000, "out", "food", "2026-12-06", "20:30", "acc-toss"),
        ("t10", "교재", 32000, "out", "life", "2026-12-02", "13:00", "acc-kb"),
        ("t11", "만팔천", 18000, "out", "etc", "2026-12-04", "12:00", "acc-kb"),
        ("t12", "버스", 1500, "out", "transport", "2026-11-28", "08:10", "acc-toss"),
    ]
    data = {
        "acct:acc-kb": {"id": "acc-kb", "name": "국민은행", "alias": "국민", "kind": "bank",
                        "opening": 500000, "color": "#2461E7"},
        "acct:acc-toss": {"id": "acc-toss", "name": "토스뱅크", "alias": "토스", "kind": "bank",
                          "opening": 300000, "color": "#12945F"},
        "budget:2026-12": budget,
        # 7일 넘은 미정산 빚 2건 + 최근 1건 + 정산 완료 1건
        "loan:ln-1": {"id": "ln-1", "dir": "lend", "name": "손기택", "amount": 18000,
                      "date": "2026-12-01", "accountId": "acc-kb", "settled": False, "created": 1},
        "loan:ln-2": {"id": "ln-2", "dir": "borrow", "name": "임종민", "amount": 20000,
                      "date": "2026-11-30", "accountId": "acc-toss", "settled": False, "created": 2},
        "loan:ln-3": {"id": "ln-3", "dir": "lend", "name": "주환", "amount": 5000,
                      "date": "2026-12-13", "accountId": "", "settled": False, "created": 3},
        "loan:ln-4": {"id": "ln-4", "dir": "borrow", "name": "형", "amount": 10000,
                      "date": "2026-11-10", "accountId": "", "settled": True, "created": 4},
        "meta.startedAt": "2026-12-01",
    }
    for i, (tid, name, amt, typ, cat, date, hm, acct) in enumerate(tx):
        data["tx:" + tid] = json.dumps({
            "id": tid, "name": name, "amount": amt, "type": typ, "cat": cat,
            "date": date, "time": hm, "created": 1000 + i, "accountId": acct,
        }, ensure_ascii=False)
    if extra_loans:
        data.update(extra_loans)
    return {k: (v if isinstance(v, str) else json.dumps(v, ensure_ascii=False))
            for k, v in data.items()}


def main():
    srv = subprocess.Popen([sys.executable, "-m", "http.server", str(PORT), "--bind", "127.0.0.1"],
                           cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(1.2)
    os.makedirs(SHOTS, exist_ok=True)
    errs, netfail, out = [], [], {}
    url = "http://127.0.0.1:%d/index.html" % PORT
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
            page.on("requestfailed", lambda r: netfail.append(r.url))

            page.goto(url, wait_until="load")
            page.evaluate("""(data) => { localStorage.clear();
                Object.keys(data).forEach(k => localStorage.setItem(k, data[k])); }""", seed())
            page.reload(wait_until="load")
            page.wait_for_timeout(800)

            # ---------- 1. 예산 80% · 100% 경고 배너 ----------
            out["alert_warn"] = page.evaluate("""() => {
                const el = document.querySelector('#budAlert');
                return { hidden: el.hidden, cls: el.className, text: el.innerText.replace(/\\s+/g,' ').trim() };
            }""")
            page.screenshot(path=SHOTS + "/olb-5features-home.png")

            # 지출을 예산 초과로 만들고 실시간 갱신·빨간 배너 확인
            page.fill("#entryInput", "노트북케이스 300000")
            page.wait_for_timeout(250)
            page.click("#submitBtn")
            page.wait_for_timeout(700)
            out["alert_over"] = page.evaluate("""() => {
                const el = document.querySelector('#budAlert');
                return { hidden: el.hidden, cls: el.className, text: el.innerText.replace(/\\s+/g,' ').trim() };
            }""")
            # 닫기 → 사라지고, 되돌리기 → 다시 계산
            page.click("#budAlertX")
            page.wait_for_timeout(350)
            out["alert_dismissed"] = page.evaluate("() => document.querySelector('#budAlert').hidden")
            page.click("#undoBtn")
            page.wait_for_timeout(600)
            out["alert_after_undo"] = page.evaluate("""() => {
                const el = document.querySelector('#budAlert');
                return { hidden: el.hidden, cls: el.className, text: el.innerText.replace(/\\s+/g,' ').trim() };
            }""")
            page.wait_for_timeout(2600)   # 되돌리기 토스트가 사라질 때까지 두고 찍는다

            # ---------- 2. 입력창 자동완성 칩 ----------
            page.fill("#entryInput", "커")
            page.wait_for_timeout(350)
            out["ac_chips"] = page.evaluate("""() => {
                const row = document.querySelector('#acRow');
                return { hidden: row.hidden, chips: [...row.querySelectorAll('.ac-chip')].map(c => c.innerText.replace(/\\s+/g,' ').trim()) };
            }""")
            page.click("#acRow .ac-chip:first-child")
            page.wait_for_timeout(400)
            out["ac_fill"] = page.evaluate("""() => ({
                value: document.querySelector('#entryInput').value,
                pv: document.querySelector('#preview').innerText.replace(/\\s+/g,' ').trim() })""")

            # ---------- 3. 카드 할부 자동 분할 ----------
            page.fill("#entryInput", "노트북 120만 6개월")
            page.wait_for_timeout(350)
            out["inst_preview"] = page.evaluate("""() => ({
                pv: document.querySelector('#preview').innerText.replace(/\\s+/g,' ').trim(),
                line: document.querySelector('#instLine').hidden ? '' : document.querySelector('#instLine').innerText.replace(/\\s+/g,' ').trim(),
                btn: document.querySelector('#submitBtn').textContent })""")
            page.screenshot(path=SHOTS + "/olb-5features-installment.png")
            before_kb = page.evaluate("() => localStorage.getItem('acct:acc-kb')")
            page.click("#submitBtn")
            page.wait_for_timeout(800)
            out["inst_recorded"] = page.evaluate("""() => {
                const txs = [];
                for (let i = 0; i < localStorage.length; i++) {
                    const k = localStorage.key(i);
                    if (k.indexOf('tx:') === 0) txs.push(JSON.parse(localStorage.getItem(k)));
                }
                return txs.filter(t => t.instOf).sort((a,b) => a.date.localeCompare(b.date))
                    .map(t => ({ name: t.name, amount: t.amount, date: t.date, acct: t.accountId || '', no: t.instNo }));
            }""")
            out["inst_toast"] = page.evaluate("() => document.querySelector('#toast').innerText.trim()")
            out["inst_balance_before"] = before_kb
            # 되돌리기 한 번에 6건 사라지는지
            page.click("#undoBtn")
            page.wait_for_timeout(700)
            out["inst_undo_left"] = page.evaluate("""() => {
                let n = 0;
                for (let i = 0; i < localStorage.length; i++) {
                    const k = localStorage.key(i);
                    if (k.indexOf('tx:') === 0 && JSON.parse(localStorage.getItem(k)).instOf) n++;
                }
                return n;
            }""")

            # 기존 파서 회귀 (GS25 · 만팔천 · 빌림)
            def pv_of(text):
                page.fill("#entryInput", text)
                page.wait_for_timeout(250)
                return page.evaluate("() => document.querySelector('#preview').innerText.replace(/\\s+/g,' ').trim()")

            out["reg_gs25"] = pv_of("GS25 1800")
            out["reg_manpal"] = pv_of("만팔천")
            out["reg_18"] = pv_of("1.8")
            out["reg_loan"] = pv_of("손기택 2만 빌려줌")
            out["reg_multi"] = pv_of("커피 4500 택시 12000")
            out["reg_no_false_install"] = pv_of("노트북 120만")

            # ---------- 4. 검색 결과 총합 배너 ----------
            page.fill("#entryInput", "")
            page.click('[data-tab="list"]')
            page.wait_for_timeout(500)
            page.fill("#searchInput", "스타벅스")
            page.wait_for_timeout(500)
            out["search_sum"] = page.evaluate("""() => {
                const el = document.querySelector('#listSearchSum');
                return { hidden: el.hidden, text: el.innerText.replace(/\\s+/g,' ').trim(),
                         oldHidden: document.querySelector('#listSum').hidden };
            }""")
            page.fill("#searchInput", "택시")
            page.wait_for_timeout(400)
            out["search_sum_taxi"] = page.evaluate("() => document.querySelector('#listSearchSum').innerText.replace(/\\s+/g,' ').trim()")
            page.fill("#searchInput", "")
            page.wait_for_timeout(400)
            out["search_sum_cleared"] = page.evaluate("""() => ({
                hidden: document.querySelector('#listSearchSum').hidden,
                oldHidden: document.querySelector('#listSum').hidden })""")

            # ---------- 5. 미정산 빚 리마인드 배지 ----------
            page.click('[data-tab="home"]')
            page.wait_for_timeout(500)
            out["loan_badge"] = page.evaluate("""() => {
                const el = document.querySelector('#loanBadge');
                return { hidden: el.hidden, text: el.innerText.replace(/\\s+/g,' ').trim() };
            }""")
            page.click("#loanBadge")
            page.wait_for_timeout(700)
            out["loan_badge_opens_sheet"] = page.evaluate("""() => ({
                open: !document.querySelector('[data-sheet=loanlist]').hidden,
                remind: document.querySelector('#loanRemind').hidden ? '' : document.querySelector('#loanRemind').innerText.replace(/\\s+/g,' ').trim(),
                menu: document.querySelector('#menuLoan').textContent })""")
            page.click("[data-sheet=loanlist] .sheet-x")
            page.wait_for_timeout(400)

            out["errors"] = errs
            out["netfail"] = netfail
            b.close()
    finally:
        srv.terminate()
    print(json.dumps(out, ensure_ascii=False, indent=1))
    print("ERRORS:", len(errs), "NETFAIL:", len(netfail))


if __name__ == "__main__":
    main()
