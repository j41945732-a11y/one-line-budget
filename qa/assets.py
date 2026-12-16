"""한 줄 가계부 4종 개선 검증: ① 소수 금액 ② 목표 저축통 제거 ③ 자산 탭 '빌린 돈·빌려준 돈' 칸 ④ 계좌 기록의 '그때의 잔액'.

실제 Supabase 보관함(vault_key)은 절대 건드리지 않는다.
정적 서버 + mock localStorage만 쓰고, vaultKey를 심지 않으므로 서버 요청 자체가 없다.
"""
import json
import os
import subprocess
import sys
import time
import urllib.request

os.environ["LD_LIBRARY_PATH"] = "/workspace/work/libs/sysroot/usr/lib/x86_64-linux-gnu:" + os.environ.get("LD_LIBRARY_PATH", "")

from playwright.sync_api import sync_playwright

PORT = 8881
ROOT = "/workspace/work/one-line-budget-site"
SHOTS = "/workspace/downloads"
UA = ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 "
      "(KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1")

# 손으로 검산한 값들이 나와야 한다
KB_OPENING = 900000
TXS = [
    # id, name, amount, type, cat, date, time, created
    ("t1", "알바", 300000, "in", "income", "2026-12-14", "18:00", 1),
    ("t2", "치킨", 25000, "out", "food", "2026-12-14", "20:30", 2),
    ("t3", "버스", 1500, "out", "transport", "2026-12-13", "08:10", 3),
    ("t4", "교재", 32000, "out", "life", "2026-12-02", "13:00", 4),
]
TRF = ("trf1", 50000, "2026-12-10", "11:00", 5)   # 국민 → 토스 50,000
LOANS = [
    # id, dir, name, amount, date, accountId, settled, created
    ("ln-1", "lend", "손기택", 18000, "2026-12-05", "acc-kb", False, 11),
    ("ln-2", "borrow", "주환", 30000, "2026-12-12", "", False, 12),
    ("ln-3", "lend", "임종민", 5000, "2026-12-01", "", True, 13),
]
GOAL = {"id": "g1", "name": "아이패드", "target": 800000, "saved": 200000,
        "emoji": "📱", "color": "#12945F", "created": 1}


def seed():
    data = {
        "acct:acc-kb": {"id": "acc-kb", "name": "국민은행", "alias": "국민", "kind": "bank",
                        "opening": KB_OPENING, "color": "#2461E7", "created": 1},
        "acct:acc-toss": {"id": "acc-toss", "name": "토스뱅크", "alias": "토스", "kind": "bank",
                          "opening": 80000, "color": "#12945F", "created": 2},
        "budget:2026-12": "400000",
        "meta.startedAt": "2026-12-01",
        "goal:g1": GOAL,
    }
    for tid, name, amt, typ, cat, date, hm, created in TXS:
        data["tx:" + tid] = {"id": tid, "name": name, "amount": amt, "type": typ, "cat": cat,
                             "date": date, "time": hm, "created": created, "accountId": "acc-kb"}
    tid, amt, date, hm, created = TRF
    data["trf:" + tid] = {"id": tid, "from": "acc-kb", "to": "acc-toss", "amount": amt,
                          "date": date, "time": hm, "created": created, "memo": "현금 빼기"}
    for lid, dirn, name, amt, date, acct, settled, created in LOANS:
        rec = {"id": lid, "dir": dirn, "name": name, "amount": amt, "date": date,
               "accountId": acct, "settled": settled, "created": created, "memo": ""}
        if settled:
            rec["settledAt"] = "2026-12-04"
        data["loan:" + lid] = rec
    return {k: (v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)) for k, v in data.items()}


# 국민은행 잔액 = 900,000 + 300,000 - 25,000 - 1,500 - 32,000 - 50,000(이체) - 18,000(빌려줌)
KB_NOW = KB_OPENING + 300000 - 25000 - 1500 - 32000 - 50000 - 18000


def main():
    srv = subprocess.Popen([sys.executable, "-m", "http.server", str(PORT), "--bind", "127.0.0.1"],
                           cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(1.2)
    os.makedirs(SHOTS, exist_ok=True)
    errs, supabase, res = [], [], {}
    bad = []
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
            page.on("request", lambda r: supabase.append(r.url) if "supabase.co" in r.url else None)

            page.goto(url, wait_until="load")
            page.evaluate("""(d) => { localStorage.clear();
                Object.keys(d).forEach(k => localStorage.setItem(k, d[k])); }""", seed())
            page.reload(wait_until="load")
            page.wait_for_timeout(900)

            def shot(name):
                # 토스트가 화면을 가리지 않게 잠깐 숨기고 찍는다
                page.evaluate("""() => { const t = document.querySelector('#toast');
                    if (t) { t.classList.remove('show'); t.hidden = true; } }""")
                page.wait_for_timeout(120)
                page.screenshot(path="%s/%s" % (SHOTS, name))

            # ---------- ② 목표 저축통 제거 ----------
            page.click('[data-tab="fixed"]')
            page.wait_for_timeout(600)
            res["goal_dom"] = page.evaluate("""() => ({
                listHome: !!document.querySelector('#goalListHome'),
                addHome: !!document.querySelector('#goalAddHome'),
                openAll: !!document.querySelector('#goalOpenAll'),
                menuItem: !!document.querySelector('[data-menu="goal"]'),
                menuGoals: !!document.querySelector('#menuGoals'),
                sheets: [...document.querySelectorAll('#overlay .sheet')]
                        .map(s => s.getAttribute('data-sheet')).filter(n => n && n.indexOf('goal') === 0),
                goalText: (document.querySelector('#viewFixed').innerText || '').indexOf('목표 저축통') >= 0
            })""")
            if res["goal_dom"]["listHome"] or res["goal_dom"]["addHome"] or res["goal_dom"]["openAll"]:
                bad.append("FAIL 목표 저축통 요소가 남아 있음: %r" % res["goal_dom"])
            if res["goal_dom"]["menuItem"] or res["goal_dom"]["menuGoals"]:
                bad.append("FAIL 설정 메뉴에 목표 저축통이 남아 있음: %r" % res["goal_dom"])
            if res["goal_dom"]["sheets"]:
                bad.append("FAIL 목표 시트가 남아 있음: %r" % res["goal_dom"]["sheets"])
            if res["goal_dom"]["goalText"]:
                bad.append("FAIL 자산 탭에 '목표 저축통' 글자가 남아 있음")
            # 기존 goal: 데이터는 그대로 (앱이 지우지 않는다)
            res["goal_kept"] = page.evaluate("() => localStorage.getItem('goal:g1') !== null")
            if not res["goal_kept"]:
                bad.append("FAIL 저장된 목표 데이터가 사라짐")

            # ---------- ③ 자산 탭 '빌린 돈 · 빌려준 돈' 칸 ----------
            res["loan_home"] = page.evaluate("""() => {
                const card = document.querySelector('#loanHomeCard');
                return {
                    hasCard: !!card,
                    sumsShown: !document.querySelector('#loanHomeSums').hidden,
                    lend: document.querySelector('#loanHomeLend').innerText,
                    borrow: document.querySelector('#loanHomeBorrow').innerText,
                    rows: [...document.querySelectorAll('#loanHomeList .loan-row')].map(r => r.innerText.replace(/\\s+/g, ' ').trim()),
                    addBtn: (document.querySelector('#loanHomeAdd') || {}).innerText || '',
                    emptyHidden: document.querySelector('#loanHomeEmpty').hidden,
                    belowAssets: (() => {
                        const a = document.querySelector('#acctCard'), l = document.querySelector('#loanHomeCard');
                        if (!a || !l) return null;
                        return a.getBoundingClientRect().bottom <= l.getBoundingClientRect().top + 1;
                    })(),
                    overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth
                };
            }""")
            lh = res["loan_home"]
            if not lh["hasCard"]:
                bad.append("FAIL 자산 탭에 빌린 돈 칸이 없음")
            if not lh["sumsShown"]:
                bad.append("FAIL 받을 돈/갚을 돈 합계가 안 보임")
            if lh["lend"] != "18,000원":
                bad.append("FAIL 받을 돈 합계 %r (기대 18,000원)" % lh["lend"])
            if lh["borrow"] != "30,000원":
                bad.append("FAIL 갚을 돈 합계 %r (기대 30,000원)" % lh["borrow"])
            if len(lh["rows"]) != 2:
                bad.append("FAIL 미정산 줄 수 %d (기대 2) %r" % (len(lh["rows"]), lh["rows"]))
            joined = " | ".join(lh["rows"])
            for want in ["손기택", "18,000원", "일째", "받았어요", "주환", "30,000원", "갚았어요"]:
                if want not in joined:
                    bad.append("FAIL 빌린 돈 줄에 %r 없음 -> %r" % (want, joined))
            if "임종민" in joined:
                bad.append("FAIL 정산 완료한 빌이 자산 탭에 나옴 -> %r" % joined)
            if "＋ 추가" not in lh["addBtn"]:
                bad.append("FAIL 추가 버튼 없음: %r" % lh["addBtn"])
            if lh["belowAssets"] is not True:
                bad.append("FAIL 빌린 돈 칸이 자산 카드 아래가 아님")
            if lh["overflow"] and lh["overflow"] > 0:
                bad.append("FAIL 자산 탭 가로 넘침 %dpx" % lh["overflow"])

            page.wait_for_timeout(150)
            shot("olb-assets-loans.png")

            # 다크 모드
            page.evaluate("""() => { document.documentElement.setAttribute('data-theme', 'dark');
                localStorage.setItem('theme', 'dark'); }""")
            page.reload(wait_until="load")
            page.wait_for_timeout(700)
            page.click('[data-tab="fixed"]')
            page.wait_for_timeout(600)
            shot("olb-assets-loans-dark.png")
            res["loan_home_dark"] = page.evaluate("""() => ({
                dark: document.documentElement.getAttribute('data-theme'),
                rows: document.querySelectorAll('#loanHomeList .loan-row').length,
                overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth
            })""")
            if res["loan_home_dark"]["rows"] != 2:
                bad.append("FAIL 다크 모드에서 빌린 돈 줄이 안 보임: %r" % res["loan_home_dark"])

            # 추가 버튼 → 빚 등록 시트
            page.click("#loanHomeAdd")
            page.wait_for_timeout(600)
            res["add_opens"] = page.evaluate("""() => { const s = [...document.querySelectorAll('#overlay .sheet')]
                .filter(x => !x.hidden); return s.length ? s[0].getAttribute('data-sheet') : null; }""")
            if res["add_opens"] != "loan":
                bad.append("FAIL ＋ 추가가 빚 등록 시트를 안 엶: %r" % res["add_opens"])
            page.evaluate("document.querySelector('[data-sheet=loan] .sheet-x').click()")
            page.wait_for_timeout(400)

            # 정산 버튼 → 정산 시트
            page.click("#loanHomeList .loan-act >> nth=0")
            page.wait_for_timeout(600)
            res["settle_sheet"] = page.evaluate("""() => { const s = [...document.querySelectorAll('#overlay .sheet')]
                .filter(x => !x.hidden); return s.length ? s[0].getAttribute('data-sheet') : null; }""")
            res["settle_amount"] = page.evaluate("() => document.querySelector('#settleAmount').value")
            if res["settle_sheet"] != "settle":
                bad.append("FAIL 받았어요가 정산 시트를 안 엶: %r" % res["settle_sheet"])
            page.evaluate("document.querySelector('[data-sheet=settle] .sheet-x').click()")
            page.wait_for_timeout(400)

            # 빈 상태 (빚 다 지우면 안내 + 추가 버튼)
            page.evaluate("""() => { for (let i = localStorage.length - 1; i >= 0; i--) {
                const k = localStorage.key(i); if (k.indexOf('loan:') === 0) localStorage.removeItem(k); } }""")
            page.reload(wait_until="load")
            page.wait_for_timeout(700)
            page.click('[data-tab="fixed"]')
            page.wait_for_timeout(500)
            res["loan_empty"] = page.evaluate("""() => ({
                emptyShown: !document.querySelector('#loanHomeEmpty').hidden,
                emptyText: document.querySelector('#loanHomeEmpty').innerText.replace(/\\s+/g, ' ').trim(),
                sumsHidden: document.querySelector('#loanHomeSums').hidden,
                addBtn: !!document.querySelector('#loanHomeAdd')
            })""")
            if not res["loan_empty"]["emptyShown"]:
                bad.append("FAIL 빈 상태 안내가 안 보임")
            if "빌려준 돈" not in res["loan_empty"]["emptyText"]:
                bad.append("FAIL 빈 상태 문구 이상: %r" % res["loan_empty"]["emptyText"])
            if not res["loan_empty"]["addBtn"]:
                bad.append("FAIL 빈 상태에 추가 버튼 없음")
            shot("olb-assets-loans-empty.png")

            # 빚이 3건을 넘으면 자산 탭에는 3건만 + '전체 보기' 줄
            page.evaluate("""() => {
                const now = Date.now();
                for (let i = 0; i < 5; i++) {
                    const id = 'lnx' + i;
                    localStorage.setItem('loan:' + id, JSON.stringify({
                        id: id, dir: i % 2 ? 'borrow' : 'lend', name: '친구' + i,
                        amount: 10000 * (i + 1), date: '2026-12-1' + (i + 1),
                        accountId: '', settled: false, created: now + i, memo: '' }));
                }
            }""")
            page.reload(wait_until="load")
            page.wait_for_timeout(700)
            page.click('[data-tab="fixed"]')
            page.wait_for_timeout(500)
            res["loan_many"] = page.evaluate("""() => ({
                rows: document.querySelectorAll('#loanHomeList .loan-row').length,
                more: document.querySelector('#loanHomeMore').hidden ? '' : document.querySelector('#loanHomeMore').innerText.trim(),
                overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth
            })""")
            lm = res["loan_many"]
            if lm["rows"] != 3:
                bad.append("FAIL 빚이 많을 때 자산 탭 줄 수 %d (기대 3)" % lm["rows"])
            if "전체 보기" not in lm["more"]:
                bad.append("FAIL '전체 보기' 줄이 없음: %r" % lm["more"])
            if lm["overflow"] and lm["overflow"] > 0:
                bad.append("FAIL 빚이 많을 때 가로 넘침 %dpx" % lm["overflow"])
            page.click("#loanHomeMore")
            page.wait_for_timeout(600)
            res["more_opens"] = page.evaluate("""() => { const s = [...document.querySelectorAll('#overlay .sheet')]
                .filter(x => !x.hidden); return s.length ? s[0].getAttribute('data-sheet') : null; }""")
            if res["more_opens"] != "loanlist":
                bad.append("FAIL 전체 보기가 빚 목록 시트를 안 엶: %r" % res["more_opens"])
            page.evaluate("document.querySelector('[data-sheet=loanlist] .sheet-x').click()")
            page.wait_for_timeout(350)

            # ---------- ④ 계좌 기록의 '그때의 잔액' ----------
            page.evaluate("""(d) => { Object.keys(d).forEach(k => localStorage.setItem(k, d[k])); }""", seed())
            page.reload(wait_until="load")
            page.wait_for_timeout(800)
            page.evaluate("document.documentElement.setAttribute('data-theme', 'light')")
            page.click('[data-tab="fixed"]')
            page.wait_for_timeout(600)
            page.click("#acctRows [data-acct-view='acc-kb']")
            page.wait_for_timeout(800)
            res["acct_view"] = page.evaluate("""() => {
                const rows = [...document.querySelectorAll('#acctViewList .ahv-row')].map(r => ({
                    name: r.querySelector('.ahv-name').innerText.trim(),
                    amt: r.querySelector('.ahv-amt').innerText.replace(/\\s+/g, ' ').trim(),
                    after: (r.querySelector('.ahv-after') || {}).innerText || ''
                }));
                return {
                    open: [...document.querySelectorAll('#overlay .sheet')].filter(x => !x.hidden)
                            .map(x => x.getAttribute('data-sheet')),
                    hero: document.querySelector('#acctViewBal').innerText.replace(/\\s+/g, ' ').trim(),
                    rows,
                    overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth
                };
            }""")
            av = res["acct_view"]
            if "acctview" not in av["open"]:
                bad.append("FAIL 은행 거래내역 시트가 안 열림: %r" % av["open"])
            if not av["rows"]:
                bad.append("FAIL 거래 줄이 없음")
            for r in av["rows"]:
                if "잔액" not in r["after"]:
                    bad.append("FAIL %r 줄에 그때의 잔액 없음 -> %r" % (r["name"], r))
            # 첫 줄(가장 최근)의 잔액은 지금 잔액과 같아야 한다
            if av["rows"] and ("잔액 " + format(KB_NOW, ",") + "원") not in av["rows"][0]["after"]:
                bad.append("FAIL 최근 거래의 잔액 %r (기대 잔액 %s원)" % (av["rows"][0]["after"], format(KB_NOW, ",")))
            # 가장 오래된 거래 직후 잔액 = 초기 잔액 + 그 거래 = 900,000 - 32,000 = 868,000
            if av["rows"] and ("잔액 " + format(KB_OPENING - 32000, ",") + "원") not in av["rows"][-1]["after"]:
                bad.append("FAIL 가장 오래된 거래의 잔액 %r (기대 잔액 %s원)" % (av["rows"][-1]["after"], format(KB_OPENING - 32000, ",")))
            if av["overflow"] and av["overflow"] > 0:
                bad.append("FAIL 거래내역 시트 가로 넘침 %dpx" % av["overflow"])
            shot("olb-acct-balance.png")

            # 이체 줄에도 잔액이 붙는지
            if not any("이체" in r["name"] for r in av["rows"]):
                bad.append("FAIL 이체 줄이 목록에 없음: %r" % av["rows"])
            page.evaluate("""() => { document.documentElement.setAttribute('data-theme', 'dark');
                localStorage.setItem('theme', 'dark'); }""")
            page.reload(wait_until="load")
            page.wait_for_timeout(800)
            page.click('[data-tab="fixed"]')
            page.wait_for_timeout(600)
            page.click("#acctRows [data-acct-view='acc-kb']")
            page.wait_for_timeout(800)
            shot("olb-acct-balance-dark.png")
            res["acct_dark"] = page.evaluate("""() => ({
                rows: document.querySelectorAll('#acctViewList .ahv-row').length,
                after: document.querySelectorAll('#acctViewList .ahv-after').length,
                overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth
            })""")
            if res["acct_dark"]["rows"] != res["acct_dark"]["after"]:
                bad.append("FAIL 다크 모드에서 잔액 줄이 빠짐: %r" % res["acct_dark"])
            page.evaluate("document.documentElement.setAttribute('data-theme', 'light')")
            page.evaluate("() => localStorage.setItem('theme', 'light')")

            b.close()
    finally:
        srv.terminate()

    print(json.dumps(res, ensure_ascii=False, indent=1))
    print("console errors:", errs)
    print("supabase requests:", supabase)
    if errs:
        bad.append("FAIL console/page errors: %r" % errs)
    if supabase:
        bad.append("FAIL supabase requests: %r" % supabase)
    print("VERDICT:", "OK" if not bad else "FAIL")
    for l in bad:
        print(" ", l)
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main())
