"""한 줄 가계부 v1.4.3+ — 빚 초과 정산 자동 수입 + 이자 + 같은 이름 합산 + 변동 내역 + 최근 내역 표시 검증.

Playwright 390×844 모바일 뷰포트. 실제 미니앱 보관함은 건드리지 않고
정적 서버 + localStorage만 쓴다(시드는 미니앱에 저장돼 있던 37키 스냅샷 그대로,
qa/over_settle_seed.json — 단, 기존 '한재호 7,700,000원' 빚 한 건은 시나리오 분리를 위해
테스트 안에서 정산 완료 처리한다).

검증 목록:
 0) 37키 저장 데이터 로드, 버전 v1.4.3+, 콘솔 에러 0
 1) [이자 키워드·최근 내역] '한재호 6200 빌려줌 이자 800'
    - 미리보기 '받을 돈 6,200원 (이자 +800원 · 총 7,000원)', 자산은 원금 6,200원만 차감
    - 홈 최근 내역에 '빌려준 돈 · 한재호 · 이자 +800원 · -6,200원' 줄이 뜸
    - 최근 내역 줄을 누르면 빚 상세 시트(변동 내역) 열림
    - 카드 오른쪽 금액 이자 포함 총액 '7,000원' + 아랫줄 '원금 6,200원 · 이자 800원', '받을 돈' 합계도 이자 포함
    - 정산 기본값 7,000원 + '원금 6,200원 정산 + 이자 800원은 수입으로 자동 기록돼요'
    - 저장 → 원금 정산 + 한재호 이자 +800원 수입 + 자산 +7,000원, 지출 통계 불변
 2) [같은 이름 합산] '한재호 3000 빌려줌 이자 500' 후 '한재호 4000 빌려줌'
    - 새 카드 대신 합산(총 7,000원·이자 500원·logs 2줄), 자산은 새 4,000원만 추가 차감
    - 합산 후 빚을 눌러 변동 내역 2줄(+3,000원 이자 +500원 / +4,000원) 표시 + 스크린샷
    - 합산 빚 정산 시 원금 7,000 + 이자 500 수입, 계좌 반영 정확
 3) [빠른 입력 초과 정산] '한재호 7000' → 원금 6,200원 정산 + 초과 800원 수입
 4) [정산 시트 초과 정산] 이자 없는 빚에 7000 입력 → 초과 800원 수입 안내·저장
 5) [borrow] '최재성 13000' 초과 갚기 → 12,500 정산 + 500 지출
    '주환 10000 빌림 이자 1000' → 갚을 돈 10,000원(이자 1,000원·총 11,000원), 정산 시 지출 1,000원
 6) [빚 시트] 이자 (선택) 입력칸·시트 합산·수정·logs 유지, 가로 넘침 없음
 7) 회귀: 빚 없는 '한재호 7000'·'이자 800'·'치킨 2만'은 일반 기록
 8) 기존 37키 보존, 기존 중복 미정산 빚(같은 이름) 로드 시 안전 합산 + 자산 불변
 9) 스크린샷 downloads/budget-over-settle.png, downloads/budget-loan-logs.png
"""
import json
import os
import re
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timezone, timedelta

os.environ["LD_LIBRARY_PATH"] = "/workspace/work/libs/sysroot/usr/lib/x86_64-linux-gnu:" + os.environ.get("LD_LIBRARY_PATH", "")

from playwright.sync_api import sync_playwright

PORT = 8867
ROOT = "/workspace/work/one-line-budget-site"
SHOT = "/workspace/downloads/budget-over-settle.png"
SHOT_LOGS = "/workspace/downloads/budget-loan-logs.png"
SEED = os.path.join(os.path.dirname(os.path.abspath(__file__)), "over_settle_seed.json")
UA = ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 "
      "(KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1")
TODAY = datetime.now(timezone(timedelta(hours=9))).strftime("%Y-%m-%d")
MD = "%d/%d" % (int(TODAY[5:7]), int(TODAY[8:10]))

FI = "loan:mxlk6kps-43vmx"          # 기존 한재호 7,700,000 빚 (테스트 픽스처로 정산 완료 처리)
CHOI = "loan:mxq5905j-ffrtk"        # 최재성 12,500 빚 (초과 갚기 시나리오에서 정산)
CASH = "mxna3ced-pgk49"             # 현금 자산 id


def norm(s):
    return re.sub(r"\s+", " ", s or "").strip()


def dump_ls(page):
    return page.evaluate("""() => { const o = {}; for (let i = 0; i < localStorage.length; i++) {
        const k = localStorage.key(i); o[k] = localStorage.getItem(k); } return o; }""")


def loans(page):
    return page.evaluate("""() => { const o = []; for (let i = 0; i < localStorage.length; i++) {
        const k = localStorage.key(i); if (k.indexOf('loan:') === 0) o.push(JSON.parse(localStorage.getItem(k))); }
        return o; }""")


def loan_by_id(page, lid):
    return page.evaluate("(id) => { const l = localStorage.getItem('loan:' + id); return l ? JSON.parse(l) : null; }", lid)


def new_txs(page, before_keys):
    out = []
    for k in page.evaluate("""() => Object.keys(localStorage).filter(k => k.indexOf('tx:') === 0)"""):
        if k not in before_keys:
            out.append(page.evaluate("(k) => JSON.parse(localStorage.getItem(k))", k))
    return out


def set_input(page, text):
    page.fill("#entryInput", "")
    page.click("#entryInput")
    page.fill("#entryInput", text)
    page.wait_for_timeout(340)


def pv_text(page):
    return norm(page.evaluate("document.querySelector('#preview').innerText"))


def line_text(page):
    return norm(page.evaluate("document.querySelector('#loanLine').innerText"))


def toast_text(page):
    return norm(page.evaluate("document.querySelector('#toast').innerText"))


def recent_texts(page):
    return [norm(x) for x in page.evaluate("""() => [...document.querySelectorAll('#recentRows .row')].map(r => r.innerText)""")]


def acct_balances(page):
    page.click('[data-tab="fixed"]')
    page.wait_for_timeout(450)
    rows = page.evaluate("""() => [...document.querySelectorAll('#acctRows [data-acct-view]')].map(r => {
        const t = r.querySelector('.acct-bal').textContent.trim();
        const neg = t.indexOf('-') === 0;
        const n = parseInt(t.replace(/[^\\d]/g, ''), 10) || 0;
        return { id: r.getAttribute('data-acct-view'), bal: neg ? -n : n }; })""")
    page.click('[data-tab="home"]')
    page.wait_for_timeout(350)
    return {r["id"]: r["bal"] for r in rows}


def visible_sheet(page):
    return page.evaluate("""() => { const s = [...document.querySelectorAll('#overlay .sheet')].find(x => !x.hidden);
        return s ? s.getAttribute('data-sheet') : null; }""")


def close_sheets(page):
    page.evaluate("""() => { document.querySelectorAll('#overlay .sheet').forEach(s => { if (!s.hidden) s.querySelector('.sheet-x').click(); }); }""")
    page.wait_for_timeout(250)


def open_settle_for(page, loan_id):
    page.click('[data-tab="fixed"]')
    page.wait_for_timeout(450)
    page.click("#loanHomeAll")
    page.wait_for_timeout(450)
    page.click('#loanList .loan-row[data-loan-edit="%s"] [data-loan-settle]' % loan_id)
    page.wait_for_timeout(500)


def open_edit_for(page, loan_id):
    page.click('[data-tab="fixed"]')
    page.wait_for_timeout(450)
    page.click("#loanHomeAll")
    page.wait_for_timeout(450)
    page.click('#loanList .loan-row[data-loan-edit="%s"] .loan-main' % loan_id)
    page.wait_for_timeout(500)


def doc_check(page):
    return page.evaluate("""() => {
        const de = document.documentElement, b = document.body;
        const s = [...document.querySelectorAll('#overlay .sheet')].find(x => !x.hidden);
        const r = s ? s.getBoundingClientRect() : null;
        let bad = [];
        if (s) s.querySelectorAll('*').forEach(el => {
            const q = el.getBoundingClientRect();
            if (q.width === 0 && q.height === 0) return;
            const cs = getComputedStyle(el);
            if (cs.display === 'none' || cs.visibility === 'hidden') return;
            if (q.right - r.right > 0.5 || r.left - q.left > 0.5 || el.scrollWidth - el.clientWidth > 1)
                bad.push({tag: el.tagName, id: el.id, cls: String(el.className).slice(0, 40)});
        });
        return { vw: innerWidth, docSW: de.scrollWidth, bodySW: b.scrollWidth,
                 sheet: s ? s.getAttribute('data-sheet') : null,
                 sw: s ? s.scrollWidth : 0, cw: s ? s.clientWidth : 0, bad: bad };
    }""")


def pill_inc(page):
    t = page.inner_text("#balancePill")
    m = re.search(r"([+-]?[\d,]+)\s*원", t)
    if not m:
        return None
    s = m.group(1).replace(",", "")
    return int(s)


def main():
    seed_raw = json.load(open(SEED, encoding="utf-8"))
    assert len(seed_raw) == 37, len(seed_raw)

    srv = subprocess.Popen([sys.executable, "-m", "http.server", str(PORT), "--bind", "127.0.0.1"],
                           cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(1.2)
    os.makedirs(os.path.dirname(SHOT), exist_ok=True)
    errs, supabase, bad, notes = [], [], [], []

    def check(cond, msg):
        if cond:
            notes.append("OK   " + msg)
        else:
            bad.append("FAIL " + msg)

    try:
        urllib.request.urlopen("http://127.0.0.1:%d/index.html" % PORT, timeout=5).read()
        with sync_playwright() as p:
            b = p.chromium.launch()
            ctx = b.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2,
                                is_mobile=True, has_touch=True, user_agent=UA,
                                locale="ko-KR", timezone_id="Asia/Seoul")
            page = ctx.new_page()
            page.on("pageerror", lambda e: errs.append("pageerror: " + str(e)))
            page.on("console", lambda m: errs.append("console.error: " + m.text) if m.type == "error" else None)
            page.on("request", lambda r: supabase.append(r.url) if "supabase.co" in r.url else None)

            page.goto("http://127.0.0.1:%d/index.html" % PORT, wait_until="load")
            page.evaluate("""(d) => { localStorage.clear();
                Object.keys(d).forEach(k => localStorage.setItem(k, d[k])); }""", seed_raw)
            page.reload(wait_until="load")
            page.wait_for_timeout(900)

            # ---------- 0) 초기 상태 (37키 보존 로드 + 버전) ----------
            orig = dump_ls(page)
            check(len(orig) == 37, "초기 저장 키 37개 (실제 %d)" % len(orig))
            page.click("#menuBtn"); page.wait_for_timeout(450)
            page.click('[data-dw-sheet="about"]'); page.wait_for_timeout(550)
            ver = (page.text_content("#aboutVer") or "").strip()
            check(ver == "v1.4.3", "버전 v1.4.3 (실제 %r)" % ver)
            close_sheets(page)
            page.keyboard.press("Escape"); page.wait_for_timeout(250)

            bal0 = acct_balances(page)
            out0 = page.inner_text("#totalOut").strip()
            inc0 = pill_inc(page)
            notes.append("INFO 초기 받을 돈 %s / 갚을 돈 %s / 잔액 %s / 수입 %s" % (
                page.inner_text("#loanHomeLend").strip(), page.inner_text("#loanHomeBorrow").strip(), bal0, inc0))

            # ---------- 픽스처: 기존 한재호 7,700,000 빚 정산 완료(시나리오 분리) ----------
            page.evaluate("""(k) => { const l = JSON.parse(localStorage.getItem(k));
                l.settled = true; l.settledAt = '2026-12-17'; l.settleAccountId = '';
                l.history = [{date: '2026-12-17', amount: l.amount, accountId: '', created: 1797500000000}];
                localStorage.setItem(k, JSON.stringify(l)); }""", FI)
            page.reload(wait_until="load")
            page.wait_for_timeout(800)
            fixture_snap = dump_ls(page)
            check(page.inner_text("#loanHomeLend").strip() == "2,960,000원",
                  "픽스처 후 받을 돈 2,960,000원 (실제 %r)" % page.inner_text("#loanHomeLend").strip())
            check(acct_balances(page) == bal0, "픽스처는 자산 잔액을 바꾸지 않음")
            out0 = page.inner_text("#totalOut").strip()
            inc0 = pill_inc(page)

            # ========== 1) 이자 키워드 + 최근 내역 + 변동 내역 + 정산 ==========
            set_input(page, "한재호 6200 빌려줌 이자 800")
            pv, ln, btn = pv_text(page), line_text(page), page.text_content("#submitBtn").strip()
            check("받을 돈 6,200원 (이자 +800원 · 총 7,000원)" in pv, "이자 미리보기 배지: %r" % pv)
            check("빌려준 돈 등록" in pv, "미리보기 빌려준 돈 등록")
            check("이자 +800원 (총 7,000원)" in ln and "-6,200원" in ln and "-7,000원" not in ln,
                  "이자 안내 줄(자산은 원금만): %r" % ln)
            check(btn == "빌려준 돈 등록", "버튼 빌려준 돈 등록 (실제 %r)" % btn)

            before = dump_ls(page)
            before_tx = [k for k in before if k.startswith("tx:")]
            page.click("#submitBtn")
            page.wait_for_timeout(950)
            after = dump_ls(page)
            new_loans = [l for l in loans(page) if ("loan:" + l["id"]) not in before]
            check(len(new_loans) == 1, "새 빚 1건 등록 (실제 %d)" % len(new_loans))
            L2 = new_loans[0] if new_loans else {}
            accA = L2.get("accountId", "")
            check(L2.get("dir") == "lend" and L2.get("name") == "한재호"
                  and L2.get("amount") == 6200 and L2.get("interest") == 800 and bool(accA),
                  "저장된 빚(원금 6200·이자 800): %r" % {k: L2.get(k) for k in ('dir', 'name', 'amount', 'interest', 'accountId')})
            logs2 = L2.get("logs") or []
            check(len(logs2) == 1 and logs2[0].get("type") == "add" and logs2[0].get("amount") == 6200
                  and logs2[0].get("interest") == 800 and logs2[0].get("date") == TODAY,
                  "등록 logs 1줄: %r" % logs2)
            check([k for k in after if k.startswith("tx:")] == before_tx, "빚 등록만으로는 수입/지출 내역이 생기지 않음")
            tmsg = toast_text(page)
            check("이자 +800원 (총 7,000원)" in tmsg and "-6,200원" in tmsg, "등록 토스트: %r" % tmsg)

            # 최근 내역에 방금 등록한 빚이 뜨는지 (홈 탭)
            rec = recent_texts(page)
            lrows = page.evaluate("""(id) => [...document.querySelectorAll('#recentRows .loan-ev[data-loan-open="' + id + '"]')]
                .map(r => r.innerText.replace(/\\s+/g, ' ').trim())""", L2["id"])
            check(any(("빌려준 돈" in r and "한재호" in r and "이자 +800원" in r and "-6,200원" in r) for r in lrows),
                  "홈 최근 내역에 빚 등록 줄 표시: %r" % lrows)

            # 지출·수입 통계 불변 (원금은 통계에 안 잡힘)
            check(page.inner_text("#totalOut").strip() == out0, "빚 등록 후 총 지출 불변 (%s)" % page.inner_text("#totalOut").strip())
            check(pill_inc(page) == inc0, "빚 등록 후 이번 달 수입 불변 (%s)" % page.inner_text("#balancePill").strip())

            bal1 = acct_balances(page)
            check(bal1.get(accA) == bal0.get(accA, 0) - 6200,
                  "자산은 원금 6,200원만 차감: %d → %d" % (bal0.get(accA, 0), bal1.get(accA, 0)))

            # 최근 내역 빚 줄을 누르면 빚 상세(변동 내역) 시트
            page.click('#recentRows .loan-ev[data-loan-open="%s"]' % L2["id"])
            page.wait_for_timeout(550)
            check(visible_sheet(page) == "loan", "최근 내역 빚 줄 클릭 → 빚 상세 시트 (실제 %r)" % visible_sheet(page))
            ll_vis = page.evaluate("() => !document.querySelector('#loanLogsWrap').hidden")
            ll_txt = norm(page.inner_text("#loanLogList"))
            check(ll_vis and MD in ll_txt and "+6,200원 (이자 +800원)" in ll_txt,
                  "빚 상세 변동 내역 1줄(%s · +6,200원 (이자 +800원)): %r" % (MD, ll_txt))
            dc = doc_check(page)
            check(dc["docSW"] <= dc["vw"] and dc["sw"] <= dc["cw"] and not dc["bad"], "빚 상세 시트 가로 넘침 없음: %r" % dc)
            close_sheets(page)

            # 카드 표시 + 정산 시트
            page.click('[data-tab="fixed"]'); page.wait_for_timeout(450)
            check(page.inner_text("#loanHomeLend").strip() == "2,967,000원",
                  "받을 돈 합계 +6,200원 + 이자 800원 = 2,967,000원 (실제 %r)" % page.inner_text("#loanHomeLend").strip())
            card = norm(page.inner_text("#loanHomeList"))
            amt2 = page.evaluate("""(id) => { const r = document.querySelector('#loanHomeList .loan-row[data-loan-edit="' + id + '"] .loan-amt');
                return r ? r.innerText.trim() : ''; }""", L2["id"])
            check("원금 6,200원 · 이자 800원" in card and "(총" not in card, "홈 카드 이자 표시: %r" % card)
            check(amt2 == "7,000원", "홈 카드 오른쪽 금액 = 이자 포함 총액 7,000원 (실제 %r)" % amt2)
            page.click("#loanHomeAll"); page.wait_for_timeout(450)
            lst = norm(page.inner_text("#loanList"))
            amt2s = page.evaluate("""(id) => { const r = document.querySelector('#loanList .loan-row[data-loan-edit="' + id + '"] .loan-amt');
                return r ? r.innerText.trim() : ''; }""", L2["id"])
            check("원금 6,200원 · 이자 800원" in lst, "빚 시트 카드 이자 표시")
            check(amt2s == "7,000원", "빚 시트 카드 오른쪽 금액 = 이자 포함 총액 7,000원 (실제 %r)" % amt2s)
            check(page.inner_text("#loanLendSum").strip() == "2,967,000원",
                  "빚 시트 받을 돈 합계도 이자 포함 2,967,000원 (실제 %r)" % page.inner_text("#loanLendSum").strip())
            page.click('#loanList .loan-row[data-loan-edit="%s"] [data-loan-settle]' % L2["id"])
            page.wait_for_timeout(500)
            check(visible_sheet(page) == "settle", "정산 시트 열림 (실제 %r)" % visible_sheet(page))
            check(page.input_value("#settleAmount") == "7,000", "정산 기본값 원금+이자 7,000 (실제 %r)" % page.input_value("#settleAmount"))
            sl = norm(page.inner_text("#settleLeft"))
            check(sl == "원금 6,200원 정산 + 이자 800원은 수입으로 자동 기록돼요", "정산 안내 문구: %r" % sl)
            check("이자 800원 (총 7,000원)" in norm(page.inner_text("#settleDesc")), "정산 시트 설명에 이자 표시")
            check(page.text_content("#settleSave").strip() == "원금 정산 + 이자 수입 기록",
                  "정산 버튼 문구: %r" % page.text_content("#settleSave").strip())
            note = norm(page.inner_text("#settleNote"))
            check("한재호 이자" in note and "수입" in note, "정산 참고 문구: %r" % note)
            try:
                page.wait_for_function("() => !document.querySelector('#toast').classList.contains('show')", timeout=6000)
            except Exception:
                pass
            page.wait_for_timeout(200)
            page.screenshot(path=SHOT)

            before = dump_ls(page)
            page.click("#settleSave")
            page.wait_for_timeout(950)
            L2s = loan_by_id(page, L2["id"])
            hist = L2s.get("history") or []
            check(L2s.get("settled") is True and L2s.get("interest") == 800 and len(hist) == 1
                  and hist[0]["amount"] == 6200 and hist[0].get("accountId") == accA,
                  "정산 저장: settled + history 6,200 + 이자 유지")
            logs2s = L2s.get("logs") or []
            check(len(logs2s) == 2 and logs2s[1].get("type") == "settle" and logs2s[1].get("amount") == 6200
                  and logs2s[1].get("interest") == 800, "정산 logs 추가: %r" % logs2s)
            ntx = new_txs(page, before)
            T = ntx[0] if len(ntx) == 1 else {}
            check(len(ntx) == 1 and T.get("name") == "한재호 이자" and T.get("amount") == 800 and T.get("type") == "in"
                  and T.get("cat") == "income" and T.get("accountId") == accA and T.get("date") == TODAY,
                  "수입 내역 '한재호 이자' +800원: %r" % {k: T.get(k) for k in ('name', 'amount', 'type', 'cat', 'accountId', 'date')})
            tmsg = toast_text(page)
            check("받을 돈 6,200원 정산 완료" in tmsg and "이자 800원 수입 기록" in tmsg and "+7,000원" in tmsg,
                  "정산 토스트: %r" % tmsg)
            bal2 = acct_balances(page)
            check(bal2.get(accA) == bal0.get(accA, 0) + 800,
                  "자산 잔액 최초 대비 +800원: %d → %d (기대 %d)" % (bal0.get(accA, 0), bal2.get(accA, 0), bal0.get(accA, 0) + 800))
            check(page.inner_text("#loanHomeLend").strip() == "2,960,000원",
                  "정산 후 받을 돈 합계 복귀 (실제 %r)" % page.inner_text("#loanHomeLend").strip())
            check(page.inner_text("#totalOut").strip() == out0, "정산 후 총 지출 불변")
            check(pill_inc(page) == inc0 + 800, "정산 후 이번 달 수입 +800원 (실제 %s, 기대 %s)" % (pill_inc(page), inc0 + 800))
            rec = recent_texts(page)
            check(any("받을 돈 정산" in r and "+6,200원" in r for r in rec), "최근 내역에 받을 돈 정산 +6,200원: %r" % rec[:5])
            check(any("한재호 이자" in r and "+800원" in r for r in rec), "최근 내역에 한재호 이자 +800원")

            # 전체 내역 타임라인에도 빚 등록·정산이 뜨고, 줄을 누르면 변동 내역 상세가 열린다
            page.click('[data-tab="list"]'); page.wait_for_timeout(500)
            lg = norm(page.inner_text("#listGroups"))
            check("받을 돈 정산" in lg and "+6,200원" in lg and "한재호 이자" in lg and "+800원" in lg,
                  "전체 내역 타임라인에 빚 정산·이자 표시")
            check("빚" in norm(page.inner_text("#listSum")), "전체 내역 합계 줄에 빚 건수 표시: %r" % norm(page.inner_text("#listSum")))
            page.click('#listGroups .loan-ev[data-loan-open="%s"]' % L2["id"]); page.wait_for_timeout(500)
            check(visible_sheet(page) == "loan" and len(page.query_selector_all("#loanLogList li")) == 2,
                  "전체 내역 빚 줄 클릭 → 변동 내역 2줄(등록·정산) 상세")
            close_sheets(page)
            page.click('[data-tab="home"]'); page.wait_for_timeout(350)

            # ========== 2) 같은 이름 합산 + 변동 내역 2줄 + 합산 빚 정산 ==========
            balD0 = acct_balances(page)
            set_input(page, "한재호 3000 빌려줌 이자 500")
            check("받을 돈 3,000원 (이자 +500원 · 총 3,500원)" in pv_text(page), "합산 전 첫 빚 미리보기: %r" % pv_text(page))
            before = dump_ls(page)
            page.click("#submitBtn"); page.wait_for_timeout(950)
            L3 = [l for l in loans(page) if ("loan:" + l["id"]) not in before][0]
            acc1 = L3.get("accountId", "")
            check(L3.get("amount") == 3000 and L3.get("interest") == 500 and len(L3.get("logs") or []) == 1,
                  "첫 빚(3000·이자 500) 저장")
            balD1 = acct_balances(page)
            exp = dict(balD0); exp[acc1] = exp.get(acc1, 0) - 3000
            check(balD1 == exp, "첫 빚 자산 -3,000원 정확")

            set_input(page, "한재호 4000 빌려줌")
            check("빌려준 돈 등록" in pv_text(page) and "4,000원" in pv_text(page), "두 번째 빚 미리보기: %r" % pv_text(page))
            keys_before = set(dump_ls(page).keys())
            page.click("#submitBtn"); page.wait_for_timeout(950)
            keys_after = set(dump_ls(page).keys())
            new_loan_keys = [k for k in keys_after if k not in keys_before and k.startswith("loan:")]
            check(not new_loan_keys, "같은 이름 두 번째 빚은 새 카드가 아니라 합산 (새 loan 키 %r)" % new_loan_keys)
            L3m = loan_by_id(page, L3["id"])
            logs3 = L3m.get("logs") or []
            parts3 = L3m.get("parts") or []
            check(L3m.get("amount") == 7000 and L3m.get("interest") == 500,
                  "합산 후 amount 7,000·interest 500 (실제 %r/%r)" % (L3m.get("amount"), L3m.get("interest")))
            check(len(logs3) == 2 and logs3[0].get("amount") == 3000 and logs3[0].get("interest") == 500
                  and logs3[1].get("amount") == 4000 and logs3[1].get("interest") == 0,
                  "합산 logs 2줄: %r" % [(g.get('amount'), g.get('interest')) for g in logs3])
            acc2 = parts3[1].get("accountId") if len(parts3) > 1 else acc1
            check(len(parts3) == 2 and parts3[0].get("amount") == 3000 and parts3[1].get("amount") == 4000,
                  "계좌별 반영분(parts) 분리: %r" % parts3)
            tmsg = toast_text(page)
            check("한재호 받을 돈에 +4,000원 합쳤어요 (총 7,000원)" in tmsg, "합산 토스트: %r" % tmsg)
            balD2 = acct_balances(page)
            exp2 = dict(balD1); exp2[acc2] = exp2.get(acc2, 0) - 4000
            check(balD2 == exp2, "합산 시 새 4,000원만 차감(기존 금액 중복 차감 없음): %r → %r" % (balD1, balD2))

            # 합산 후 빚을 눌러 변동 내역 2줄 확인 (최근 내역 줄 클릭)
            page.click('[data-tab="home"]'); page.wait_for_timeout(350)
            clicked = page.evaluate("""(id) => { const r = document.querySelector('#recentRows .loan-ev[data-loan-open="' + id + '"]');
                if (!r) return false; r.click(); return true; }""", L3["id"])
            if not clicked:
                # 최근 5줄 밖이면 빚 목록에서 연다
                open_edit_for(page, L3["id"])
            page.wait_for_timeout(550)
            check(visible_sheet(page) == "loan", "합산 빚 상세 시트 열림")
            items3 = page.evaluate("""() => [...document.querySelectorAll('#loanLogList li')].map(li => li.innerText.replace(/\\s+/g, ' ').trim())""")
            check(len(items3) == 2, "합산 빚 변동 내역 2줄 (실제 %d: %r)" % (len(items3), items3))
            joined3 = " | ".join(items3)
            check(MD in joined3 and "+3,000원 (이자 +500원)" in joined3 and "+4,000원" in joined3,
                  "변동 내역 내용(날짜·금액·이자): %r" % items3)
            dc = doc_check(page)
            check(dc["docSW"] <= dc["vw"] and dc["sw"] <= dc["cw"] and not dc["bad"], "변동 내역 시트 가로 넘침 없음")
            try:
                page.wait_for_function("() => !document.querySelector('#toast').classList.contains('show')", timeout=6000)
            except Exception:
                pass
            # 변동 내역이 보이게 시트를 아래로 살짝 내려 스크린샷
            page.evaluate("""() => { const s = [...document.querySelectorAll('#overlay .sheet')].find(x => !x.hidden);
                if (s) s.scrollTop = s.scrollHeight; }""")
            page.wait_for_timeout(300)
            page.screenshot(path=SHOT_LOGS)
            close_sheets(page)

            # 합산 빚 정산
            open_settle_for(page, L3["id"])
            check(page.input_value("#settleAmount") == "7,500", "합산 빚 정산 기본값 7,500 (실제 %r)" % page.input_value("#settleAmount"))
            sl = norm(page.inner_text("#settleLeft"))
            check(sl == "원금 7,000원 정산 + 이자 500원은 수입으로 자동 기록돼요", "합산 빚 정산 안내: %r" % sl)
            before = dump_ls(page)
            page.click("#settleSave"); page.wait_for_timeout(950)
            L3s = loan_by_id(page, L3["id"])
            logs3s = L3s.get("logs") or []
            check(L3s.get("settled") is True and len(logs3s) == 3 and logs3s[2].get("type") == "settle"
                  and logs3s[2].get("amount") == 7000 and logs3s[2].get("interest") == 500,
                  "합산 빚 정산 logs: %r" % [(g.get('type'), g.get('amount'), g.get('interest')) for g in logs3s])
            ntx = new_txs(page, before)
            T = ntx[0] if len(ntx) == 1 else {}
            check(len(ntx) == 1 and T.get("name") == "한재호 이자" and T.get("amount") == 500 and T.get("type") == "in",
                  "합산 빚 이자 +500원 수입: %r" % T.get("name"))
            balD3 = acct_balances(page)
            exp3 = dict(balD2)
            exp3[L3s.get("accountId")] = exp3.get(L3s.get("accountId"), 0) + 7000 + 500
            check(balD3 == exp3, "합산 빚 정산 계좌 반영 정확: %r → %r" % (balD2, balD3))
            check(sum(balD3.values()) - sum(balD0.values()) == 500,
                  "2번 합산 빚 정산 순효과 +500원 (실제 %d)" % (sum(balD3.values()) - sum(balD0.values())))

            # ========== 3) 빠른 입력 초과 정산 (이자 없는 빚): '한재호 7000' ==========
            bal_pre3 = acct_balances(page)
            set_input(page, "한재호 6200 빌려줌")
            before = dump_ls(page)
            page.click("#submitBtn"); page.wait_for_timeout(950)
            L4 = [l for l in loans(page) if ("loan:" + l["id"]) not in before][0]
            accB = L4.get("accountId", "")
            check(not L4.get("interest") and L4.get("amount") == 6200 and len(L4.get("logs") or []) == 1,
                  "이자 없는 빚 저장")
            set_input(page, "한재호 7000")
            pv, ln, btn = pv_text(page), line_text(page), page.text_content("#submitBtn").strip()
            check("받을 돈 정산 (+6,200원 + 초과 800원 수입)" in pv, "빠른 입력 초과 미리보기: %r" % pv)
            check("원금 6,200원 정산 + 초과 800원은 수입으로 자동 기록돼요" in ln, "빠른 입력 초과 안내: %r" % ln)
            check(btn == "정산하기", "빠른 입력 초과 버튼 (실제 %r)" % btn)
            before = dump_ls(page)
            page.click("#submitBtn"); page.wait_for_timeout(950)
            L4s = loan_by_id(page, L4["id"])
            check(L4s.get("settled") is True and (L4s.get("history") or [{}])[0].get("amount") == 6200, "빠른 입력 초과 정산 저장")
            check((L4s.get("logs") or [])[-1].get("type") == "settle" and (L4s.get("logs") or [])[-1].get("interest") == 800,
                  "빠른 입력 초과 정산 logs 이자 800")
            ntx = new_txs(page, before)
            T = ntx[0] if len(ntx) == 1 else {}
            check(len(ntx) == 1 and T.get("name") == "한재호 이자" and T.get("amount") == 800 and T.get("type") == "in"
                  and T.get("accountId") == accB, "빠른 입력 초과 → 한재호 이자 +800원: %r" % ntx)
            bal3 = acct_balances(page)
            check(bal3.get(accB) == bal_pre3.get(accB, 0) + 800,
                  "빠른 입력 초과 정산 후 자산 +800원: %d → %d" % (bal_pre3.get(accB, 0), bal3.get(accB, 0)))
            check("초과 800원 수입 기록" in toast_text(page), "빠른 입력 초과 토스트: %r" % toast_text(page))

            # ========== 4) 정산 시트 초과 정산 (이자 없는 빚에 7000 입력) ==========
            bal_pre4 = acct_balances(page)
            set_input(page, "한재호 6200 빌려줌")
            before = dump_ls(page)
            page.click("#submitBtn"); page.wait_for_timeout(950)
            L5 = [l for l in loans(page) if ("loan:" + l["id"]) not in before][0]
            accC = L5.get("accountId", "")
            open_settle_for(page, L5["id"])
            check(page.input_value("#settleAmount") == "6,200", "이자 없는 빚 기본값 6,200 (실제 %r)" % page.input_value("#settleAmount"))
            page.fill("#settleAmount", "7000")
            page.dispatch_event("#settleAmount", "input")
            page.wait_for_timeout(220)
            sl = norm(page.inner_text("#settleLeft"))
            check(sl == "원금 6,200원 정산 + 초과 800원은 수입으로 자동 기록돼요", "정산 시트 초과 안내: %r" % sl)
            check(page.text_content("#settleSave").strip() == "원금 정산 + 초과 수입 기록",
                  "초과 정산 버튼 문구: %r" % page.text_content("#settleSave").strip())
            before = dump_ls(page)
            page.click("#settleSave"); page.wait_for_timeout(950)
            L5s = loan_by_id(page, L5["id"])
            check(L5s.get("settled") is True and (L5s.get("history") or [{}])[0].get("amount") == 6200, "정산 시트 초과 정산 저장")
            ntx = new_txs(page, before)
            T = ntx[0] if len(ntx) == 1 else {}
            check(len(ntx) == 1 and T.get("name") == "한재호 이자" and T.get("amount") == 800 and T.get("type") == "in"
                  and T.get("accountId") == accC, "정산 시트 초과 → 한재호 이자 +800원: %r" % ntx)
            bal4 = acct_balances(page)
            check(bal4.get(accC) == bal_pre4.get(accC, 0) + 800,
                  "정산 시트 초과 후 자산 +800원: %d → %d" % (bal_pre4.get(accC, 0), bal4.get(accC, 0)))

            # ========== 5a) borrow 초과 갚기: '최재성 13000' (기존 12,500원 빚) ==========
            bal_pre5 = acct_balances(page)
            set_input(page, "최재성 13000")
            pv, ln = pv_text(page), line_text(page)
            check("빚 갚기 (-12,500원 + 초과 500원 지출)" in pv, "borrow 초과 미리보기: %r" % pv)
            check("원금 12,500원 정산 + 초과 500원은 지출로 자동 기록돼요" in ln, "borrow 초과 안내: %r" % ln)
            before = dump_ls(page)
            page.click("#submitBtn"); page.wait_for_timeout(950)
            CH = loan_by_id(page, "mxq5905j-ffrtk")
            check(CH.get("settled") is True and (CH.get("history") or [{}])[0].get("amount") == 12500, "최재성 빚 12,500원 정산 완료")
            chlogs = CH.get("logs") or []
            check(len(chlogs) >= 2 and any(g.get("type") == "add" and g.get("amount") == 12500 for g in chlogs)
                  and chlogs[-1].get("type") == "settle" and chlogs[-1].get("amount") == 12500
                  and chlogs[-1].get("interest") == 500, "최재성 logs(기존 1줄 폴백 + 정산): %r" % chlogs)
            ntx = new_txs(page, before)
            T = ntx[0] if len(ntx) == 1 else {}
            check(len(ntx) == 1 and T.get("name") == "최재성 이자" and T.get("amount") == 500
                  and T.get("type") == "out" and T.get("accountId") == CASH, "borrow 초과 → 최재성 이자 -500원 지출: %r" % ntx)
            bal5 = acct_balances(page)
            check(bal5.get(CASH) == bal_pre5.get(CASH, 0) - 13000,
                  "현금 -13,000원 (12,500 정산 + 500 지출): %d → %d" % (bal_pre5.get(CASH, 0), bal5.get(CASH, 0)))

            # ========== 5b) borrow 이자: '주환 10000 빌림 이자 1000' ==========
            bal_pre6 = acct_balances(page)
            set_input(page, "주환 10000 빌림 이자 1000")
            pv, ln, btn = pv_text(page), line_text(page), page.text_content("#submitBtn").strip()
            check("갚을 돈 10,000원 (이자 1,000원 · 총 11,000원)" in pv, "borrow 이자 미리보기: %r" % pv)
            check("이자 1,000원 (총 11,000원)" in ln and "+10,000원" in ln, "borrow 이자 안내 줄: %r" % ln)
            check(btn == "빌린 돈 등록", "borrow 등록 버튼 (실제 %r)" % btn)
            before = dump_ls(page)
            page.click("#submitBtn"); page.wait_for_timeout(950)
            L6 = [l for l in loans(page) if ("loan:" + l["id"]) not in before][0]
            accD = L6.get("accountId", "")
            check(L6.get("dir") == "borrow" and L6.get("amount") == 10000 and L6.get("interest") == 1000
                  and len(L6.get("logs") or []) == 1, "borrow 이자 저장: %r" % {k: L6.get(k) for k in ('dir', 'amount', 'interest')})
            check([k for k in dump_ls(page) if k.startswith("tx:")] == [k for k in before if k.startswith("tx:")],
                  "borrow 이자 등록만으로는 지출 내역이 생기지 않음")
            bal6 = acct_balances(page)
            check(bal6.get(accD) == bal_pre6.get(accD, 0) + 10000,
                  "borrow 등록은 원금 10,000원만 입금: %d → %d" % (bal_pre6.get(accD, 0), bal6.get(accD, 0)))
            page.click('[data-tab="fixed"]'); page.wait_for_timeout(400)
            card6 = norm(page.inner_text("#loanHomeList"))
            amt6 = page.evaluate("""(id) => { const r = document.querySelector('#loanHomeList .loan-row[data-loan-edit="' + id + '"] .loan-amt');
                return r ? r.innerText.trim() : ''; }""", L6["id"])
            check("원금 10,000원 · 이자 1,000원" in card6 and "(총" not in card6, "borrow 카드 이자 표시: %r" % card6)
            check(amt6 == "11,000원", "borrow 카드 오른쪽 금액 = 이자 포함 총액 11,000원 (실제 %r)" % amt6)
            check(page.inner_text("#loanHomeBorrow").strip() == "11,000원",
                  "갚을 돈 합계도 이자 포함 11,000원 (실제 %r)" % page.inner_text("#loanHomeBorrow").strip())
            open_settle_for(page, L6["id"])
            check(page.input_value("#settleAmount") == "11,000", "borrow 정산 기본값 11,000 (실제 %r)" % page.input_value("#settleAmount"))
            sl = norm(page.inner_text("#settleLeft"))
            check(sl == "원금 10,000원 정산 + 이자 1,000원은 지출로 자동 기록돼요", "borrow 정산 안내: %r" % sl)
            before = dump_ls(page)
            page.click("#settleSave"); page.wait_for_timeout(950)
            L6s = loan_by_id(page, L6["id"])
            check(L6s.get("settled") is True and (L6s.get("history") or [{}])[0].get("amount") == 10000, "borrow 이자 정산 저장")
            ntx = new_txs(page, before)
            T = ntx[0] if len(ntx) == 1 else {}
            check(len(ntx) == 1 and T.get("name") == "주환 이자" and T.get("amount") == 1000
                  and T.get("type") == "out" and T.get("cat") == "etc" and T.get("accountId") == accD,
                  "borrow 이자 → 주환 이자 -1,000원 지출: %r" % ntx)
            bal7 = acct_balances(page)
            check(bal7.get(accD) == bal_pre6.get(accD, 0) - 1000,
                  "borrow 이자 정산 후 자산 -1,000원: %d → %d" % (bal_pre6.get(accD, 0), bal7.get(accD, 0)))
            tmsg = toast_text(page)
            check("이자 1,000원 지출 기록" in tmsg and "-11,000원" in tmsg, "borrow 이자 토스트: %r" % tmsg)

            # ========== 6) 빚 시트: 이자 입력칸·시트 합산·수정·logs ==========
            page.click('[data-tab="fixed"]'); page.wait_for_timeout(400)
            page.click("#loanHomeAdd"); page.wait_for_timeout(500)
            check(visible_sheet(page) == "loan", "빚 추가 시트 열림")
            has_int = page.evaluate("""() => { const el = document.querySelector('#loanInterest');
                return !!el && el.offsetParent !== null; }""")
            check(has_int, "빚 시트에 이자 (선택) 입력칸 표시")
            dc = doc_check(page)
            check(dc["docSW"] <= dc["vw"] and dc["bodySW"] <= dc["vw"] and dc["sw"] <= dc["cw"] and not dc["bad"],
                  "빚 시트 가로 넘침 없음: %r" % dc)
            page.fill("#loanName", "민수")
            page.fill("#loanAmount", "20000")
            page.fill("#loanInterest", "2000")
            page.dispatch_event("#loanInterest", "input")
            page.wait_for_timeout(120)
            check(page.input_value("#loanInterest") == "2,000", "이자 입력 콤마 포맷: %r" % page.input_value("#loanInterest"))
            before = dump_ls(page)
            page.click("#loanSave"); page.wait_for_timeout(800)
            L8 = [l for l in loans(page) if ("loan:" + l["id"]) not in before][0]
            check(L8.get("name") == "민수" and L8.get("amount") == 20000 and L8.get("interest") == 2000
                  and len(L8.get("logs") or []) == 1, "시트에서 민수·이자 2,000원 저장")
            # 같은 이름 시트로 한 번 더 추가 → 합산
            page.click('[data-tab="fixed"]'); page.wait_for_timeout(350)
            page.click("#loanHomeAdd"); page.wait_for_timeout(450)
            keys_before = set(dump_ls(page).keys())
            page.fill("#loanName", "민수")
            page.fill("#loanAmount", "5000")
            page.click("#loanSave"); page.wait_for_timeout(800)
            keys_after = set(dump_ls(page).keys())
            check(not [k for k in keys_after if k not in keys_before and k.startswith("loan:")], "시트에서도 같은 이름은 합산")
            L8m = loan_by_id(page, L8["id"])
            check(L8m.get("amount") == 25000 and L8m.get("interest") == 2000 and len(L8m.get("logs") or []) == 2,
                  "시트 합산 후 25,000원·이자 2,000원·logs 2줄")
            check("민수 받을 돈에 +5,000원 합쳤어요 (총 25,000원)" in toast_text(page), "시트 합산 토스트: %r" % toast_text(page))
            # 수정 창: 이자 고치기 + 변동 내역 표시
            open_edit_for(page, L8["id"])
            check(page.input_value("#loanInterest") == "2,000", "수정 창 이자 기존값: %r" % page.input_value("#loanInterest"))
            li8 = norm(page.inner_text("#loanLogList"))
            check("+20,000원 (이자 +2,000원)" in li8 and "+5,000원" in li8, "시트 빚 변동 내역: %r" % li8)
            page.fill("#loanInterest", "3000")
            page.dispatch_event("#loanInterest", "input")
            page.click("#loanSave"); page.wait_for_timeout(800)
            L8e = loan_by_id(page, L8["id"])
            check(L8e.get("interest") == 3000 and L8e.get("amount") == 25000 and len(L8e.get("logs") or []) == 3
                  and (L8e.get("logs") or [])[-1].get("type") == "edit",
                  "수정 창에서 이자 3,000원으로 저장 + 수정 로그")
            # 이자 비우고 저장 → interest 제거
            open_edit_for(page, L8["id"])
            page.fill("#loanInterest", "")
            page.dispatch_event("#loanInterest", "input")
            page.click("#loanSave"); page.wait_for_timeout(800)
            L8c = loan_by_id(page, L8["id"])
            check(not L8c.get("interest") and len(L8c.get("logs") or []) == 4, "이자 비우면 interest 제거 + 수정 로그")
            close_sheets(page)

            # ========== 7) 회귀: 빚 없는 입력은 일반 기록 그대로 ==========
            page.click('[data-tab="home"]'); page.wait_for_timeout(350)
            set_input(page, "한재호 7000")
            is_loan_chip = page.evaluate("() => !!document.querySelector('#preview .pv-chip.loan')")
            lh_hidden = page.evaluate("() => document.querySelector('#loanLine').hidden")
            pv = pv_text(page)
            check((not is_loan_chip) and lh_hidden and "한재호" in pv and "7,000원" in pv,
                  "빚 없는 '한재호 7000'은 일반 기록: %r" % pv)
            set_input(page, "이자 800")
            is_loan_chip = page.evaluate("() => !!document.querySelector('#preview .pv-chip.loan')")
            pv = pv_text(page)
            check((not is_loan_chip) and "수입" in pv and "+800원" in pv, "빚 키워드 없는 '이자 800'은 일반 수입: %r" % pv)
            set_input(page, "치킨 2만")
            pv = pv_text(page)
            check("치킨" in pv and "-20,000원" in pv, "일반 기록 '치킨 2만': %r" % pv)
            set_input(page, "한재호 빌려줌 이자 800")
            pv = pv_text(page)
            check("이자 +" not in pv, "금액 하나뿐인 '이자 800'은 이자로 떼지 않음: %r" % pv)
            page.fill("#entryInput", ""); page.dispatch_event("#entryInput", "input"); page.wait_for_timeout(200)

            # ========== 8) 기존 37키 보존 + 에러 ==========
            final = dump_ls(page)
            missing = [k for k in orig if k not in final]
            check(not missing, "기존 37키 모두 존재 (누락 %r)" % missing)
            allowed_changed = {FI, CHOI}
            changed = [k for k in orig if k in final and final[k] != orig[k] and k not in allowed_changed]
            check(not changed, "의도한 정산 2건 말고 기존 값 변경 없음 (변경 %r)" % changed)
            check(final.get(FI) == fixture_snap.get(FI), "픽스처 빚 값 유지")
            try:
                ch0 = json.loads(orig[CHOI]); ch1 = json.loads(final[CHOI])
                same_fields = all(ch0.get(f) == ch1.get(f) for f in ("name", "dir", "amount", "date", "accountId", "created"))
            except Exception:
                same_fields = False
            check(same_fields and ch1.get("settled") is True, "최재성 빚은 정산 상태만 변경(내용 보존)")
            check(len(final) == 37 + 12, "최종 저장 키 %d (기존 37 + 새 빚 6 + 새 내역 6)" % len(final))

            # ========== 9) 기존 중복 미정산 빚(같은 이름) 안전 합산 + 자산 불변 ==========
            balF0 = acct_balances(page)
            page.evaluate("""([accA, cash]) => {
                localStorage.setItem('loan:qa-dup1', JSON.stringify({id:'qa-dup1', dir:'lend', name:'테스트',
                    amount:5000, date:'2026-12-10', accountId:accA, settled:false, created:100}));
                localStorage.setItem('loan:qa-dup2', JSON.stringify({id:'qa-dup2', dir:'lend', name:' 테스트 ',
                    amount:3000, date:'2026-12-11', accountId:cash, settled:false, created:200}));
            }""", [accA, CASH])
            exp_dup = dict(balF0); exp_dup[accA] = exp_dup.get(accA, 0) - 5000; exp_dup[CASH] = exp_dup.get(CASH, 0) - 3000
            page.reload(wait_until="load")
            page.wait_for_timeout(900)
            dups = [l for l in loans(page) if l.get("name", "").strip() == "테스트"]
            check(len(dups) == 1, "같은 이름 미정산 빚 2건이 1건으로 합쳐짐 (실제 %d)" % len(dups))
            D = dups[0] if dups else {}
            dp = D.get("parts") or []
            check(D.get("amount") == 8000 and len(dp) == 2
                  and sum(p.get("amount", 0) for p in dp) == 8000
                  and {p.get("accountId") for p in dp} == {accA, CASH},
                  "기존 중복 합산(8,000원, 계좌 반영분 보존): %r" % dp)
            check(len(D.get("logs") or []) == 2, "기존 중복 합산 logs 2줄(등록 폴백): %r" % D.get("logs"))
            balF1 = acct_balances(page)
            check(balF1 == exp_dup, "기존 중복 합산 후 자산 잔액 변동 없음(임의 변경 없음): %r vs %r" % (balF1, exp_dup))
            # 합쳐진 기존 빚 정산도 한 번에
            open_settle_for(page, D.get("id", ""))
            check(page.input_value("#settleAmount") == "8,000", "합쳐진 기존 빚 정산 기본값 8,000 (실제 %r)" % page.input_value("#settleAmount"))
            before = dump_ls(page)
            page.click("#settleSave"); page.wait_for_timeout(950)
            Ds = loan_by_id(page, D.get("id"))
            check(Ds.get("settled") is True and (Ds.get("history") or [{}])[0].get("amount") == 8000, "합쳐진 기존 빚 정산 완료")
            balF2 = acct_balances(page)
            exp_f2 = dict(balF1); exp_f2[Ds.get("accountId")] = exp_f2.get(Ds.get("accountId"), 0) + 8000
            check(balF2 == exp_f2, "합쳐진 빚 정산 계좌 반영 정확")

            b.close()
    finally:
        srv.terminate()

    if errs:
        bad.append("FAIL console/page errors: %r" % errs)
    if supabase:
        bad.append("FAIL supabase requests: %r" % supabase)
    for n in notes:
        if n.startswith("INFO"):
            print(n)
    print("VERDICT:", "OK" if not bad else "FAIL", "| checks:", len(notes), "| shots:", SHOT, SHOT_LOGS)
    for l in bad:
        print(" ", l)
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main())
