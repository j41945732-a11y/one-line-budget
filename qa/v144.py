"""한 줄 가계부 v1.4.4 — 5종 개선 검증 (iPhone 390×844).

1) 내역 탭 하단 버튼 → 검색어·구분·분류·자산 필터 모두 '전체'로 초기화
   (분석 탭 분류 상세·카테고리 상세 시트에서 필터를 걸어 이동하는 경로는 기존처럼 유지)
2) 도움말 시트의 지인 이름(손기택) → 예시 이름(김철수)
3) 분석 탭 달력 '오늘로' 버튼 (다른 날/다른 달일 때만 보이고, 누르면 이번 달 오늘로)
4) 내역 요약의 '이체 N건 · 빚 N건'을 한 줄 아래로 분리 (#listSum, #listSearchSum)
5) 홈 '카테고리별 지출' 자세히 보기 → 카테고리별 지출 상세 시트
   (총 지출, 금액순 카테고리별 금액·비율·건수·막대, 누르면 그 분류 필터로 내역 이동, 빈 상태)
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

PORT = 8891
ROOT = "/workspace/work/one-line-budget-site"
DL = "/workspace/downloads"
UA = ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 "
      "(KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1")


def norm(s):
    return re.sub(r"\s+", " ", s or "").strip()


def seed():
    def j(v):
        return json.dumps(v, ensure_ascii=False)
    return {
        "acct:acc-kb": j({"id": "acc-kb", "name": "국민은행", "alias": "국민", "kind": "bank",
                          "opening": 500000, "color": "#2461E7", "created": 1}),
        "acct:acc-sv": j({"id": "acc-sv", "name": "적금", "alias": "적금", "kind": "savings",
                          "opening": 100000, "color": "#8B5CF6", "created": 2}),
        "tx:t1": j({"id": "t1", "name": "치킨", "amount": 20000, "type": "out", "cat": "food",
                    "date": "2026-12-14", "time": "20:30", "created": 1001, "accountId": "acc-kb"}),
        "tx:t2": j({"id": "t2", "name": "버스", "amount": 1500, "type": "out", "cat": "transport",
                    "date": "2026-12-15", "time": "08:10", "created": 1002, "accountId": "acc-kb"}),
        "tx:t3": j({"id": "t3", "name": "영화", "amount": 12000, "type": "out", "cat": "fun",
                    "date": "2026-12-16", "time": "19:00", "created": 1003, "accountId": "acc-kb"}),
        "tx:t4": j({"id": "t4", "name": "편의점", "amount": 3000, "type": "out", "cat": "food",
                    "date": "2026-12-17", "time": "22:00", "created": 1004, "accountId": "acc-kb"}),
        "tx:t5": j({"id": "t5", "name": "알바", "amount": 100000, "type": "in", "cat": "income",
                    "date": "2026-12-10", "time": "09:00", "created": 1005, "accountId": "acc-kb"}),
        "tx:t6": j({"id": "t6", "name": "교재", "amount": 24000, "type": "out", "cat": "life",
                    "date": "2026-12-12", "time": "13:00", "created": 1006, "accountId": "acc-sv"}),
        "trf:old1": j({"id": "old1", "from": "acc-kb", "to": "acc-sv", "amount": 30000,
                       "memo": "적금 이체", "date": "2026-12-11", "created": 2001}),
        "loan:ln-1": j({"id": "ln-1", "dir": "lend", "name": "손기택", "amount": 18000,
                        "date": "2026-12-05", "accountId": "acc-kb", "settled": False, "created": 1}),
        "budget:2026-12": "400000",
        "meta.startedAt": "2026-12-01",
    }


def main():
    srv = subprocess.Popen([sys.executable, "-m", "http.server", str(PORT), "--bind", "127.0.0.1"],
                           cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(1.2)
    errs, results = [], []
    url = "http://127.0.0.1:%d/index.html" % PORT

    def check(name, cond, detail=""):
        results.append((bool(cond), name, detail))
        print(("PASS  " if cond else "FAIL  ") + name + ("  ::  " + str(detail) if detail != "" else ""))

    def load(page, data):
        page.evaluate("""(d) => { localStorage.clear();
            Object.keys(d).forEach(k => localStorage.setItem(k, d[k])); }""", data)
        page.reload(wait_until="load")
        page.wait_for_timeout(900)

    def vspread(page):
        return page.evaluate("""() => ({
            doc: document.documentElement.scrollWidth, win: window.innerWidth,
            body: document.body.scrollWidth })""")

    try:
        urllib.request.urlopen(url, timeout=5).read()
        with sync_playwright() as p:
            b = p.chromium.launch()
            ctx = b.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2,
                                is_mobile=True, has_touch=True, user_agent=UA,
                                locale="ko-KR", timezone_id="Asia/Seoul")
            page = ctx.new_page()
            page.on("pageerror", lambda e: errs.append("pageerror: " + str(e)))
            page.on("console", lambda m: errs.append("console." + m.type + ": " + m.text) if m.type == "error" else None)
            page.goto(url, wait_until="load")
            load(page, seed())

            # ---------- 0) 버전 ----------
            page.click("#menuBtn"); page.wait_for_timeout(550)
            page.click('[data-dw-sheet="about"]'); page.wait_for_timeout(550)
            ver = (page.text_content("#aboutVer") or "").strip()
            check("버전 v1.4.6", ver == "v1.4.6", ver)
            page.click('[data-sheet="about"] .sheet-x'); page.wait_for_timeout(350)

            # ---------- 5) 홈 카테고리별 지출 상세 시트 ----------
            page.click("#goCats")
            page.wait_for_timeout(500)
            cs = page.evaluate("""() => {
                const sh = document.querySelector('[data-sheet="catsum"]');
                const rows = [...sh.querySelectorAll('#catsumList .cs-row')].map(x => {
                    const r = x.getBoundingClientRect();
                    const bar = x.querySelector('.cs-bar i');
                    const box = x.querySelector('.cs-bar');
                    return { cat: x.getAttribute('data-cat-jump'), text: x.innerText.replace(/\\s+/g,' ').trim(),
                             h: r.height, w: r.width, bar: bar.style.width,
                             barW: bar.getBoundingClientRect().width, boxW: box.getBoundingClientRect().width };
                });
                return {
                    open: !sh.hidden, tab: document.querySelector('#viewHome').hidden ? 'not-home' : 'home',
                    analysisHidden: document.querySelector('#viewAnalysis').hidden,
                    month: sh.querySelector('#catsumMonth').textContent.trim(),
                    total: sh.querySelector('#catsumTotal').innerText.replace(/\\s+/g,'').trim(),
                    sub: sh.querySelector('#catsumSub').textContent.trim(),
                    emptyHidden: sh.querySelector('#catsumEmpty').hidden,
                    noteHidden: sh.querySelector('#catsumNote').hidden,
                    listHidden: sh.querySelector('#catsumList').hidden,
                    rows: rows, scrollW: sh.scrollWidth, clientW: sh.clientWidth
                };
            }""")
            check("자세히 보기 → 카테고리별 지출 상세 시트가 열림", cs["open"])
            check("분석 탭으로 이동하지 않고 홈에 머무름", cs["tab"] == "home" and cs["analysisHidden"], cs["tab"])
            check("시트 상단 '12월 총 지출'", cs["month"] == "12월 총 지출", cs["month"])
            check("이번 달 총 지출 60,500원", cs["total"] == "60,500원", cs["total"])
            check("부제 4개 카테고리 · 5건", cs["sub"] == "4개 카테고리 · 5건", cs["sub"])
            cats = [r["cat"] for r in cs["rows"]]
            check("지출 있는 카테고리만 금액 순 (생활·식비·여가·교통)", cats == ["life", "food", "fun", "transport"], cats)
            r0 = cs["rows"]
            check("생활 24,000원 40% 1건", len(r0) > 0 and "생활" in r0[0]["text"] and "24,000원" in r0[0]["text"]
                  and "40%" in r0[0]["text"] and "1건" in r0[0]["text"], r0[0]["text"] if r0 else None)
            check("식비 23,000원 38% 2건", len(r0) > 1 and "식비" in r0[1]["text"] and "23,000원" in r0[1]["text"]
                  and "38%" in r0[1]["text"] and "2건" in r0[1]["text"], r0[1]["text"] if len(r0) > 1 else None)
            check("여가 12,000원 20% 1건", len(r0) > 2 and "12,000원" in r0[2]["text"] and "20%" in r0[2]["text"]
                  and "1건" in r0[2]["text"], r0[2]["text"] if len(r0) > 2 else None)
            check("교통 1,500원 2% 1건", len(r0) > 3 and "1,500원" in r0[3]["text"] and "2%" in r0[3]["text"]
                  and "1건" in r0[3]["text"], r0[3]["text"] if len(r0) > 3 else None)
            check("비율 막대가 비율대로 (생활 100%, 교통 > 0 작음)",
                  all(r["bar"].endswith("%") and r["barW"] > 0 for r in r0)
                  and r0[0]["barW"] > r0[1]["barW"] > r0[2]["barW"] > r0[3]["barW"], [r["bar"] for r in r0])
            check("카테고리 행 터치 높이 44px 이상", all(r["h"] >= 44 for r in r0), [round(r["h"], 1) for r in r0])
            check("시트 가로 넘침 없음", cs["scrollW"] <= cs["clientW"], (cs["scrollW"], cs["clientW"]))
            check("상세 시트 열었을 때 페이지 가로 넘침 없음",
                  vspread(page)["doc"] <= vspread(page)["win"], vspread(page))
            page.screenshot(path=DL + "/budget-v144-cats.png")

            # 카테고리(식비) 누르면 시트 닫고 식비 필터 내역으로 이동
            page.click('#catsumList [data-cat-jump="food"]')
            page.wait_for_timeout(500)
            after_cat = page.evaluate("""() => ({
                overlayHidden: document.querySelector('#overlay').hidden,
                listVisible: !document.querySelector('#viewList').hidden,
                typeOn: [...document.querySelectorAll('#typeFilters .fchip.on')].map(x => x.innerText.trim()),
                badge: (() => { const e = document.querySelector('#listSearchSum');
                    return e.hidden ? '' : e.innerText.replace(/\\s+/g,' ').trim(); })(),
                rows: [...document.querySelectorAll('#listGroups .row')].map(r => r.innerText.replace(/\\s+/g,' ').trim())
            })""")
            check("카테고리 누르면 시트가 닫힘", after_cat["overlayHidden"])
            check("내역 탭으로 이동 · 지출+식비 필터", after_cat["listVisible"]
                  and after_cat["typeOn"] == ["지출", "식비"], after_cat["typeOn"])
            check("배지 '분류 식비' 표시", "분류 식비" in after_cat["badge"], after_cat["badge"])
            check("식비 내역만 (치킨·편의점 2건)", len(after_cat["rows"]) == 2
                  and any("치킨" in r for r in after_cat["rows"]) and any("편의점" in r for r in after_cat["rows"]),
                  after_cat["rows"])

            # ---------- 1) 내역 탭 버튼 → 전체 초기화 ----------
            page.click('#assetFilters [data-acctf="acc-kb"]'); page.wait_for_timeout(350)
            page.fill("#searchInput", "치킨"); page.wait_for_timeout(350)
            before_reset = page.evaluate("""() => ({
                typeOn: [...document.querySelectorAll('#typeFilters .fchip.on')].map(x => x.innerText.trim()),
                acctOn: [...document.querySelectorAll('#assetFilters .fchip.on')].map(x => x.innerText.trim()),
                q: document.querySelector('#searchInput').value,
                badge: !document.querySelector('#listSearchSum').hidden })""")
            check("초기화 전 필터 걸림 (지출·식비·국민·검색어 치킨)", before_reset["q"] == "치킨"
                  and before_reset["typeOn"] == ["지출", "식비"]
                  and before_reset["acctOn"] == ["국민은행"] and before_reset["badge"], before_reset)

            page.click('[data-tab="list"]')   # 이미 내역 탭일 때 다시 누르기
            page.wait_for_timeout(450)
            reset1 = page.evaluate("""() => ({
                typeOn: [...document.querySelectorAll('#typeFilters .fchip.on')].map(x => x.innerText.trim()),
                acctOn: [...document.querySelectorAll('#assetFilters .fchip.on')].map(x => x.innerText.trim()),
                q: document.querySelector('#searchInput').value,
                badgeHidden: document.querySelector('#listSearchSum').hidden,
                sumHidden: document.querySelector('#listSum').hidden,
                rows: document.querySelectorAll('#listGroups .row').length })""")
            check("같은 내역 탭 버튼 다시 누르면 검색어 비움", reset1["q"] == "", repr(reset1["q"]))
            check("구분·분류 칩 '전체·모든 분류'로", reset1["typeOn"] == ["전체", "모든 분류"], reset1["typeOn"])
            check("자산 칩 '전체 자산'으로", reset1["acctOn"] == ["전체 자산"], reset1["acctOn"])
            check("배지 숨김 · 전체 요약 줄 보임", reset1["badgeHidden"] and not reset1["sumHidden"])
            check("내역 전체 8건 표시", reset1["rows"] == 8, reset1["rows"])

            # 다른 탭에서 내역 탭 전환해도 초기화
            page.click('#typeFilters [data-type="in"]'); page.wait_for_timeout(350)
            page.click('#assetFilters [data-acctf="acc-sv"]'); page.wait_for_timeout(350)
            page.click('[data-tab="home"]'); page.wait_for_timeout(350)
            page.click('[data-tab="list"]'); page.wait_for_timeout(450)
            reset2 = page.evaluate("""() => ({
                typeOn: [...document.querySelectorAll('#typeFilters .fchip.on')].map(x => x.innerText.trim()),
                acctOn: [...document.querySelectorAll('#assetFilters .fchip.on')].map(x => x.innerText.trim()),
                badgeHidden: document.querySelector('#listSearchSum').hidden,
                rows: document.querySelectorAll('#listGroups .row').length })""")
            check("다른 탭 → 내역 탭 전환도 전체 초기화", reset2["typeOn"] == ["전체", "모든 분류"]
                  and reset2["acctOn"] == ["전체 자산"] and reset2["badgeHidden"] and reset2["rows"] == 8, reset2)

            # 분석 탭 분류 상세에서 필터 걸어 이동하는 경로는 필터 유지
            page.click('[data-tab="analysis"]'); page.wait_for_timeout(500)
            page.click('#catDetail [data-cat-jump="food"]'); page.wait_for_timeout(500)
            keep1 = page.evaluate("""() => ({
                listVisible: !document.querySelector('#viewList').hidden,
                typeOn: [...document.querySelectorAll('#typeFilters .fchip.on')].map(x => x.innerText.trim()),
                badge: (() => { const e = document.querySelector('#listSearchSum');
                    return e.hidden ? '' : e.innerText.replace(/\\s+/g,' ').trim(); })(),
                rows: document.querySelectorAll('#listGroups .row').length })""")
            check("분석 탭 분류 상세 → 내역 이동은 필터 유지 (지출·식비)",
                  keep1["listVisible"] and keep1["typeOn"] == ["지출", "식비"]
                  and "분류 식비" in keep1["badge"] and keep1["rows"] == 2, keep1)

            # 자산 필터가 걸린 채로 상세 시트에서 다른 분류로 이동하면 자산 필터는 풀린다
            page.click('#assetFilters [data-acctf="acc-kb"]'); page.wait_for_timeout(300)
            page.click('[data-tab="home"]'); page.wait_for_timeout(350)
            page.click("#goCats"); page.wait_for_timeout(450)
            page.click('#catsumList [data-cat-jump="life"]'); page.wait_for_timeout(500)
            keep2 = page.evaluate("""() => ({
                typeOn: [...document.querySelectorAll('#typeFilters .fchip.on')].map(x => x.innerText.trim()),
                acctOn: [...document.querySelectorAll('#assetFilters .fchip.on')].map(x => x.innerText.trim()),
                rows: [...document.querySelectorAll('#listGroups .row')].map(r => r.innerText.replace(/\\s+/g,' ').trim())
            })""")
            check("상세 시트 → 생활 분류 이동: 지출+생활, 자산 필터는 전체로",
                  keep2["typeOn"] == ["지출", "생활"] and keep2["acctOn"] == ["전체 자산"], keep2)
            check("생활 내역(교재)이 보임", any("교재" in r for r in keep2["rows"]), keep2["rows"])

            # ---------- 4) 내역 요약 이체·빚 한 줄 아래로 분리 ----------
            page.click('[data-tab="list"]'); page.wait_for_timeout(450)   # 초기화
            ls = page.evaluate("""() => {
                const s = document.querySelector('#listSum');
                const tl = s.querySelector('.trf-line');
                const sr = s.getBoundingClientRect();
                const tr = tl ? tl.getBoundingClientRect() : null;
                return { text: s.innerText.replace(/\\s+/g,' ').trim(),
                         hasTl: !!tl, disp: tl ? getComputedStyle(tl).display : '',
                         top: tr ? tr.top : 0, bottom: tr ? tr.bottom : 0, sTop: sr.top, sBottom: sr.bottom,
                         trf: tl ? tl.innerText.replace(/\\s+/g,' ').trim() : '',
                         hidden: s.hidden };
            }""")
            check("전체 요약 줄에 이체 1건 · 빚 1건", ls["hasTl"] and ls["trf"] == "🔁 이체 1건 · 🤝 빚 1건", ls["trf"])
            check("#listSum 이체·빚 부분이 block으로 다음 줄에 내려감",
                  ls["disp"] == "block" and ls["top"] >= ls["sTop"] + 14 and ls["bottom"] <= ls["sBottom"] + 1, ls)
            check("전체 요약 첫 줄 유지 (총 8건 · 지출 -60,500원 · 수입 +100,000원)",
                  "총 8건" in ls["text"] and "-60,500원" in ls["text"] and "+100,000원" in ls["text"], ls["text"])
            page.screenshot(path=DL + "/budget-v144-list.png")

            # 필터 배지(#listSearchSum): 자산 국민은행 필터 → 총 7건, 합계 +63,500원, 이체·빚 아래 줄
            page.click('#assetFilters [data-acctf="acc-kb"]'); page.wait_for_timeout(400)
            bd = page.evaluate("""() => {
                const el = document.querySelector('#listSearchSum');
                const big = el.querySelector('.big').getBoundingClientRect();
                const ex = el.querySelector('.ls-extra');
                const exr = ex ? ex.getBoundingClientRect() : null;
                return { hidden: el.hidden, text: el.innerText.replace(/\\s+/g,' ').trim(),
                         extra: ex ? ex.innerText.replace(/\\s+/g,' ').trim() : '',
                         disp: ex ? getComputedStyle(ex).display : '', bigTop: big.top,
                         exTop: exr ? exr.top : 0, bigBottom: big.bottom,
                         h: el.getBoundingClientRect().height };
            }""")
            check("필터 배지: 총 7건 · 합계 +63,500원", (not bd["hidden"]) and "총 7건" in bd["text"]
                  and "합계 +63,500원" in bd["text"], bd["text"])
            check("필터 배지 이체 1건 · 빚 1건이 별도 줄", bd["extra"] == "🔁 이체 1건 · 🤝 빚 1건"
                  and bd["disp"] == "block" and bd["exTop"] >= bd["bigBottom"] - 2, bd)
            check("필터 배지 가로 넘침 없음(배지 높이 2줄 이상)",
                  bd["h"] >= 40 and vspread(page)["doc"] <= vspread(page)["win"], (bd["h"], vspread(page)))
            page.click('#assetFilters [data-acctf="all"]'); page.wait_for_timeout(350)

            # ---------- 3) 달력 '오늘로' 버튼 ----------
            page.click('[data-tab="analysis"]'); page.wait_for_timeout(550)
            cal0 = page.evaluate("""() => ({
                btnHidden: document.querySelector('#calToday').hidden,
                month: document.querySelector('#calMonthLabel').textContent.trim(),
                on: (document.querySelector('.cal-cell.on') || {}).getAttribute
                    ? document.querySelector('.cal-cell.on').getAttribute('data-date') : '',
                today: document.querySelector('.cal-cell.today').getAttribute('data-date') })""")
            check("이번 달 오늘 선택 상태면 '오늘로' 버튼 숨김", cal0["btnHidden"] and cal0["on"] == cal0["today"], cal0)

            page.click('.cal-cell[data-date="2026-12-10"]'); page.wait_for_timeout(400)
            cal1 = page.evaluate("""() => {
                const btn = document.querySelector('#calToday');
                const r = btn.getBoundingClientRect();
                const nx = document.querySelector('#calNext').getBoundingClientRect();
                return { hidden: btn.hidden, text: btn.innerText.trim(), on: document.querySelector('.cal-cell.on').getAttribute('data-date'),
                         w: r.width, h: r.height, left: r.left, right: r.right, nxRight: nx.right, nxLeft: nx.left,
                         dayTitle: document.querySelector('#calDayTitle').textContent.trim() };
            }""")
            check("다른 날짜를 고르면 '오늘로' 버튼이 나타남", (not cal1["hidden"]) and cal1["text"] == "오늘로" and cal1["on"] == "2026-12-10", cal1)
            check("'오늘로' 버튼이 월 이동 버튼과 겹치지 않고 화면 안 (높이 ≥ 28)",
                  cal1["left"] >= cal1["nxRight"] + 4 and cal1["right"] <= 390 and cal1["h"] >= 28, cal1)
            check("달력 화면 가로 넘침 없음", vspread(page)["doc"] <= vspread(page)["win"], vspread(page))
            page.screenshot(path=DL + "/budget-v144-cal.png")

            page.click("#calToday"); page.wait_for_timeout(450)
            cal2 = page.evaluate("""() => ({
                btnHidden: document.querySelector('#calToday').hidden,
                month: document.querySelector('#calMonthLabel').textContent.trim(),
                on: document.querySelector('.cal-cell.on').getAttribute('data-date'),
                today: document.querySelector('.cal-cell.today').getAttribute('data-date'),
                dayTitle: document.querySelector('#calDayTitle').textContent.trim() })""")
            # 기대 문구는 실행한 날의 '오늘'에서 만든다 (예전엔 '12월 19일'이 하루 박혀 있어 다음 날부터 실패)
            _today_md = "%d월 %d일" % (int(cal2["today"][5:7]), int(cal2["today"][8:10]))
            check("'오늘로' 누르면 오늘 날짜 선택 · 버튼 숨김",
                  cal2["btnHidden"] and cal2["on"] == cal2["today"] and cal2["month"] == "12월"
                  and _today_md in cal2["dayTitle"], cal2)

            page.click("#calPrev"); page.wait_for_timeout(450)
            cal3 = page.evaluate("""() => ({ btnHidden: document.querySelector('#calToday').hidden,
                month: document.querySelector('#calMonthLabel').textContent.trim() })""")
            check("다른 달(11월)을 보면 '오늘로' 버튼이 나타남", (not cal3["btnHidden"]) and cal3["month"] == "11월", cal3)

            page.click("#calToday"); page.wait_for_timeout(450)
            cal4 = page.evaluate("""() => ({ btnHidden: document.querySelector('#calToday').hidden,
                month: document.querySelector('#calMonthLabel').textContent.trim(),
                on: document.querySelector('.cal-cell.on').getAttribute('data-date'),
                today: document.querySelector('.cal-cell.today').getAttribute('data-date') })""")
            check("다른 달에서 '오늘로' 누르면 이번 달·오늘로 복귀",
                  cal4["btnHidden"] and cal4["month"] == "12월" and cal4["on"] == cal4["today"], cal4)

            page.click("#calNext"); page.wait_for_timeout(450)
            cal5 = page.evaluate("""() => ({ btnHidden: document.querySelector('#calToday').hidden,
                month: document.querySelector('#calMonthLabel').textContent.trim() })""")
            check("다음 해(1월)를 봐도 '오늘로' 버튼이 나타남", (not cal5["btnHidden"]) and cal5["month"] == "1월", cal5)
            page.click("#calToday"); page.wait_for_timeout(450)

            # ---------- 2) 도움말 시트 예시 이름 ----------
            page.click("#menuBtn"); page.wait_for_timeout(600)
            page.click('[data-dw-sheet="help"]'); page.wait_for_timeout(650)
            help = page.evaluate("""() => {
                const sh = document.querySelector('[data-sheet="help"]');
                return { open: !sh.hidden, text: sh.innerText,
                         hscroll: sh.scrollWidth <= sh.clientWidth };
            }""")
            check("도움말 시트 열림", help["open"])
            check("도움말에 '김철수 2만 빌림'", "김철수 2만 빌림" in help["text"])
            check("도움말에 '김철수 2만 빌려줌'", "김철수 2만 빌려줌" in help["text"])
            check("도움말에 '김철수 18000'", "김철수 18000" in help["text"])
            check("도움말에 지인 이름(손기택) 없음", "손기택" not in help["text"])
            check("도움말 도움말 시트 가로 넘침 없음", help["hscroll"])
            page.click('[data-sheet="help"] .sheet-x'); page.wait_for_timeout(350)

            # ---------- 5-b) 지출 0건일 때 빈 상태 ----------
            load(page, {"acct:acc-kb": json.dumps({"id": "acc-kb", "name": "국민은행", "kind": "bank",
                                                   "opening": 100000, "color": "#2461E7", "created": 1}, ensure_ascii=False),
                        "tx:t1": json.dumps({"id": "t1", "name": "용돈", "amount": 50000, "type": "in", "cat": "income",
                                             "date": "2026-12-10", "time": "09:00", "created": 1, "accountId": "acc-kb"},
                                            ensure_ascii=False),
                        "meta.startedAt": "2026-12-01"})
            page.click("#goCats"); page.wait_for_timeout(500)
            em = page.evaluate("""() => {
                const sh = document.querySelector('[data-sheet="catsum"]');
                return { open: !sh.hidden, total: sh.querySelector('#catsumTotal').innerText.replace(/\\s+/g,'').trim(),
                         emptyHidden: sh.querySelector('#catsumEmpty').hidden,
                         listHidden: sh.querySelector('#catsumList').hidden,
                         noteHidden: sh.querySelector('#catsumNote').hidden,
                         emptyText: sh.querySelector('#catsumEmpty').innerText.replace(/\\s+/g,' ').trim(),
                         rows: sh.querySelectorAll('.cs-row').length };
            }""")
            check("지출 0건: 상세 시트 총 0원", em["open"] and em["total"] == "0원", em["total"])
            check("지출 0건: 빈 상태 문구 보이고 목록·안내 숨김",
                  (not em["emptyHidden"]) and em["listHidden"] and em["noteHidden"] and em["rows"] == 0
                  and "지출이 없어요" in em["emptyText"], em)
            page.screenshot(path=DL + "/budget-v144-cats-empty.png")

            b.close()
    finally:
        srv.terminate()

    check("콘솔 에러 0", len(errs) == 0, errs)
    failed = [r for r in results if not r[0]]
    print("\n==== v1.4.4 QA: %d/%d PASS, %d FAIL ====" % (len(results) - len(failed), len(results), len(failed)))
    for ok, name, detail in failed:
        print("  FAIL:", name, "::", detail)
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
