"""한 줄 가계부 v1.4.3 — 빚 '이자 포함 총액' 표시·줄바꿈 검증 (iPhone 390×844).

자산 탭 '빌린 돈 · 빌려준 돈' 카드 / 빚 전체 보기 시트 / 상세(수정) 시트 / 정산 시트 / 빠른 입력 미리보기에서
  - 오른쪽 큰 금액이 이자 포함 총액(남은 원금 + 이자)인지
  - 상단 '받을 돈'·'갚을 돈' 합계도 이자 포함 총액 기준인지
  - 아랫줄이 '원금 OOO원 · 이자 OOO원'으로 깔끔히 표시되고 '원)'만 외따로 떨어지지 않는지
  - 가로 넘침이 없는지
를 확인한다. 실제 미니앱 보관함은 건드리지 않고 정적 서버 + mock localStorage만 쓴다.
시드는 미니앱에 저장돼 있던 37키 스냅샷(qa/loan_wrap_seed.json)이며,
제보 화면과 같은 '한재호 원금 7,706,200원 · 이자 800원'으로 테스트 안에서 바꾼다.
"""
import json
import os
import re
import subprocess
import sys
import time
import urllib.request

os.environ["LD_LIBRARY_PATH"] = "/workspace/work/libs/sysroot/usr/lib/x86_64-linux-gnu:" + os.environ.get("LD_LIBRARY_PATH", "")

from playwright.sync_api import sync_playwright

PORT = 8870
ROOT = "/workspace/work/one-line-budget-site"
SHOT = "/workspace/downloads/budget-loan-wrap-fixed.png"
SEED = os.path.join(os.path.dirname(os.path.abspath(__file__)), "loan_wrap_seed.json")
UA = ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 "
      "(KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1")
HAN_KEY = "loan:mxlk6kps-43vmx"   # 한재호 빚 키
HAN_ID = "mxlk6kps-43vmx"


def norm(s):
    return re.sub(r"\s+", " ", s or "").strip()


def won(n):
    return "{:,}".format(int(n)) + "원"


def set_input(page, text):
    page.fill("#entryInput", "")
    page.click("#entryInput")
    page.fill("#entryInput", text)
    page.wait_for_timeout(340)


def visible_sheet(page):
    return page.evaluate("""() => { const s = [...document.querySelectorAll('#overlay .sheet')].find(x => !x.hidden);
        return s ? s.getAttribute('data-sheet') : null; }""")


def close_sheets(page):
    page.evaluate("""() => { document.querySelectorAll('#overlay .sheet').forEach(s => { if (!s.hidden) s.querySelector('.sheet-x').click(); }); }""")
    page.wait_for_timeout(250)


def sheet_overflow(page):
    return page.evaluate("""() => {
        const s = [...document.querySelectorAll('#overlay .sheet')].find(x => !x.hidden);
        const r = s.getBoundingClientRect(); let bad = [];
        s.querySelectorAll('*').forEach(el => { const q = el.getBoundingClientRect();
            if (!q.width && !q.height) return;
            const cs = getComputedStyle(el); if (cs.display === 'none' || cs.visibility === 'hidden') return;
            if (q.right - r.right > 0.5 || q.left - r.left < -0.5 || el.scrollWidth - el.clientWidth > 1)
                bad.push(el.tagName + '.' + String(el.className).slice(0, 30) + '#' + el.id); });
        return { sheet: s.getAttribute('data-sheet'), sw: s.scrollWidth, cw: s.clientWidth,
                 docSW: document.documentElement.scrollWidth, vw: innerWidth, bad: bad.slice(0, 6) };
    }""")


def row_geom(page, sel):
    return page.evaluate("""(sel) => {
        const row = document.querySelector(sel);
        if (!row) return null;
        const amt = row.querySelector('.loan-amt'), li = row.querySelector('.loan-interest');
        const out = { row: sel, amt: amt ? amt.innerText.trim() : null,
                      text: row.innerText.replace(/\\s+/g, ' ').trim() };
        if (li) {
            const lr = li.getBoundingClientRect();
            const parts = [...li.querySelectorAll('.li-part')].map(p => {
                const pr = p.getBoundingClientRect();
                const range = document.createRange(); range.selectNodeContents(p);
                const rects = [...range.getClientRects()].filter(q => q.width > 1 && q.height > 1);
                return { text: p.innerText, rects: rects.length, top: pr.top, bottom: pr.bottom,
                         left: pr.left, right: pr.right, sw: p.scrollWidth, cw: p.clientWidth };
            });
            const tops = []; parts.forEach(p => { if (!tops.some(t => Math.abs(t - p.top) < 2)) tops.push(p.top); });
            out.li = { text: li.innerText.replace(/\\s+/g, ' ').trim(), lines: tops.length, parts: parts,
                       sw: li.scrollWidth, cw: li.clientWidth, left: lr.left, right: lr.right,
                       top: lr.top, bottom: lr.bottom, white: getComputedStyle(li).whiteSpace,
                       ws: getComputedStyle(li).wordSpacing };
        }
        return out;
    }""", sel)


def check_row(g, label, want_amt, want_line, bad, notes, allow_lines=1):
    def check(cond, msg):
        (notes if cond else bad).append(("OK   " if cond else "FAIL ") + msg)
    if not g:
        bad.append("FAIL %s: 줄 없음" % label)
        return
    check(g["amt"] == want_amt, "%s 오른쪽 큰 금액 = 이자 포함 총액 %s (실제 %r)" % (label, want_amt, g["amt"]))
    li = g.get("li")
    if not li:
        bad.append("FAIL %s: .loan-interest 없음: %r" % (label, g["text"]))
        return
    check(li["text"] == want_line, "%s 아랫줄 문구: %r" % (label, li["text"]))
    check("(총" not in li["text"], "%s 아랫줄에 총액 중복 없음 (오른쪽 금액이 총액)" % label)
    check(li["sw"] <= li["cw"] + 1, "%s 아랫줄 가로 넘침 없음 (scrollW %d / clientW %d)" % (label, li["sw"], li["cw"]))
    check(len(li["parts"]) == 2, "%s 원금·이자 두 조각 (실제 %d)" % (label, len(li["parts"])))
    for p in li["parts"]:
        check(p["rects"] == 1, "%s '%s' 조각이 줄 안에서 쪼개지지 않음 (rects %d)" % (label, p["text"], p["rects"]))
        check(p["right"] <= li["right"] + 0.5 and p["left"] >= li["left"] - 0.5 and p["sw"] <= p["cw"] + 1,
              "%s '%s' 카드 안에 들어옴 (right %.1f / card right %.1f)" % (label, p["text"], p["right"], li["right"]))
    if len(li["parts"]) == 2:
        p0, p1 = li["parts"]
        same_line = abs(p0["top"] - p1["top"]) < 2
        check(same_line or p1["top"] >= p0["bottom"] - 1.5,
              "%s 원금·이자 조각이 한 줄이거나 아랫줄로 깨끗이 내려감 (원금 bottom %.1f / 이자 top %.1f)" % (label, p0["bottom"], p1["top"]))
    check(li["lines"] <= allow_lines, "%s 줄 수 %d줄 이하 (실제 %d줄)" % (label, allow_lines, li["lines"]))
    check(not re.search(r"(^|\s)원\)", li["text"]), "%s '원)'만 외따로 떨어지지 않음" % label)


def expected_sums(page):
    ls = page.evaluate("""() => { const o = {}; for (let i = 0; i < localStorage.length; i++) {
        const k = localStorage.key(i); if (k.indexOf('loan:') === 0) o[k] = JSON.parse(localStorage.getItem(k)); } return o; }""")
    sums = {"lend": 0, "borrow": 0}
    for l in ls.values():
        amount = l.get("amount", 0)
        hist = l.get("history") or []
        if hist:
            paid = min(amount, sum(h.get("amount", 0) for h in hist))
        elif l.get("settled"):
            paid = amount
        else:
            paid = 0
        remain = max(0, amount - paid)
        itr = max(0, l.get("interest", 0) or 0)
        if not l.get("settled") and remain > 0:
            sums[l["dir"]] += remain + itr
    return sums


def main():
    seed_raw = json.load(open(SEED, encoding="utf-8"))
    assert len(seed_raw) == 37, len(seed_raw)

    srv = subprocess.Popen([sys.executable, "-m", "http.server", str(PORT), "--bind", "127.0.0.1"],
                           cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(1.2)
    os.makedirs(os.path.dirname(SHOT), exist_ok=True)
    errs, supabase, bad, notes = [], [], [], []

    def check(cond, msg):
        (notes if cond else bad).append(("OK   " if cond else "FAIL ") + msg)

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
            # 제보 화면과 같은 값: 한재호 원금 7,706,200원 · 이자 800원 (테스트 안에서만)
            seed = dict(seed_raw)
            h = json.loads(seed[HAN_KEY])
            h["amount"] = 7706200
            h["interest"] = 800
            seed[HAN_KEY] = json.dumps(h, ensure_ascii=False)
            page.evaluate("""(d) => { localStorage.clear();
                Object.keys(d).forEach(k => localStorage.setItem(k, d[k])); }""", seed)
            page.reload(wait_until="load")
            page.wait_for_timeout(900)

            # ---------- 0) 버전 ----------
            page.click("#menuBtn"); page.wait_for_timeout(450)
            page.click('[data-dw-sheet="about"]'); page.wait_for_timeout(550)
            ver = (page.text_content("#aboutVer") or "").strip()
            check(ver == "v1.4.4", "버전 v1.4.4 (실제 %r)" % ver)
            close_sheets(page)
            page.keyboard.press("Escape"); page.wait_for_timeout(250)

            sums = expected_sums(page)
            check(sums["lend"] == 10667000 and sums["borrow"] == 12500, "기대 합계(이자 포함): %r" % sums)

            # ---------- 1) 자산 탭 '빌린 돈 · 빌려준 돈' 카드 ----------
            page.click('[data-tab="fixed"]'); page.wait_for_timeout(500)
            hl = page.inner_text("#loanHomeLend").strip()
            hb = page.inner_text("#loanHomeBorrow").strip()
            check(hl == won(sums["lend"]), "자산 탭 '받을 돈' 합계 이자 포함 %s (실제 %r)" % (won(sums["lend"]), hl))
            check(hb == won(sums["borrow"]), "자산 탭 '갚을 돈' 합계 이자 포함 %s (실제 %r)" % (won(sums["borrow"]), hb))
            g = row_geom(page, "#loanHomeList .loan-row[data-loan-edit='%s']" % HAN_ID)
            check_row(g, "자산 탭 한재호 카드", "7,707,000원", "원금 7,706,200원 · 이자 800원", bad, notes)
            # 이자 없는 줄은 그대로 (전체 보기 시트에서 김민찬 카드 확인)
            gC = row_geom(page, "#loanHomeList .loan-row[data-loan-edit='mxq5905j-ffrtk']")
            check(gC is not None and gC["amt"] == "12,500원", "갚을 돈 최재성 카드: %r" % (gC or {}).get("text"))

            # 카드 전체(합계 + 목록)를 스크린샷으로 저장
            page.evaluate("""() => { const c = document.querySelector('#loanHomeCard');
                if (c) c.scrollIntoView({block: 'center'}); }""")
            page.wait_for_timeout(300)
            page.locator("#loanHomeCard").screenshot(path=SHOT)

            # ---------- 2) 빚 전체 보기 시트 ----------
            page.click("#loanHomeAll"); page.wait_for_timeout(500)
            check(visible_sheet(page) == "loanlist", "빚 전체 보기 시트 열림 (실제 %r)" % visible_sheet(page))
            check(page.inner_text("#loanLendSum").strip() == won(sums["lend"]),
                  "시트 '받을 돈' 합계 %s (실제 %r)" % (won(sums["lend"]), page.inner_text("#loanLendSum").strip()))
            check(page.inner_text("#loanBorrowSum").strip() == won(sums["borrow"]),
                  "시트 '갚을 돈' 합계 %s (실제 %r)" % (won(sums["borrow"]), page.inner_text("#loanBorrowSum").strip()))
            g2 = row_geom(page, "#loanList .loan-row[data-loan-edit='%s']" % HAN_ID)
            check_row(g2, "빚 전체 보기 시트 한재호 카드", "7,707,000원", "원금 7,706,200원 · 이자 800원", bad, notes)
            gK = row_geom(page, "#loanList .loan-row[data-loan-edit='mxlk6c86-igbqm']")
            check(gK is not None and gK["amt"] == "2,810,000원" and gK.get("li") is None,
                  "이자 없는 김민찬 카드 그대로: %r" % (gK or {}).get("text"))
            so = sheet_overflow(page)
            check(so["sw"] <= so["cw"] and not so["bad"], "빚 전체 보기 시트 가로 넘침 없음: %r" % so)

            # ---------- 3) 정산 시트 ----------
            page.click('#loanList .loan-row[data-loan-edit="%s"] [data-loan-settle]' % HAN_ID)
            page.wait_for_timeout(500)
            check(visible_sheet(page) == "settle", "정산 시트 열림 (실제 %r)" % visible_sheet(page))
            sd = page.evaluate("""() => {
                const d = document.querySelector('#settleDesc'); const r = d.getBoundingClientRect();
                const t = d.querySelector('.nw'); const tr = t ? t.getBoundingClientRect() : null;
                let lines = 0;
                if (t) { const range = document.createRange(); range.selectNodeContents(t);
                    lines = [...range.getClientRects()].filter(q => q.width > 1).length; }
                return { text: d.innerText.replace(/\\s+/g, ' ').trim(), sw: d.scrollWidth, cw: d.clientWidth,
                         right: r.right, tot: t ? t.innerText : null, totRight: tr ? tr.right : null,
                         totLines: lines, totWhite: t ? getComputedStyle(t).whiteSpace : null };
            }""")
            check(sd["text"] == "한재호 · 원금 7,706,200원 · 이자 800원 (총 7,707,000원)", "정산 시트 설명: %r" % sd["text"])
            check(sd["tot"] == "(총 7,707,000원)" and sd["totLines"] == 1 and sd["totWhite"] == "nowrap",
                  "정산 시트 총액 한 덩어리(줄 안 쪼개짐): %r" % sd)
            check(sd["sw"] <= sd["cw"] + 1 and sd["totRight"] <= sd["right"] + 0.5, "정산 시트 설명 넘침 없음: %r" % sd)
            check(page.input_value("#settleAmount") == "7,707,000", "정산 기본값 = 이자 포함 총액 7,707,000 (실제 %r)" % page.input_value("#settleAmount"))
            so = sheet_overflow(page)
            check(so["sw"] <= so["cw"] and not so["bad"], "정산 시트 가로 넘침 없음: %r" % so)
            close_sheets(page)

            # ---------- 4) 상세(수정) 시트 ----------
            page.click("#loanHomeAll"); page.wait_for_timeout(450)
            page.click('#loanList .loan-row[data-loan-edit="%s"] .loan-main' % HAN_ID)
            page.wait_for_timeout(500)
            check(visible_sheet(page) == "loan", "빚 상세(수정) 시트 열림 (실제 %r)" % visible_sheet(page))
            ld = norm(page.inner_text("#loanDesc"))
            check("받을 돈 총액 7,707,000원" in ld and "원금 7,706,200원" in ld and "이자 800원" in ld,
                  "상세 시트 총액·원금·이자 안내: %r" % ld)
            check(page.input_value("#loanAmount") == "7,706,200" and page.input_value("#loanInterest") == "800",
                  "상세 시트 입력칸 원금·이자: %r / %r" % (page.input_value("#loanAmount"), page.input_value("#loanInterest")))
            so = sheet_overflow(page)
            check(so["sw"] <= so["cw"] and not so["bad"], "상세 시트 가로 넘침 없음: %r" % so)
            close_sheets(page)

            # ---------- 5) 빠른 입력 미리보기 ----------
            page.click('[data-tab="add"]'); page.wait_for_timeout(350)
            set_input(page, "한재호 7706200 빌려줌 이자 800")
            pv = page.evaluate("""() => { const p = document.querySelector('#preview'); const r = p.getBoundingClientRect();
                const chip = p.querySelector('.pv-chip.loan.reg'); const cr = chip ? chip.getBoundingClientRect() : null;
                return { text: p.innerText.replace(/\\s+/g, ' ').trim(), sw: p.scrollWidth, cw: p.clientWidth, right: r.right,
                         chipText: chip ? chip.innerText : null, chipRight: cr ? cr.right : null,
                         docSW: document.documentElement.scrollWidth, vw: innerWidth }; }""")
            check("총 7,707,000원" in pv["text"], "미리보기 이자·총액 문구: %r" % pv["text"])
            check(pv["sw"] <= pv["cw"] + 1 and pv["docSW"] <= pv["vw"] and (pv["chipRight"] is None or pv["chipRight"] <= pv["right"] + 0.5),
                  "미리보기 가로 넘침 없음: %r" % pv)

            # ---------- 6) 아주 큰 금액 스트레스: 조각이 쪼개지지 않고 '원)'만 떨어지지 않음 ----------
            page.evaluate("""(args) => { const l = JSON.parse(localStorage.getItem(args.k));
                l.amount = 999999999999; l.interest = 12345678; localStorage.setItem(args.k, JSON.stringify(l)); }""",
                          {"k": HAN_KEY})
            page.reload(wait_until="load"); page.wait_for_timeout(850)
            page.click('[data-tab="fixed"]'); page.wait_for_timeout(450)
            g3 = row_geom(page, "#loanHomeList .loan-row[data-loan-edit='%s']" % HAN_ID)
            check_row(g3, "큰 금액 한재호 카드", "1,000,012,345,677원", "원금 999,999,999,999원 · 이자 12,345,678원",
                      bad, notes, allow_lines=2)
            if g3 and g3.get("li"):
                notes.append("INFO 큰 금액 줄 수 %d · 조각 rects %r" % (
                    g3["li"]["lines"], [(p["text"], p["rects"]) for p in g3["li"]["parts"]]))
            page.locator("#loanHomeCard").screenshot(path="/workspace/downloads/budget-loan-wrap-stress.png")

            check(not supabase, "Supabase 요청 없음 (실제 %d건)" % len(supabase))
            check(not errs, "콘솔 에러 0건 (실제 %d건: %r)" % (len(errs), errs[:3]))
            b.close()
    finally:
        srv.terminate()

    print("\n".join(notes))
    print("-" * 60)
    if bad:
        print("\n".join(bad))
        print("RESULT: FAIL %d건 / OK %d건" % (len(bad), len(notes)))
        sys.exit(1)
    print("RESULT: PASS (OK %d건)" % len(notes))
    print("SHOT:", SHOT)


if __name__ == "__main__":
    main()
