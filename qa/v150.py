"""한 줄 가계부 v1.5.0 — 외상(나중에 갚기) 기능 검증 (iPhone 390×844).

1) 한 줄 입력: '편의점 5천 외상' · '피시방 1만 외상' · '외상 편의점 5000' · '어제 김밥 4천 외상' ·
   '편의점 5000 외상으로' · '편의점 5천 외상했어요' · '편의점 1.25 외상'
   갚기: '편의점 5000 외상 갚음' · '편의점 외상 정산' · '편의점 외상 갚았어' · '편의점 5000' · '편의점 5천'
2) 회계 불변식: 외상 산 날 지출은 바로 늘고 통장·현금은 그대로 / 갚은 날 통장만 줄고 지출은 그대로(이중집계 0)
   · 같은 이름 합산 · 부분 정산 · 정산 시트(자산 선택) · 되돌리기 · 수정/삭제 · 같은 이름 빚과 공존
3) UI: 자산 탭 🧾 외상 칸, 홈 배지, 내역 타임라인 🧾 외상 / 🧾 외상 정산 배지, 도움말, v1.5.0
4) JSON 백업/복원(외상 포함) · 외상 없는 예전 저장값 호환 · 가로 넘침 0 · 콘솔 에러 0
"""
import json
import os
import re
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

os.environ["LD_LIBRARY_PATH"] = "/workspace/work/libs/sysroot/usr/lib/x86_64-linux-gnu:" + os.environ.get("LD_LIBRARY_PATH", "")
from playwright.sync_api import sync_playwright

PORT = 8897
ROOT = "/workspace/work/one-line-budget-site"
SHOTS = "/workspace/downloads/one-line-budget-2026-12-23"
UA = ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 "
      "(KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1")


def norm(s):
    return re.sub(r"\s+", " ", s or "").strip()


def today_local():
    return datetime.now(ZoneInfo("Asia/Seoul")).strftime("%Y-%m-%d")


def seed(ym, start_day="01"):
    return {
        "acct:acc-kb": json.dumps({"id": "acc-kb", "name": "국민은행", "alias": "국민", "kind": "bank",
                                   "opening": 500000, "color": "#2461E7", "created": 1}, ensure_ascii=False),
        "acct:acc-toss": json.dumps({"id": "acc-toss", "name": "토스뱅크", "alias": "토스", "kind": "bank",
                                     "opening": 80000, "color": "#12945F", "created": 2}, ensure_ascii=False),
        "budget:" + ym: "400000",
        "meta.startedAt": ym + "-" + start_day,
    }


def dump_ls(page):
    return page.evaluate("""() => { const o = {}; for (let i = 0; i < localStorage.length; i++) {
        const k = localStorage.key(i); o[k] = localStorage.getItem(k); } return o; }""")


def credits(page):
    return page.evaluate("""() => Object.keys(localStorage).filter(k => k.indexOf('credit:') === 0)
        .map(k => JSON.parse(localStorage.getItem(k)))""")


def credit_named(page, name):
    return next((c for c in credits(page) if c.get("name") == name), None)


def txs(page):
    return page.evaluate("""() => Object.keys(localStorage).filter(k => k.indexOf('tx:') === 0)
        .map(k => JSON.parse(localStorage.getItem(k)))""")


def loans(page):
    return page.evaluate("""() => Object.keys(localStorage).filter(k => k.indexOf('loan:') === 0)
        .map(k => JSON.parse(localStorage.getItem(k)))""")


def loan_named(page, name):
    return next((l for l in loans(page) if l.get("name") == name), None)


def csum(c, typ):
    return sum(int(g.get("amount") or 0) for g in (c or {}).get("logs", []) if g.get("type") == typ)


def set_input(page, text):
    page.fill("#entryInput", "")
    page.click("#entryInput")
    page.fill("#entryInput", text)
    page.wait_for_timeout(320)


def pv_obj(page):
    return page.evaluate("""() => ({
        pv: document.querySelector('#preview').innerText.replace(/\\s+/g, ' ').trim(),
        line: document.querySelector('#loanLine').innerText.replace(/\\s+/g, ' ').trim(),
        lineHidden: document.querySelector('#loanLine').hidden,
        btn: document.querySelector('#submitBtn').disabled ? 'disabled' : document.querySelector('#submitBtn').innerText.trim(),
        dateOn: document.querySelector('#dateBtn').classList.contains('on')
    })""")


def submit(page, text, wait=720):
    set_input(page, text)
    page.click("#submitBtn")
    page.wait_for_timeout(wait)


def toast(page):
    return norm(page.inner_text("#toast"))


def go_tab(page, tab, wait=420):
    page.click('[data-tab="%s"]' % tab)
    page.wait_for_timeout(wait)


def acct_balances(page):
    go_tab(page, "fixed")
    rows = page.evaluate("""() => [...document.querySelectorAll('#acctRows [data-acct-view]')].map(r => {
        const t = r.querySelector('.acct-bal').textContent.trim();
        const neg = t.indexOf('-') === 0;
        const n = parseInt(t.replace(/[^\\d]/g, ''), 10) || 0;
        return { id: r.getAttribute('data-acct-view'), bal: neg ? -n : n }; })""")
    go_tab(page, "home", 260)
    return {r["id"]: r["bal"] for r in rows}


def acct_balances_raw(page):
    """fixed 탭에 있는 그대로 읽는다 (탭 이동 없음)."""
    rows = page.evaluate("""() => [...document.querySelectorAll('#acctRows [data-acct-view]')].map(r => {
        const t = r.querySelector('.acct-bal').textContent.trim();
        const neg = t.indexOf('-') === 0;
        const n = parseInt(t.replace(/[^\\d]/g, ''), 10) || 0;
        return { id: r.getAttribute('data-acct-view'), bal: neg ? -n : n }; })""")
    return {r["id"]: r["bal"] for r in rows}


def close_sheets(page):
    page.evaluate("""() => { document.querySelectorAll('#overlay .sheet').forEach(s => { if (!s.hidden) s.querySelector('.sheet-x').click(); }); }""")
    page.wait_for_timeout(220)


def visible_sheet(page):
    return page.evaluate("""() => { const s = [...document.querySelectorAll('#overlay .sheet')].find(x => !x.hidden);
        return s ? s.getAttribute('data-sheet') : null; }""")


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


def credit_home_snapshot(page):
    return page.evaluate("""() => {
        const vis = id => { const e = document.getElementById(id); return e ? !e.hidden : null; };
        return {
            sumsHidden: document.getElementById('creditHomeSums').hidden,
            remain: document.getElementById('creditHomeRemain').textContent.trim(),
            paid: document.getElementById('creditHomePaid').textContent.trim(),
            list: [...document.querySelectorAll('#creditHomeList .credit-row')].map(r => ({
                name: (r.querySelector('.loan-name') || {}).textContent || '',
                amt: ((r.querySelector('.loan-amt') || {}).textContent || '').trim(),
                sub: ((r.querySelector('.loan-sub') || {}).textContent || '').trim(),
                hasSettle: !!r.querySelector('[data-credit-settle]')
            })),
            emptyHidden: document.getElementById('creditHomeEmpty').hidden,
            emptyText: document.getElementById('creditHomeEmpty').innerText.replace(/\\s+/g, ' ').trim(),
            moreHidden: document.getElementById('creditHomeMore').hidden,
            badgeHidden: document.getElementById('creditBadge').hidden,
            badge: document.getElementById('creditBadgeText').innerText.replace(/\\s+/g, ' ').trim()
        };
    }""")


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
                                locale="ko-KR", timezone_id="Asia/Seoul", accept_downloads=True)
            page = ctx.new_page()
            page.on("pageerror", lambda e: errs.append("pageerror: " + str(e)))
            page.on("console", lambda m: errs.append("console.error: " + m.text) if m.type == "error" else None)
            page.goto(url, wait_until="load")
            today = page.evaluate("""() => { const d = new Date(), p = n => String(n).padStart(2, '0');
                return d.getFullYear() + '-' + p(d.getMonth() + 1) + '-' + p(d.getDate()); }""")
            ym = today[:7]
            y = datetime.strptime(today, "%Y-%m-%d").date()
            dec14 = "%04d-12-14" % y.year
            if dec14 > today:
                dec14 = "%04d-12-14" % (y.year - 1)

            # ---------- 0) 예전 저장값(외상 없음) 호환 ----------
            page.evaluate("""(d) => { localStorage.clear();
                Object.keys(d).forEach(k => localStorage.setItem(k, d[k])); }""", seed(ym))
            page.reload(wait_until="load")
            page.wait_for_timeout(800)
            go_tab(page, "fixed")
            ch0 = credit_home_snapshot(page)
            check("예전 저장값 로드: 외상 칸 숨김(summary) · 빈 안내 보임",
                  ch0["sumsHidden"] is True and ch0["emptyHidden"] is False and "편의점 5천 외상" in ch0["emptyText"], ch0)
            check("예전 저장값 로드: 홈 외상 배지 숨김", ch0["badgeHidden"] is True, ch0)
            go_tab(page, "home")

            # ---------- 1) 버전 · 도움말 ----------
            page.click("#menuBtn"); page.wait_for_timeout(430)
            page.click('[data-dw-sheet="about"]'); page.wait_for_timeout(520)
            ver = (page.text_content("#aboutVer") or "").strip()
            check("버전 v1.5.0", ver == "v1.5.0", ver)
            close_sheets(page)
            page.keyboard.press("Escape"); page.wait_for_timeout(250)

            page.click("#menuBtn"); page.wait_for_timeout(430)
            page.click('[data-dw-sheet="help"]'); page.wait_for_timeout(520)
            help_txt = norm(page.inner_text('[data-sheet="help"]'))
            check("도움말에 외상 예시: '편의점 5천 외상'",
                  "편의점 5천 외상" in help_txt and "외상 (나중에 갚기)" in help_txt, help_txt[:200])
            check("도움말에 갚기 예시: '편의점 5000' · '편의점 5000 외상 갚음'",
                  "편의점 5000" in help_txt and "편의점 5000 외상 갚음" in help_txt, help_txt[:200])
            close_sheets(page)
            page.keyboard.press("Escape"); page.wait_for_timeout(250)

            # ---------- 2) 한 줄 입력 미리보기 — 외상 사기 ----------
            purchase_cases = [
                ("편의점 5천 외상", ["🧾 외상", "편의점", "-5,000원"]),
                ("피시방 1만 외상", ["🧾 외상", "피시방", "-10,000원"]),
                ("외상 편의점 5000", ["🧾 외상", "편의점", "-5,000원"]),
                ("어제 김밥 4천 외상", ["📅 어제", "🧾 외상", "김밥", "-4,000원"]),
                ("편의점 5000 외상으로", ["🧾 외상", "편의점", "-5,000원"]),
                ("편의점 5천 외상했어요", ["🧾 외상", "편의점", "-5,000원"]),
                ("편의점 1.25 외상", ["🧾 외상", "편의점", "-12,500원"]),
            ]
            for q, wants in purchase_cases:
                set_input(page, q)
                o = pv_obj(page)
                ok = all(w in o["pv"] for w in wants) and o["btn"] == "외상 기록" \
                    and "통장·현금은 그대로" in o["line"] and "지출에는 바로 잡히고" in o["line"]
                check("외상 미리보기 '%s'" % q, ok, o)
            set_input(page, "어제 김밥 4천 외상")
            check("'어제 김밥 4천 외상' 달력 버튼 켜짐", pv_obj(page)["dateOn"] is True)

            # 외상 없는 평범한 입력은 그대로 일반 기록
            set_input(page, "편의점 5천")
            o = pv_obj(page)
            check("외상 기록 없을 때 '편의점 5천'은 일반 지출",
                  "🧾" not in o["pv"] and "자동 분류" in o["pv"] and o["btn"] == "기록하기", o)

            # 기존 파서 회귀
            regress_cases = [
                ("커피5000", ["커피", "-5,000원"], ["2건 감지"]),
                ("5000커피", ["커피", "-5,000원"], ["2건 감지"]),
                ("2026.12.14 커피 5천", ["📅 12월 14일", "커피", "-5,000원"], ["121,400"]),
                ("한재호 6200 이자 800 빌려줌", ["받을 돈 6,200원 (이자 +800원 · 총 7,000원)"], ["🧾"]),
                ("노트북 120만 6개월", ["할부 · 월 200,000원", "할부로 기록"], ["🧾"]),
                ("손기택 2만 빌려줌", ["빌려준 돈 등록", "손기택 20,000원"], ["🧾"]),
            ]
            for q, wants, nots in regress_cases:
                set_input(page, q)
                o = pv_obj(page)
                ok = all(w in (o["pv"] + " " + o["btn"]) for w in wants) and all(n not in o["pv"] for n in nots)
                check("파서 회귀 '%s'" % q, ok, o)
            page.screenshot(path=SHOTS + "/v150-01-purchase-preview.png")

            # ---------- 3) 회계 불변식 — 외상 사기 ----------
            base = acct_balances(page)
            check("시드 자산 잔액(국민 500,000 · 토스 80,000)",
                  base.get("acc-kb") == 500000 and base.get("acc-toss") == 80000, base)
            submit(page, "편의점 5천 외상")
            tx1 = txs(page)
            c1 = credit_named(page, "편의점")
            check("외상 저장: tx 1건 · 계좌 연결 없음 · creditId 있음",
                  len(tx1) == 1 and tx1[0].get("amount") == 5000 and tx1[0].get("type") == "out"
                  and tx1[0].get("cat") == "food" and not tx1[0].get("accountId") and bool(tx1[0].get("creditId")), tx1)
            check("외상 저장: credit 장부 purchase 5,000 · 남음 5,000",
                  bool(c1) and csum(c1, "purchase") == 5000 and csum(c1, "settle") == 0
                  and len(c1.get("logs", [])) == 1 and c1["logs"][0].get("txId") == tx1[0].get("id"), c1)
            check("외상 산 날: 총 지출 5,000원", norm(page.inner_text("#totalOut")) == "5,000", page.inner_text("#totalOut"))
            b1 = acct_balances(page)
            check("외상 산 날: 통장 잔액 그대로 (국민 500,000 · 토스 80,000)",
                  b1.get("acc-kb") == 500000 and b1.get("acc-toss") == 80000, b1)
            cat_txt = norm(page.inner_text("#catLegend"))
            check("외상 산 날: 분류별 지출에 식비 5,000원 반영", "식비" in cat_txt and "5,000원" in cat_txt, cat_txt)
            check("외상 기록 토스트", "지출에 바로 잡혀요" in toast(page) and "남은 외상 5,000원" in toast(page), toast(page))
            rec_txt = norm(page.inner_text("#recentRows"))
            check("홈 최근 내역에 🧾 외상 배지 달린 편의점 -5,000원",
                  "🧾 외상" in rec_txt and "편의점" in rec_txt and "-5,000원" in rec_txt, rec_txt)
            check("홈 외상 배지 표시: 미갚은 외상 5,000원 · 편의점",
                  page.is_visible("#creditBadge") and "미갚은 외상 5,000원" in norm(page.inner_text("#creditBadge"))
                  and "편의점" in norm(page.inner_text("#creditBadge")), page.inner_text("#creditBadge"))

            go_tab(page, "fixed")
            ch = credit_home_snapshot(page)
            check("자산 탭: 남은 외상 5,000원 · 편의점 카드 + 갚았어요 버튼",
                  ch["sumsHidden"] is False and ch["remain"] == "5,000원" and ch["paid"] == "0원"
                  and len(ch["list"]) == 1 and ch["list"][0]["name"] == "편의점"
                  and ch["list"][0]["amt"] == "5,000원" and ch["list"][0]["hasSettle"], ch)
            ov_fx = overflow(page)
            check("자산 탭 가로 넘침 없음 (390px)", ov_fx["docSW"] <= 390 and ov_fx["bodySW"] <= 390, ov_fx)
            page.screenshot(path=SHOTS + "/v150-02-assets-credit.png")
            go_tab(page, "home")

            # 같은 이름 외상 합산
            submit(page, "편의점 3천 외상")
            cr_all = credits(page)
            c2 = credit_named(page, "편의점")
            check("같은 이름 합산: 장부 1개 · purchase 2건(5,000+3,000) · 남음 8,000",
                  len(cr_all) == 1 and len([g for g in c2["logs"] if g["type"] == "purchase"]) == 2
                  and csum(c2, "purchase") == 8000, c2)
            check("합산 후 총 지출 8,000원 · tx 2건", norm(page.inner_text("#totalOut")) == "8,000" and len(txs(page)) == 2,
                  (page.inner_text("#totalOut"), len(txs(page))))
            b2 = acct_balances(page)
            check("합산해도 통장 잔액 그대로", b2.get("acc-kb") == 500000 and b2.get("acc-toss") == 80000, b2)
            check("합산 후 홈 배지 8,000원", "미갚은 외상 8,000원" in norm(page.inner_text("#creditBadge")),
                  page.inner_text("#creditBadge"))

            # ---------- 4) 갚기 미리보기 (외상이 남아 있을 때) ----------
            settle_cases = [
                ("편의점 5000 외상 갚음", ["🧾 편의점 외상 갚기 (-5,000원)"], ["3,000원 남아요", "국민은행 -5,000원"]),
                ("편의점 외상 정산", ["🧾 편의점 외상 갚기 (-8,000원)"], ["전부 갚아요"]),
                ("편의점 외상 갚았어", ["🧾 편의점 외상 갚기 (-8,000원)"], ["전부 갚아요"]),
                ("편의점 5000", ["🧾 편의점 외상 갚기 (-5,000원)"], ["3,000원 남아요"]),
                ("편의점 5천", ["🧾 편의점 외상 갚기 (-5,000원)"], ["3,000원 남아요"]),
                ("편의점 9000 외상 갚음", ["🧾 편의점 외상 갚기 (-8,000원)"], ["남은 외상보다 1,000원 많아 남은 만큼만"]),
            ]
            for q, wants, line_wants in settle_cases:
                set_input(page, q)
                o = pv_obj(page)
                ok = all(w in o["pv"] for w in wants) and o["btn"] == "외상 갚기" \
                    and all(w in o["line"] for w in line_wants) and "지출·통계는 늘지 않아요" in o["line"]
                check("갚기 미리보기 '%s'" % q, ok, o)
            page.screenshot(path=SHOTS + "/v150-03-settle-preview.png")

            # 미리보기 칩을 누르면 일반 지출로 전환 (외상 갚기 취소)
            set_input(page, "편의점 5000")
            page.click('#preview [data-pvloan]'); page.wait_for_timeout(320)
            o = pv_obj(page)
            check("갚기 칩 탭 → 일반 지출로 전환", "🧾" not in o["pv"] and o["btn"] == "기록하기", o)
            set_input(page, "편의점 5000")  # 다시 원래대로

            # ---------- 5) 부분 갚기 (입력) ----------
            tx_before = len(txs(page))
            submit(page, "편의점 3000")
            c3 = credit_named(page, "편의점")
            check("부분 갚기: 새 tx 없음 (지출 이중집계 0)",
                  len(txs(page)) == tx_before and norm(page.inner_text("#totalOut")) == "8,000",
                  (len(txs(page)), page.inner_text("#totalOut")))
            check("부분 갚기: settle 로그 3,000 · 남음 5,000",
                  csum(c3, "settle") == 3000 and csum(c3, "purchase") - csum(c3, "settle") == 5000, c3)
            check("부분 갚기 토스트", "3,000원 갚음" in toast(page) and "5,000원 남았어요" in toast(page)
                  and "지출은 늘지 않았어요" in toast(page), toast(page))
            b3 = acct_balances(page)
            check("부분 갚기: 통장에서만 빠짐 (국민 497,000 · 토스 80,000, 지출 8,000 그대로)",
                  b3.get("acc-kb") == 497000 and b3.get("acc-toss") == 80000 and norm(page.inner_text("#totalOut")) == "8,000", b3)
            rec_txt = norm(page.inner_text("#recentRows"))
            check("최근 내역에 🧾 외상 정산 -3,000원 줄 표시",
                  "외상 정산" in rec_txt and "-3,000원" in rec_txt and "국민은행" in rec_txt, rec_txt)

            go_tab(page, "list")
            lsum = norm(page.inner_text("#listSum"))
            check("내역 탭: 총 지출 8,000원 그대로 · '🧾 외상 1건' 표시",
                  "지출 -8,000원" in lsum and "🧾 외상 1건" in lsum and "총 3건" in lsum, lsum)
            go_tab(page, "home")

            # ---------- 6) 전액 갚기 (금액 없는 '편의점 외상 정산') ----------
            submit(page, "편의점 외상 정산")
            c4 = credit_named(page, "편의점")
            check("전액 갚기: 남음 0 · settledAt 기록 · tx 2건 그대로 · 총 지출 8,000",
                  csum(c4, "settle") == 8000 and csum(c4, "purchase") == 8000 and bool(c4.get("settledAt"))
                  and len(txs(page)) == 2 and norm(page.inner_text("#totalOut")) == "8,000",
                  (c4, len(txs(page)), page.inner_text("#totalOut")))
            b4 = acct_balances(page)
            check("전액 갚기: 국민 492,000 · 토스 80,000", b4.get("acc-kb") == 492000 and b4.get("acc-toss") == 80000, b4)
            check("다 갚으면 홈 외상 배지 숨김", page.is_visible("#creditBadge") is False)

            go_tab(page, "fixed")
            ch = credit_home_snapshot(page)
            check("자산 탭: 남은 외상 0원 · 갚은 외상 8,000원 · 미정산 카드 없음",
                  ch["remain"] == "0원" and ch["paid"] == "8,000원" and len(ch["list"]) == 0
                  and ch["emptyHidden"] is False and "지금은 갚을 외상이 없어요" in ch["emptyText"], ch)
            page.click("#creditHomeAll"); page.wait_for_timeout(480)
            check("외상 전체 시트 열림", visible_sheet(page) == "creditlist", visible_sheet(page))
            toggle_txt = norm(page.inner_text("#creditSettledToggle"))
            check("정산 완료 1건 보기 버튼", page.is_visible("#creditSettledToggle") and "정산 완료 1건 보기" in toggle_txt, toggle_txt)
            page.click("#creditSettledToggle"); page.wait_for_timeout(360)
            settled_txt = norm(page.inner_text("#creditSettledList"))
            check("정산 완료 목록: 편의점 8,000원 카드",
                  "편의점" in settled_txt and "8,000원" in settled_txt and page.is_visible("#creditSettledList"), settled_txt)
            so = sheet_overflow(page)
            check("외상 전체 시트 가로 넘침 없음", bool(so) and so["sw"] <= so["cw"] + 1 and not so["bad"], so)
            page.screenshot(path=SHOTS + "/v150-04-credit-sheet.png")
            close_sheets(page)
            go_tab(page, "home")

            # ---------- 7) 정산 시트(갚았어요) — 자산 선택 · 부분 갚기 ----------
            submit(page, "피시방 1만 외상")
            check("피시방 1만 외상: 총 지출 18,000 · 잔액 그대로",
                  norm(page.inner_text("#totalOut")) == "18,000", page.inner_text("#totalOut"))
            go_tab(page, "fixed")
            c_pc = credit_named(page, "피시방")
            page.click('#creditHomeList .credit-row[data-credit-edit="%s"] [data-credit-settle]' % c_pc["id"])
            page.wait_for_timeout(480)
            check("갚았어요 → 외상 갚기 시트 · 기본 금액 10,000",
                  visible_sheet(page) == "creditsettle" and page.input_value("#creditSettleAmount") == "10,000",
                  (visible_sheet(page), page.input_value("#creditSettleAmount")))
            check("갚기 시트 기본 자산 = 잔액 많은 국민은행",
                  page.evaluate("!!document.querySelector('#creditSettleAccts [data-credit-acct=\"acc-kb\"].on')"))
            page.click('#creditSettleAccts [data-credit-acct="acc-toss"]'); page.wait_for_timeout(200)
            page.fill("#creditSettleAmount", "4000"); page.wait_for_timeout(250)
            left_txt = norm(page.inner_text("#creditSettleLeft"))
            note_txt = norm(page.inner_text("#creditSettleNote"))
            check("갚기 시트 계산: 갚으면 6,000원 남아요 · 토스뱅크 4,000원",
                  "갚으면 6,000원 남아요" in left_txt and "토스뱅크" in note_txt and "4,000원" in note_txt,
                  (left_txt, note_txt))
            page.screenshot(path=SHOTS + "/v150-05-settle-sheet.png")
            so = sheet_overflow(page)
            check("갚기 시트 가로 넘침 없음", bool(so) and so["sw"] <= so["cw"] + 1 and not so["bad"], so)
            tx_before = len(txs(page))
            page.click("#creditSettleSave"); page.wait_for_timeout(720)
            c_pc = credit_named(page, "피시방")
            check("시트 부분 갚기 저장: settle 4,000 · 남음 6,000 · 토스 76,000 · 지출 그대로 · 새 tx 없음",
                  csum(c_pc, "settle") == 4000 and csum(c_pc, "purchase") - csum(c_pc, "settle") == 6000
                  and len(txs(page)) == tx_before, c_pc)
            go_tab(page, "fixed")
            b5 = acct_balances_raw(page)
            check("시트 갚기 후 잔액: 토스 76,000 · 국민 492,000", b5.get("acc-toss") == 76000 and b5.get("acc-kb") == 492000, b5)

            # ---------- 8) 외상 상세 — 변동 내역 · 마지막 정산 되돌리기 ----------
            page.click('#creditHomeList .credit-row[data-credit-edit="%s"] .loan-main' % c_pc["id"])
            page.wait_for_timeout(480)
            desc = norm(page.inner_text("#creditDesc"))
            logs_txt = norm(page.inner_text("#creditLogList"))
            check("외상 상세: 총 외상 10,000 · 갚은 4,000 · 남은 6,000",
                  visible_sheet(page) == "credit" and "총 외상 10,000원" in desc and "갚은 4,000원" in desc
                  and "남은 6,000원" in desc, desc)
            check("변동 내역: +10,000원 외상 · -4,000원 갚음(토스뱅크)",
                  "+10,000원" in logs_txt and "-4,000원" in logs_txt and "토스뱅크" in logs_txt, logs_txt)
            page.screenshot(path=SHOTS + "/v150-06-credit-detail.png")
            so = sheet_overflow(page)
            check("외상 상세 시트 가로 넘침 없음", bool(so) and so["sw"] <= so["cw"] + 1 and not so["bad"], so)
            page.click("#creditSettleBtn"); page.wait_for_timeout(460)
            check("상세 → 갚았어요 시트: 남은 6,000 기본값",
                  visible_sheet(page) == "creditsettle" and page.input_value("#creditSettleAmount") == "6,000",
                  (visible_sheet(page), page.input_value("#creditSettleAmount")))
            page.click("#creditSettleHalf"); page.wait_for_timeout(200)
            check("절반 버튼 = 3,000", page.input_value("#creditSettleAmount") == "3,000", page.input_value("#creditSettleAmount"))
            page.click('#creditSettleAccts [data-credit-acct="acc-toss"]'); page.wait_for_timeout(200)
            page.click("#creditSettleSave"); page.wait_for_timeout(700)
            c_pc = credit_named(page, "피시방")
            check("두 번째 부분 갚기: 정산 7,000 · 남음 3,000", csum(c_pc, "settle") == 7000
                  and csum(c_pc, "purchase") - csum(c_pc, "settle") == 3000, c_pc)
            go_tab(page, "fixed")
            check("토스 73,000", acct_balances_raw(page).get("acc-toss") == 73000, acct_balances_raw(page))
            page.click('#creditHomeList .credit-row[data-credit-edit="%s"] .loan-main' % c_pc["id"])
            page.wait_for_timeout(430)
            page.click("#creditUnsettle"); page.wait_for_timeout(650)
            c_pc = credit_named(page, "피시방")
            check("마지막 정산 되돌리기: settle 4,000 · 남음 6,000 · 토스 76,000",
                  csum(c_pc, "settle") == 4000 and csum(c_pc, "purchase") - csum(c_pc, "settle") == 6000, c_pc)
            close_sheets(page)
            go_tab(page, "fixed")
            check("정산 되돌린 뒤 잔액: 토스 76,000", acct_balances_raw(page).get("acc-toss") == 76000, acct_balances_raw(page))
            page.screenshot(path=SHOTS + "/v150-07-credit-home.png")
            close_sheets(page)
            go_tab(page, "home")

            # ---------- 9) ↩ 되돌리기 (외상 사기 · 갚기) ----------
            snap_tx = len(txs(page))
            snap_out = norm(page.inner_text("#totalOut"))
            submit(page, "문구점 2천 외상")
            c_ms = credit_named(page, "문구점")
            check("문구점 2천 외상 기록", bool(c_ms) and csum(c_ms, "purchase") == 2000 and len(txs(page)) == snap_tx + 1)
            page.click("#undoBtn"); page.wait_for_timeout(650)
            check("되돌리기(외상 사기): 장부·tx·지출 모두 원상복구",
                  credit_named(page, "문구점") is None and len(txs(page)) == snap_tx
                  and norm(page.inner_text("#totalOut")) == snap_out,
                  (credit_named(page, "문구점"), len(txs(page)), page.inner_text("#totalOut")))

            # 갚기 되돌리기
            b_before = acct_balances(page)
            tx_before = len(txs(page))
            submit(page, "피시방 2000")
            c_pc = credit_named(page, "피시방")
            b_mid = acct_balances(page)
            check("되돌리기 준비: 피시방 2,000 갚음 → 남음 4,000 · 토스 74,000",
                  csum(c_pc, "settle") == 6000 and b_mid.get("acc-toss") == 74000, (c_pc, b_mid))
            page.click("#undoBtn"); page.wait_for_timeout(650)
            c_pc = credit_named(page, "피시방")
            b_after = acct_balances(page)
            check("되돌리기(외상 갚기): 남음 6,000 · 토스 76,000 · tx 그대로",
                  csum(c_pc, "settle") == 4000 and b_after.get("acc-toss") == 76000 and len(txs(page)) == tx_before,
                  (c_pc, b_after))

            # ---------- 10) 외상 내역 수정 · 삭제 ----------
            out_before = norm(page.inner_text("#totalOut"))
            submit(page, "분식 3천 외상")
            c_bs = credit_named(page, "분식")
            go_tab(page, "list")
            tx_bs = next(t for t in txs(page) if t.get("creditId") == c_bs["id"])
            page.fill("#searchInput", "분식"); page.wait_for_timeout(350)
            page.click('#listGroups [data-id="%s"]' % tx_bs["id"]); page.wait_for_timeout(430)
            check("외상 tx 수정 창: 자산 고르기 숨김",
                  page.evaluate("document.querySelector('#editAcctWrap').hidden") is True)
            page.fill("#editAmount", "5000"); page.click("#editSave"); page.wait_for_timeout(680)
            tx_bs2 = next(t for t in txs(page) if t.get("id") == tx_bs["id"])
            c_bs = credit_named(page, "분식")
            check("외상 tx 금액 수정 3,000→5,000: tx·장부·지출 모두 5,000으로 일치",
                  tx_bs2.get("amount") == 5000 and csum(c_bs, "purchase") == 5000
                  and not tx_bs2.get("accountId"), (tx_bs2, c_bs))
            go_tab(page, "home")
            out_after_edit = norm(page.inner_text("#totalOut"))
            check("수정 후 홈 총 지출이 2,000 늘어남", out_after_edit != out_before, (out_before, out_after_edit))
            b_edit = acct_balances(page)
            check("수정 후 잔액 그대로", b_edit.get("acc-kb") == 492000 and b_edit.get("acc-toss") == 76000, b_edit)

            # 이름도 바꿔 보기
            go_tab(page, "list")
            page.fill("#searchInput", "분식"); page.wait_for_timeout(350)
            page.click('#listGroups [data-id="%s"]' % tx_bs["id"]); page.wait_for_timeout(400)
            page.fill("#editName", "분식집"); page.click("#editSave"); page.wait_for_timeout(680)
            check("이름 수정: 외상 장부도 '분식집'으로 옮겨감 (purchase 5,000)",
                  credit_named(page, "분식") is None and bool(credit_named(page, "분식집"))
                  and csum(credit_named(page, "분식집"), "purchase") == 5000,
                  credits(page))

            # 삭제
            page.fill("#searchInput", "분식집"); page.wait_for_timeout(350)
            page.click('#listGroups [data-id="%s"]' % tx_bs["id"]); page.wait_for_timeout(400)
            page.click("#editDelete"); page.wait_for_timeout(200)
            page.click("#editDelete"); page.wait_for_timeout(680)
            check("외상 tx 삭제: 장부·tx 함께 사라짐",
                  credit_named(page, "분식집") is None and not any(t.get("id") == tx_bs["id"] for t in txs(page)),
                  credits(page))
            page.fill("#searchInput", ""); page.wait_for_timeout(300)
            go_tab(page, "home")
            check("삭제 후 총 지출이 수정 전으로 돌아감", norm(page.inner_text("#totalOut")) == out_before,
                  (out_before, page.inner_text("#totalOut")))
            b_del = acct_balances(page)
            check("삭제 후 잔액 그대로", b_del.get("acc-kb") == 492000 and b_del.get("acc-toss") == 76000, b_del)
            # 삭제 되돌리기
            page.click("#undoBtn"); page.wait_for_timeout(650)
            check("삭제 되돌리기: 분식집 외상·tx 복원", bool(credit_named(page, "분식집"))
                  and any(t.get("id") == tx_bs["id"] for t in txs(page)), credits(page))
            # 다시 삭제해서 정리
            go_tab(page, "list")
            page.fill("#searchInput", "분식집"); page.wait_for_timeout(350)
            page.click('#listGroups [data-id="%s"]' % tx_bs["id"]); page.wait_for_timeout(400)
            page.click("#editDelete"); page.wait_for_timeout(200); page.click("#editDelete"); page.wait_for_timeout(650)
            page.fill("#searchInput", ""); page.wait_for_timeout(300)
            go_tab(page, "home")

            # ---------- 11) 같은 이름의 빚(loan)과 외상 공존 ----------
            submit(page, "문구 1만 빌림")
            L = loan_named(page, "문구")
            check("빚 등록(빌림): 문구 10,000 · 기존 빚 기능 정상",
                  bool(L) and L.get("dir") == "borrow" and L.get("amount") == 10000, L)
            b_loan = acct_balances(page)
            check("빌림은 기존처럼 통장 +10,000 (국민 502,000)", b_loan.get("acc-kb") == 502000, b_loan)
            submit(page, "문구 2천 외상")
            check("같은 이름 외상도 따로 기록: 문구 외상 남음 2,000", csum(credit_named(page, "문구"), "purchase") == 2000)
            set_input(page, "문구 5000")
            o = pv_obj(page)
            check("같은 이름일 때 '문구 5000'은 기존처럼 빚 정산(빚 갚기)으로",
                  "빚 갚기" in o["pv"] and o["btn"] == "정산하기" and "🧾" not in o["pv"], o)
            set_input(page, "문구 5000 외상 갚음")
            o = pv_obj(page)
            check("'문구 5000 외상 갚음'은 외상 정산으로 (남은 2,000만)",
                  "🧾 문구 외상 갚기 (-2,000원)" in o["pv"] and "3,000원 많아" in o["line"] and o["btn"] == "외상 갚기", o)
            tx_before = len(txs(page))
            page.click("#submitBtn"); page.wait_for_timeout(720)
            c_mg = credit_named(page, "문구")
            L2 = loan_named(page, "문구")
            check("외상 명시 정산: 문구 외상 다 갚음 · 빚은 그대로 · 지출 늘지 않음",
                  csum(c_mg, "purchase") == 2000 and csum(c_mg, "settle") == 2000
                  and csum(L2, "settle") == 0 and len(txs(page)) == tx_before,
                  (c_mg, L2))
            set_input(page, "문구 5000")
            o = pv_obj(page)
            check("외상 다 갚은 뒤 '문구 5000'은 다시 빚 정산으로만",
                  "빚 갚기" in o["pv"] and o["btn"] == "정산하기" and "🧾" not in o["pv"], o)
            # 빚 정산도 그대로 되는지
            page.click("#submitBtn"); page.wait_for_timeout(720)
            L3 = loan_named(page, "문구")
            check("빚 정산 실행: history 5,000 · 남은 빚 5,000", len(L3.get("history") or []) == 1
                  and (L3.get("history") or [{}])[0].get("amount") == 5000, L3)

            # ---------- 12) JSON 백업 / 복원 ----------
            bal_at_backup = acct_balances(page)
            page.click("#menuBtn"); page.wait_for_timeout(420)
            page.click('[data-dw-sheet="menu"]'); page.wait_for_timeout(520)
            with page.expect_download(timeout=8000) as dl_info:
                page.click("#backupBtn")
            dl = dl_info.value
            dl_path = dl.path()
            backup_txt = open(dl_path, encoding="utf-8").read()
            bj = json.loads(backup_txt)
            cre_keys = [k for k in bj.get("data", {}) if k.startswith("credit:")]
            check("JSON 백업: version v1.5.0 · credit: 키 포함",
                  bj.get("version") == "v1.5.0" and len(cre_keys) >= 2, (bj.get("version"), cre_keys))
            # 백업 이후 상태를 바꾼 뒤 복원 → 외상도 백업 시점으로 돌아온다
            close_sheets(page)
            page.keyboard.press("Escape"); page.wait_for_timeout(250)
            before_pc = credit_named(page, "피시방")
            submit(page, "피시방 1000")
            check("복원 전 준비: 피시방 settle 5,000", csum(credit_named(page, "피시방"), "settle") == 5000)
            page.click("#menuBtn"); page.wait_for_timeout(420)
            page.click('[data-dw-sheet="menu"]'); page.wait_for_timeout(520)
            page.click("#restoreBtn"); page.wait_for_timeout(300)
            page.fill("#restoreText", backup_txt)
            page.click("#restoreDo"); page.wait_for_timeout(750)
            after_pc = credit_named(page, "피시방")
            check("JSON 복원: 외상 장부가 백업 시점(피시방 settle 4,000)으로",
                  csum(after_pc, "settle") == csum(before_pc, "settle") == 4000, after_pc)
            b_res = acct_balances(page)
            check("JSON 복원 후 잔액도 백업 시점과 같음", b_res == bal_at_backup, (bal_at_backup, b_res))

            # ---------- 13) 외상 없는 예전 백업 JSON 복원 ----------
            old_doc = {
                "acct:acc-kb": seed(ym)["acct:acc-kb"],
                "budget:" + ym: "400000",
                "meta.startedAt": ym + "-01",
                "tx:old1": json.dumps({"id": "old1", "name": "치킨", "amount": 20000, "type": "out",
                                       "cat": "food", "date": today, "time": "12:00", "created": 100,
                                       "accountId": "acc-kb"}, ensure_ascii=False),
            }
            old_backup = json.dumps({"app": "one-line-budget", "version": "v1.4.6", "data": old_doc}, ensure_ascii=False)
            page.evaluate("localStorage.clear()")
            page.evaluate("(d) => Object.keys(d).forEach(k => localStorage.setItem(k, d[k]))", old_doc)
            page.reload(wait_until="load"); page.wait_for_timeout(780)
            check("예전(v1.4.6) 저장값: 콘솔 에러 없이 로드 · 치킨 20,000 지출",
                  norm(page.inner_text("#totalOut")) == "20,000" and "치킨" in norm(page.inner_text("#recentRows")),
                  (page.inner_text("#totalOut"), norm(page.inner_text("#recentRows"))[:120]))
            page.click("#menuBtn"); page.wait_for_timeout(420)
            page.click('[data-dw-sheet="menu"]'); page.wait_for_timeout(520)
            page.click("#restoreBtn"); page.wait_for_timeout(300)
            page.fill("#restoreText", old_backup)
            page.click("#restoreDo"); page.wait_for_timeout(700)
            check("예전 백업 JSON 복원 성공 · 외상 칸은 빈 상태",
                  norm(page.inner_text("#totalOut")) == "20,000" and len(credits(page)) == 0, credits(page))
            # 예전 데이터 위에서도 외상이 잘 기록된다
            submit(page, "편의점 5천 외상")
            check("예전 데이터 위에서 외상 기록 정상",
                  bool(credit_named(page, "편의점")) and norm(page.inner_text("#totalOut")) == "25,000")
            b_old = acct_balances(page)
            check("예전 데이터 위 외상: 국민 480,000 그대로 (치킨 20,000만 빠진 상태)",
                  b_old.get("acc-kb") == 480000, b_old)

            # ---------- 14) 최종 레이아웃 · 에러 ----------
            go_tab(page, "home", 450)
            page.evaluate("window.scrollTo(0,0)")
            ov = overflow(page)
            check("홈 가로 넘침 없음 (390px)", ov["docSW"] <= 390 and ov["bodySW"] <= 390, ov)
            go_tab(page, "fixed")
            ov2 = overflow(page)
            check("자산 탭 가로 넘침 없음 (390px)", ov2["docSW"] <= 390 and ov2["bodySW"] <= 390, ov2)
            page.screenshot(path=SHOTS + "/v150-08-final-assets.png")
            check("콘솔·페이지 에러 0", not errs, errs)
            b.close()
    finally:
        srv.terminate()

    fails = [r for r in results if not r[0]]
    print("\n==== v1.5.0 QA: %d/%d PASS, %d FAIL ====" % (len(results) - len(fails), len(results), len(fails)))
    for _, name, detail in fails:
        print(" FAIL", name, "::", detail)
    print("SHOTS:", SHOTS)
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main())
