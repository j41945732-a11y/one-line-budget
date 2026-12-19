"""한 줄 가계부 v1.4.6 — 버그 3종 수정 검증 (iPhone 390×844).

1) '한재호 6200 이자 800 빌려줌' 어순 — 이자 키워드 뒤 금액이 이자(800), 나머지가 원금(6,200)
2) '2026.12.14 커피 5천' · '12.14 커피 5천' · '12.14 커피 0.45' — 점 표기 날짜가 유령 지출로 잡히지 않고
   해당 날짜(2026-12-14)의 1건으로 기록. 홀로 적은 소수('1.25'·'12.14'·'10.25')와 '10.5 택시'는 그대로 금액.
3) 원금만 정산한 뒤 정산 완료 카드 — 약정 이자가 남아 있어도 실제 정산한 6,200원을 표시,
   이자까지 정산했을 때만 이자 포함 총액(11,000원 등)을 표시.
+ 기존 QA 회귀(빚 미리보기·일반 '이자' 기록·계좌 잔액), 버전 v1.4.6, 콘솔 에러 0, 가로 넘침 0.
"""
import json
import os
import re
import subprocess
import sys
import time
import urllib.request
from datetime import date, timedelta

os.environ["LD_LIBRARY_PATH"] = "/workspace/work/libs/sysroot/usr/lib/x86_64-linux-gnu:" + os.environ.get("LD_LIBRARY_PATH", "")
from playwright.sync_api import sync_playwright

PORT = 8894
ROOT = "/workspace/work/one-line-budget-site"
SHOTS = "/workspace/downloads/one-line-budget-2026-12-20"
UA = ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 "
      "(KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1")


def norm(s):
    return re.sub(r"\s+", " ", s or "").strip()


def seed():
    return {
        "acct:acc-kb": json.dumps({"id": "acc-kb", "name": "국민은행", "alias": "국민", "kind": "bank",
                                   "opening": 500000, "color": "#2461E7", "created": 1}, ensure_ascii=False),
        "budget:2026-12": "400000",
        "meta.startedAt": "2026-12-01",
    }


def dump_ls(page):
    return page.evaluate("""() => { const o = {}; for (let i = 0; i < localStorage.length; i++) {
        const k = localStorage.key(i); o[k] = localStorage.getItem(k); } return o; }""")


def loans(page):
    return page.evaluate("""() => Object.keys(localStorage).filter(k => k.indexOf('loan:') === 0)
        .map(k => JSON.parse(localStorage.getItem(k)))""")


def loan_named(page, name):
    return next((l for l in loans(page) if l.get("name") == name), None)


def txs(page):
    return page.evaluate("""() => Object.keys(localStorage).filter(k => k.indexOf('tx:') === 0)
        .map(k => JSON.parse(localStorage.getItem(k)))""")


def new_txs(page, before_keys):
    return [t for t in txs(page) if ("tx:" + t["id"]) not in before_keys]


def set_input(page, text):
    page.fill("#entryInput", "")
    page.click("#entryInput")
    page.fill("#entryInput", text)
    page.wait_for_timeout(340)


def pv_obj(page):
    return page.evaluate("""() => ({
        pv: document.querySelector('#preview').innerText.replace(/\\s+/g, ' ').trim(),
        line: document.querySelector('#loanLine').innerText.replace(/\\s+/g, ' ').trim(),
        btn: document.querySelector('#submitBtn').disabled ? 'disabled' : document.querySelector('#submitBtn').innerText.trim(),
        dateOn: document.querySelector('#dateBtn').classList.contains('on')
    })""")


def acct_balances(page):
    page.click('[data-tab="fixed"]')
    page.wait_for_timeout(450)
    rows = page.evaluate("""() => [...document.querySelectorAll('#acctRows [data-acct-view]')].map(r => {
        const t = r.querySelector('.acct-bal').textContent.trim();
        const neg = t.indexOf('-') === 0;
        const n = parseInt(t.replace(/[^\\d]/g, ''), 10) || 0;
        return { id: r.getAttribute('data-acct-view'), bal: neg ? -n : n }; })""")
    page.click('[data-tab="home"]')
    page.wait_for_timeout(300)
    return {r["id"]: r["bal"] for r in rows}


def visible_sheet(page):
    return page.evaluate("""() => { const s = [...document.querySelectorAll('#overlay .sheet')].find(x => !x.hidden);
        return s ? s.getAttribute('data-sheet') : null; }""")


def close_sheets(page):
    page.evaluate("""() => { document.querySelectorAll('#overlay .sheet').forEach(s => { if (!s.hidden) s.querySelector('.sheet-x').click(); }); }""")
    page.wait_for_timeout(250)


def overflow(page):
    return page.evaluate("""() => ({ vw: innerWidth, docSW: document.documentElement.scrollWidth,
        bodySW: document.body.scrollWidth })""")


def sheet_overflow(page):
    return page.evaluate("""() => {
        const s = [...document.querySelectorAll('#overlay .sheet')].find(x => !x.hidden);
        if (!s) return null;
        const r = s.getBoundingClientRect();
        let bad = [];
        s.querySelectorAll('*').forEach(el => {
            const q = el.getBoundingClientRect();
            if (q.width === 0 && q.height === 0) return;
            const cs = getComputedStyle(el);
            if (cs.display === 'none' || cs.visibility === 'hidden') return;
            if (q.right - r.right > 0.5 || r.left - q.left > 0.5 || el.scrollWidth - el.clientWidth > 1)
                bad.push({ tag: el.tagName, id: el.id, cls: String(el.className).slice(0, 40) });
        });
        return { sheet: s.getAttribute('data-sheet'), sw: s.scrollWidth, cw: s.clientWidth, bad: bad };
    }""")


def open_loan_sheet(page):
    page.click('[data-tab="fixed"]')
    page.wait_for_timeout(420)
    page.click("#loanHomeAll")
    page.wait_for_timeout(450)


def settled_cards(page):
    """정산 완료 목록을 펼쳐 각 카드의 이름·큰 금액·아랫줄을 돌려준다."""
    open_loan_sheet(page)
    if not page.is_visible("#loanSettledList"):
        page.click("#loanSettledToggle")
        page.wait_for_timeout(400)
    return page.evaluate("""() => [...document.querySelectorAll('#loanSettledList .loan-row')].map(r => ({
        name: (r.querySelector('.loan-name') || {}).textContent || '',
        amt: (r.querySelector('.loan-amt') || {}).textContent.trim(),
        sub: (r.querySelector('.loan-sub') || {}).textContent || '',
        intr: r.querySelector('.loan-interest') ? r.querySelector('.loan-interest').textContent.replace(/\\s+/g, ' ').trim() : ''
    }))""")


def main():
    srv = subprocess.Popen([sys.executable, "-m", "http.server", str(PORT), "--bind", "127.0.0.1"],
                           cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(1.2)
    os.makedirs(SHOTS, exist_ok=True)
    errs, results = [], []
    url = "http://127.0.0.1:%d/index.html" % PORT

    def check(name, cond, detail=""):
        results.append((bool(cond), name, detail))
        print(("PASS " if cond else "FAIL ") + name + ((" :: " + str(detail)) if detail and not cond else ""))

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
            today = page.evaluate("""() => { const d = new Date(), p = n => String(n).padStart(2, '0');
                return d.getFullYear() + '-' + p(d.getMonth() + 1) + '-' + p(d.getDate()); }""")
            y = date.fromisoformat(today)

            def this_year_on(month, day):
                iso = "%04d-%02d-%02d" % (y.year, month, day)
                if iso > today:
                    iso = "%04d-%02d-%02d" % (y.year - 1, month, day)
                return iso

            dec14 = this_year_on(12, 14)
            page.evaluate("""(d) => { localStorage.clear();
                Object.keys(d).forEach(k => localStorage.setItem(k, d[k])); }""", seed())
            page.reload(wait_until="load")
            page.wait_for_timeout(850)

            # ---------- 0) 버전 ----------
            page.click("#menuBtn"); page.wait_for_timeout(450)
            page.click('[data-dw-sheet="about"]'); page.wait_for_timeout(550)
            ver = (page.text_content("#aboutVer") or "").strip()
            check("버전 v1.4.6", ver == "v1.4.6", ver)
            close_sheets(page)
            page.keyboard.press("Escape"); page.wait_for_timeout(250)

            # ========== 1) 어순: '한재호 6200 이자 800 빌려줌' ==========
            set_input(page, "한재호 6200 이자 800 빌려줌")
            o = pv_obj(page)
            check("어순① 미리보기: 원금 6,200 · 이자 +800 · 총 7,000",
                  "받을 돈 6,200원 (이자 +800원 · 총 7,000원)" in o["pv"], o["pv"])
            check("어순① 안내 줄: 6,200원으로 등록 · 이자 +800원",
                  "빌려준 돈 6,200원으로 등록" in o["line"] and "이자 +800원 (총 7,000원)" in o["line"], o["line"])
            page.screenshot(path=SHOTS + "/v146-01-loan-order.png")

            set_input(page, "한재호 6200 빌려줌 이자 800")
            o2 = pv_obj(page)
            check("어순② '빌려줌 이자 800'도 원금 6,200 · 이자 +800",
                  "받을 돈 6,200원 (이자 +800원 · 총 7,000원)" in o2["pv"], o2["pv"])

            set_input(page, "박민수 3000 이자 500 빌려줌")
            o3 = pv_obj(page)
            check("어순③ 다른 금액도 원금 3,000 · 이자 +500",
                  "받을 돈 3,000원 (이자 +500원 · 총 3,500원)" in o3["pv"], o3["pv"])

            set_input(page, "주환 10000 이자 1000 빌림")
            o4 = pv_obj(page)
            check("어순④ 빌림: 갚을 돈 10,000 · 이자 1,000 · 총 11,000",
                  "갚을 돈 10,000원 (이자 1,000원 · 총 11,000원)" in o4["pv"], o4["pv"])

            set_input(page, "한재호 6200 이자 800")
            o5 = pv_obj(page)
            check("회귀: 빌림/빌려줌 없는 '한재호 6200 이자 800'은 일반 기록 2건",
                  "2건 감지" in o5["pv"] and "한재호 -6,200" in o5["pv"] and "이자 +800" in o5["pv"]
                  and "빌려준 돈 등록" not in o5["pv"], o5["pv"])

            # 실제 저장
            set_input(page, "한재호 6200 이자 800 빌려줌")
            page.click("#submitBtn"); page.wait_for_timeout(950)
            L = loan_named(page, "한재호")
            check("어순 저장: 원금 6200 · 이자 800 · 등록 로그도 원금 6200/이자 800",
                  bool(L) and L["amount"] == 6200 and L["interest"] == 800 and L["dir"] == "lend"
                  and (L.get("logs") or [{}])[0].get("amount") == 6200 and (L.get("logs") or [{}])[0].get("interest") == 800,
                  {k: (L or {}).get(k) for k in ("dir", "name", "amount", "interest", "logs")})
            bal = acct_balances(page)
            check("등록 시 자산 차감은 원금 6,200원만 (국민은행 493,800원)", bal.get("acc-kb") == 500000 - 6200, bal)

            # 미정산 카드: 이자 포함 총액 7,000원
            open_loan_sheet(page)
            card = page.evaluate("""() => { const r = document.querySelector('#loanList .loan-row');
                return r ? { amt: r.querySelector('.loan-amt').textContent.trim(),
                             intr: r.querySelector('.loan-interest').textContent.replace(/\\s+/g, ' ').trim() } : null; }""")
            check("미정산 카드: 7,000원 · 원금 6,200원 · 이자 800원",
                  bool(card) and card["amt"] == "7,000원" and "원금 6,200원" in card["intr"] and "이자 800원" in card["intr"], card)
            so = sheet_overflow(page)
            check("빚 시트 가로 넘침 없음", bool(so) and so["sw"] <= so["cw"] + 1 and not so["bad"], so)
            close_sheets(page)
            page.click('[data-tab="home"]'); page.wait_for_timeout(300)

            # ========== 2) 점(.) 표기 날짜 ==========
            dot_cases = [
                ("2026.12.14 커피 5천", ["📅 12월 14일", "커피", "-5,000원"], ["20,261,200", "3건 감지", "14원"]),
                ("12.14 커피 5천", ["📅 12월 14일", "커피", "-5,000원"], ["121,400", "12만", "2건 감지"]),
                ("12.14 커피 0.45", ["📅 12월 14일", "커피", "-4,500원"], ["121,400", "12만", "2건 감지"]),
                ("12.14 GS25 4천5백", ["📅 12월 14일", "GS25", "-4,500원"], ["121,400", "12만"]),
                ("2026.12.14", ["금액을 못 찾았어요"], ["20,261,200", "14원"]),
            ]
            for q, wants, nots in dot_cases:
                set_input(page, q)
                o = pv_obj(page)
                ok = all(w in o["pv"] for w in wants) and all(n not in o["pv"] for n in nots)
                check("날짜 '%s'" % q, ok, o["pv"])
                if "커피" in " ".join(wants) or "GS25" in " ".join(wants):
                    check("날짜 '%s' 달력 버튼 켜짐" % q, o["dateOn"], o)

            money_cases = [
                ("1.25", ["-12,500원"], ["📅"]),
                ("12.14", ["-121,400원"], ["📅"]),
                ("10.25", ["-102,500원"], ["📅"]),
                ("01.25", ["-12,500원"], ["📅"]),
                ("10.5 택시", ["택시", "-105,000원"], ["📅"]),
                ("12.14원", ["-121,400원"], ["📅"]),
                ("12.14만", ["-121,400원"], ["📅"]),
            ]
            for q, wants, nots in money_cases:
                set_input(page, q)
                o = pv_obj(page)
                ok = all(w in o["pv"] for w in wants) and all(n not in o["pv"] for n in nots)
                check("금액 회귀 '%s'" % q, ok, o["pv"])
            page.screenshot(path=SHOTS + "/v146-02-dot-date.png")

            # 실제 저장: 유령 지출 없이 1건, 날짜 2026-12-14
            before = set(dump_ls(page).keys())
            for q, want_name, want_amt in [("2026.12.14 커피 5천", "커피", 5000),
                                           ("12.14 커피 5천", "커피", 5000),
                                           ("12.14 커피 0.45", "커피", 4500)]:
                set_input(page, q)
                bk = set(dump_ls(page).keys())
                page.click("#submitBtn"); page.wait_for_timeout(800)
                nt = new_txs(page, bk)
                got = [(t.get("name"), t.get("amount"), t.get("date")) for t in nt]
                check("날짜 저장 '%s': %d건 · %s %d원 · %s" % (q, len(nt), want_name, want_amt, dec14),
                      len(nt) == 1 and got[0] == (want_name, want_amt, dec14), got)

            # ========== 3) 원금만 정산 후 정산 완료 카드 ==========
            set_input(page, "한재호 6200")
            o = pv_obj(page)
            check("빠른 정산 미리보기: 받을 돈 정산 (+6,200원) · 다 정산돼요",
                  "받을 돈 정산 (+6,200원)" in o["pv"] and "이걸로 다 정산돼요" in o["line"], o)
            bk = set(dump_ls(page).keys())
            page.click("#submitBtn"); page.wait_for_timeout(950)
            L = loan_named(page, "한재호")
            hist = L.get("history") or []
            slogs = [g for g in (L.get("logs") or []) if g.get("type") == "settle"]
            check("원금만 정산: settled · history 6,200 · 정산 로그 이자 0",
                  L.get("settled") is True and len(hist) == 1 and hist[0].get("amount") == 6200
                  and len(slogs) == 1 and slogs[0].get("amount") == 6200 and (slogs[0].get("interest") or 0) == 0,
                  {"settled": L.get("settled"), "history": hist, "slogs": slogs})
            check("원금만 정산: 이자 수입 내역은 생기지 않음",
                  not any(t.get("name") == "한재호 이자" for t in txs(page)), [t.get("name") for t in txs(page)])

            cards = settled_cards(page)
            hc = next((c for c in cards if c["name"] == "한재호"), None)
            check("정산 완료 카드(원금만): 한재호 6,200원",
                  bool(hc) and hc["amt"] == "6,200원" and "7,000원" not in json.dumps(hc, ensure_ascii=False), hc)
            check("정산 완료 카드(원금만): 아랫줄 '원금 6,200원 · 이자 800원 미정산'",
                  bool(hc) and "원금 6,200원" in hc["intr"] and "800원 미정산" in hc["intr"], hc)
            page.screenshot(path=SHOTS + "/v146-03-settled-principal.png")
            so = sheet_overflow(page)
            check("정산 완료 목록 시트 가로 넘침 없음", bool(so) and so["sw"] <= so["cw"] + 1 and not so["bad"], so)

            # 상세(수정) 시트도 실제 정산 금액 6,200원으로
            page.click('#loanSettledList .loan-row[data-loan-edit="%s"] .loan-main' % L["id"])
            page.wait_for_timeout(500)
            ld = norm(page.inner_text("#loanDesc"))
            check("정산 완료 빚 상세: 정산 금액 6,200원 · 이자 800원은 미정산",
                  "정산 금액 6,200원" in ld and "원금 6,200원" in ld and "800원은 미정산" in ld and "7,000원" not in ld, ld)
            so2 = sheet_overflow(page)
            check("빚 상세 시트 가로 넘침 없음", bool(so2) and so2["sw"] <= so2["cw"] + 1 and not so2["bad"], so2)
            close_sheets(page)
            page.click('[data-tab="home"]'); page.wait_for_timeout(300)

            # 이자까지 정산한 경우 → 이자 포함 총액 표시
            set_input(page, "김민수 10000 이자 1000 빌려줌")
            page.click("#submitBtn"); page.wait_for_timeout(950)
            KM = loan_named(page, "김민수")
            check("김민수 빚 등록: 원금 10,000 · 이자 1,000", bool(KM) and KM["amount"] == 10000 and KM["interest"] == 1000)
            set_input(page, "김민수 11000")
            o = pv_obj(page)
            check("이자 포함 정산 미리보기 (+10,000원 + 초과 1,000원)",
                  "받을 돈 정산 (+10,000원" in o["pv"] and "1,000원 수입" in o["pv"], o["pv"])
            page.click("#submitBtn"); page.wait_for_timeout(950)
            KM = loan_named(page, "김민수")
            ks = [g for g in (KM.get("logs") or []) if g.get("type") == "settle"]
            check("이자까지 정산: settled · 정산 로그 이자 1,000",
                  KM.get("settled") is True and len(ks) == 1 and ks[0].get("interest") == 1000,
                  {"settled": KM.get("settled"), "logs": KM.get("logs")})
            check("이자 수입 내역 '김민수 이자' +1,000원",
                  any(t.get("name") == "김민수 이자" and t.get("amount") == 1000 and t.get("type") == "in" for t in txs(page)))

            cards = settled_cards(page)
            kc = next((c for c in cards if c["name"] == "김민수"), None)
            hc = next((c for c in cards if c["name"] == "한재호"), None)
            check("정산 완료 카드(이자 포함): 김민수 11,000원 · 원금 10,000원 · 이자 1,000원",
                  bool(kc) and kc["amt"] == "11,000원" and "원금 10,000원" in kc["intr"] and "이자 1,000원" in kc["intr"], kc)
            check("한재호 카드는 그대로 6,200원", bool(hc) and hc["amt"] == "6,200원", hc)
            page.screenshot(path=SHOTS + "/v146-04-settled-with-interest.png")
            close_sheets(page)
            page.click('[data-tab="home"]'); page.wait_for_timeout(300)

            # 정산 시트(기본값 = 원금+이자)로 정산하는 경우도 이자 포함 총액
            set_input(page, "박지훈 8000 이자 500 빌려줌")
            page.click("#submitBtn"); page.wait_for_timeout(950)
            BJ = loan_named(page, "박지훈")
            check("박지훈 빚 등록: 원금 8,000 · 이자 500", bool(BJ) and BJ["amount"] == 8000 and BJ["interest"] == 500)
            page.click('[data-tab="fixed"]'); page.wait_for_timeout(420)
            page.click("#loanHomeAll"); page.wait_for_timeout(450)
            page.click('#loanList .loan-row[data-loan-edit="%s"] [data-loan-settle]' % BJ["id"])
            page.wait_for_timeout(500)
            check("정산 시트 기본값 = 원금+이자 8,500", page.input_value("#settleAmount") == "8,500", page.input_value("#settleAmount"))
            page.click("#settleSave"); page.wait_for_timeout(950)
            BJ = loan_named(page, "박지훈")
            check("정산 시트 정산: settled · 정산 로그 이자 500",
                  BJ.get("settled") is True and any(g.get("type") == "settle" and g.get("interest") == 500 for g in (BJ.get("logs") or [])),
                  BJ.get("logs"))
            cards = settled_cards(page)
            bc = next((c for c in cards if c["name"] == "박지훈"), None)
            check("정산 완료 카드(시트): 박지훈 8,500원 · 원금 8,000원 · 이자 500원",
                  bool(bc) and bc["amt"] == "8,500원" and "원금 8,000원" in bc["intr"] and "이자 500원" in bc["intr"], bc)
            close_sheets(page)
            page.click('[data-tab="home"]'); page.wait_for_timeout(300)

            # 가로 넘침 확인 (홈)
            page.evaluate("window.scrollTo(0,0)")
            ov = overflow(page)
            check("홈 가로 넘침 없음 (390px)", ov["docSW"] <= 390 and ov["bodySW"] <= 390, ov)
            check("콘솔·페이지 에러 0", not errs, errs)
            b.close()
    finally:
        srv.terminate()

    fails = [r for r in results if not r[0]]
    print("\n==== v1.4.6 QA: %d/%d PASS, %d FAIL ====" % (len(results) - len(fails), len(results), len(fails)))
    for _, name, detail in fails:
        print(" FAIL", name, "::", detail)
    print("SHOTS:", SHOTS)
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main())
