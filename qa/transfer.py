"""이체 내역 표시 · 은행별 내역 · 설정 자산 관리 · 전체 자산 제외 검증.

실제 Supabase 보관함은 절대 건드리지 않는다. 정적 서버 + mock localStorage만 쓴다.
"""
import json
import os
import subprocess
import sys
import time
import urllib.request

os.environ["LD_LIBRARY_PATH"] = "/workspace/work/libs/sysroot/usr/lib/x86_64-linux-gnu:" + os.environ.get("LD_LIBRARY_PATH", "")

from playwright.sync_api import sync_playwright

PORT = 8851
ROOT = "/workspace/work/one-line-budget-site"
SHOTS = "/workspace/downloads/one-line-budget-2026-12-15"
UA = ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 "
      "(KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1")


def seed():
    def j(v):
        return json.dumps(v, ensure_ascii=False)
    data = {
        "acct:acc-kb": j({"id": "acc-kb", "name": "국민은행", "alias": "국민", "kind": "bank",
                          "opening": 500000, "color": "#2461E7", "created": 1}),
        "acct:acc-kb2": j({"id": "acc-kb2", "name": "케이뱅크", "alias": "케뱅", "kind": "bank",
                           "opening": 100000, "color": "#12945F", "created": 2}),
        "acct:acc-sv": j({"id": "acc-sv", "name": "청년 적금", "alias": "적금", "kind": "savings",
                          "opening": 300000, "color": "#8B5CF6", "created": 3}),
        "tx:t1": j({"id": "t1", "name": "치킨", "amount": 20000, "type": "out", "cat": "food",
                    "date": "2026-12-14", "time": "20:30", "created": 1001, "accountId": "acc-kb"}),
        "tx:t2": j({"id": "t2", "name": "알바", "amount": 300000, "type": "in", "cat": "income",
                    "date": "2026-12-13", "time": "09:00", "created": 1002, "accountId": "acc-kb2"}),
        "tx:t3": j({"id": "t3", "name": "버스", "amount": 1500, "type": "out", "cat": "transport",
                    "date": "2026-12-14", "time": "08:10", "created": 1003, "accountId": "acc-kb"}),
        "tx:t4": j({"id": "t4", "name": "교재", "amount": 32000, "type": "out", "cat": "life",
                    "date": "2026-12-10", "time": "13:00", "created": 1004, "accountId": "acc-sv"}),
        # 예전 형식(type·time 없는) 이체 기록도 그대로 읽혀야 한다
        "trf:old1": j({"id": "old1", "from": "acc-kb", "to": "acc-kb2", "amount": 30000,
                       "memo": "옛 이체", "date": "2026-12-11", "created": 5}),
        "loan:ln-1": j({"id": "ln-1", "dir": "lend", "name": "손기택", "amount": 18000,
                        "date": "2026-12-05", "accountId": "acc-kb", "settled": False, "created": 1}),
        "budget:2026-12": "400000",
        "meta.startedAt": "2026-12-01",
    }
    return data


def main():
    srv = subprocess.Popen([sys.executable, "-m", "http.server", str(PORT), "--bind", "127.0.0.1"],
                           cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(1.2)
    os.makedirs(SHOTS, exist_ok=True)
    url = "http://127.0.0.1:%d/index.html" % PORT
    errs, supabase = [], []
    results = []

    def check(name, cond, detail):
        results.append((bool(cond), name, detail))
        print(("PASS  " if cond else "FAIL  ") + name + "  ::  " + str(detail))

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

            def sheet():
                return page.evaluate("""() => { const s = [...document.querySelectorAll('#overlay .sheet')]
                    .filter(x => !x.hidden); return s.length ? s[0].getAttribute('data-sheet') : null; }""")

            def snap():
                return page.evaluate("""() => ({
                    out: document.querySelector('#totalOut').textContent,
                    ready: document.querySelector('#totalIn').textContent,
                    readyLabel: document.querySelector('#readyLabel').textContent,
                    acctTotal: document.querySelector('#acctTotal').innerText.replace(/\\s+/g, ''),
                    acctRows: [...document.querySelectorAll('#acctRows .acct-row')].map(r => r.innerText.replace(/\\s+/g, ' ').trim()),
                    recent: [...document.querySelectorAll('#recentRows .row')].map(r => r.innerText.replace(/\\s+/g, ' ').trim()),
                    exclNote: (() => { const e = document.querySelector('#acctExclNote'); return e && !e.hidden ? e.innerText.trim() : ''; })(),
                    savedPill: (() => { const e = document.querySelector('#acctSumPill'); return e && !e.hidden ? e.innerText.replace(/\\s+/g, ' ').trim() : ''; })()
                })""")

            def close_all_sheets():
                page.evaluate("""() => { document.querySelectorAll('#overlay .sheet').forEach(s => {
                    if (!s.hidden && s.querySelector('.sheet-x')) s.querySelector('.sheet-x').click(); }); }""")
                page.wait_for_timeout(280)

            base = snap()
            # 잔액: 국민 500000-20000-1500-30000-18000=430500, 케뱅 100000+300000+30000=430000, 적금 268000
            check("첫 화면 총 지출 = 53,500원", base["out"] == "53,500", base["out"])
            check("첫 화면 내 통장·현금 = 860,500원", base["ready"] == "860,500" and base["readyLabel"] == "내 통장·현금",
                  base["ready"] + " / " + base["readyLabel"])
            check("첫 화면 전체 자산 = 1,128,500원", base["acctTotal"] == "1,128,500원", base["acctTotal"])
            check("자산 카드에 잔액 표시", any("430,500원" in r for r in base["acctRows"])
                  and any("430,000원" in r for r in base["acctRows"]), base["acctRows"])
            check("예전 이체 기록이 홈 최근 내역에 보임", any("이체" in r and "국민은행 → 케이뱅크" in r for r in base["recent"]),
                  base["recent"])

            # ---------- 1) 이체 실행 ----------
            page.click('[data-tab="fixed"]')
            page.wait_for_timeout(500)
            page.click("#acctTransferBtn")
            page.wait_for_timeout(500)
            page.select_option("#trfFrom", "acc-kb")
            page.select_option("#trfTo", "acc-kb2")
            page.fill("#trfAmount", "50000")
            page.fill("#trfMemo", "생활비")
            page.wait_for_timeout(200)
            check("이체 시트 열림", sheet() == "transfer", sheet())
            page.click("#trfSave")
            page.wait_for_timeout(700)
            after_trf = snap()

            page.click('[data-tab="home"]')
            page.wait_for_timeout(500)
            home_after = snap()
            check("이체 실행 후 총 지출 그대로(53,500원)", home_after["out"] == "53,500", home_after["out"])
            check("이체 실행 후 내 통장·현금 그대로", home_after["ready"] == "860,500", home_after["ready"])
            check("홈 최근 내역에 새 이체(생활비)가 뜸",
                  any("이체" in r and "국민은행 → 케이뱅크" in r and "50,000원" in r and "생활비" in r for r in home_after["recent"]),
                  home_after["recent"])
            check("이체 후 잔액: 국민 380,500 / 케뱅 480,000",
                  any("380,500원" in r for r in home_after["acctRows"])
                  and any("480,000원" in r for r in home_after["acctRows"]),
                  home_after["acctRows"])
            page.screenshot(path=SHOTS + "/01-home-transfer.png")

            # ---------- 2) 내역 탭 ----------
            page.click('[data-tab="list"]')
            page.wait_for_timeout(600)
            list_info = page.evaluate("""() => ({
                rows: [...document.querySelectorAll('#listGroups .row')].map(r => r.innerText.replace(/\\s+/g, ' ').trim()),
                sum: document.querySelector('#listSum').innerText.replace(/\\s+/g, ' ').trim(),
                chips: [...document.querySelectorAll('#typeFilters .fchip')].map(c => c.innerText.trim())
            })""")
            check("내역 탭에 이체가 지출·수입과 함께 뜸",
                  any("이체" in r and "생활비" in r for r in list_info["rows"]), list_info["rows"])
            check("내역 요약에 총 지출 53,500원 유지", "-53,500원" in list_info["sum"], list_info["sum"])
            check("내역 탭에 이체 필터 칩이 있음", any("이체" in c for c in list_info["chips"]), list_info["chips"])

            page.click('#typeFilters [data-type="trf"]')
            page.wait_for_timeout(450)
            trf_only = page.evaluate("""() => ({
                rows: [...document.querySelectorAll('#listGroups .row')].map(r => r.innerText.replace(/\\s+/g, ' ').trim()),
                badge: (() => { const e = document.querySelector('#listSearchSum'); return e && !e.hidden ? e.innerText.replace(/\\s+/g, ' ').trim() : ''; })()
            })""")
            check("이체 필터: 이체 2건만 (새 이체 + 예전 이체)",
                  len(trf_only["rows"]) == 2 and all("이체" in r for r in trf_only["rows"]), trf_only["rows"])
            check("이체 필터 배너에 '옮긴 돈' 표시", "옮긴 돈" in trf_only["badge"] and "80,000원" in trf_only["badge"],
                  trf_only["badge"])
            page.screenshot(path=SHOTS + "/02-list-transfer.png")

            # 자산 필터: 그 자산이 관련된 일반 기록 + 이체가 모두 나온다
            page.click('#typeFilters [data-type="all"]')
            page.wait_for_timeout(300)
            page.click('#assetFilters [data-acctf="acc-kb2"]')
            page.wait_for_timeout(450)
            kb2_rows = page.evaluate("""() => [...document.querySelectorAll('#listGroups .row')]
                .map(r => r.innerText.replace(/\\s+/g, ' ').trim())""")
            check("내역 탭 자산 필터(케이뱅크)에 알바 + 이체가 함께 뜸",
                  any("알바" in r for r in kb2_rows) and any("이체" in r for r in kb2_rows)
                  and not any("치킨" in r or "교재" in r for r in kb2_rows), kb2_rows)
            page.click('#assetFilters [data-acctf="all"]')
            page.wait_for_timeout(450)

            # ---------- 3) 이체 상세 → 취소 시 잔액 원복 ----------
            page.click('#listGroups [data-trf]')
            page.wait_for_timeout(500)
            tv = page.evaluate("""() => ({
                sheet: (() => { const s = [...document.querySelectorAll('#overlay .sheet')].filter(x => !x.hidden);
                    return s.length ? s[0].getAttribute('data-sheet') : null; })(),
                route: document.querySelector('#trfRoute').innerText.replace(/\\s+/g, ' ').trim(),
                amt: document.querySelector('#trfViewAmt').innerText.replace(/\\s+/g, ''),
                memo: document.querySelector('#trfViewMemo').hidden ? '' : document.querySelector('#trfViewMemo').innerText.trim()
            })""")
            check("이체 상세 시트가 열림", tv["sheet"] == "trfview", tv["sheet"])
            check("이체 상세: 보낸/받은 자산과 금액", "국민은행" in tv["route"] and "케이뱅크" in tv["route"]
                  and tv["amt"] == "50,000원" and tv["memo"] == "생활비", tv)
            page.screenshot(path=SHOTS + "/05-transfer-detail.png")
            page.click("#trfViewDelete")
            page.wait_for_timeout(200)
            armed = page.evaluate("document.querySelector('#trfViewDelete').innerText.trim()")
            page.click("#trfViewDelete")
            page.wait_for_timeout(700)
            undone = page.evaluate("""() => ({
                rows: [...document.querySelectorAll('#acctRows .acct-row')].map(r => r.innerText.replace(/\\s+/g, ' ').trim()),
                trf: Object.keys(localStorage).filter(k => k.indexOf('trf:') === 0).map(k => JSON.parse(localStorage.getItem(k)))
            })""")
            check("이체 취소 버튼은 한 번 더 눌러 확인", armed == "정말 취소할까요?", armed)
            check("이체 취소 시 양쪽 잔액 원복(국민 430,500 / 케뱅 430,000)",
                  any("430,500원" in r for r in undone["rows"]) and any("430,000원" in r for r in undone["rows"]),
                  undone["rows"])
            check("이체 취소 후 저장된 이체는 예전 1건만", len(undone["trf"]) == 1 and undone["trf"][0]["id"] == "old1",
                  undone["trf"])

            # 다시 한 건 넣어 두고 은행별 내역에서 확인한다
            page.click('[data-tab="fixed"]')
            page.wait_for_timeout(400)
            page.click("#acctTransferBtn")
            page.wait_for_timeout(450)
            page.select_option("#trfFrom", "acc-kb")
            page.select_option("#trfTo", "acc-kb2")
            page.fill("#trfAmount", "50000")
            page.fill("#trfMemo", "생활비")
            page.click("#trfSave")
            page.wait_for_timeout(650)

            # ---------- 4) 자산 탭 → 은행별 내역 ----------
            page.click('[data-tab="fixed"]')
            page.wait_for_timeout(500)
            page.click('#acctRows [data-acct-view="acc-kb2"]')
            page.wait_for_timeout(600)
            kb2 = page.evaluate("""() => ({
                sheet: (() => { const s = [...document.querySelectorAll('#overlay .sheet')].filter(x => !x.hidden);
                    return s.length ? s[0].getAttribute('data-sheet') : null; })(),
                title: document.querySelector('#acctViewTitle').textContent,
                bal: document.querySelector('#acctViewBal').innerText.replace(/\\s+/g, ''),
                inSum: document.querySelector('#acctViewIn').textContent,
                outSum: document.querySelector('#acctViewOut').textContent,
                rows: [...document.querySelectorAll('#acctViewList .ahv-row')].map(r => r.innerText.replace(/\\s+/g, ' ').trim())
            })""")
            check("은행(케이뱅크)을 누르면 거래 내역 시트가 열림", kb2["sheet"] == "acctview" and kb2["title"] == "케이뱅크", kb2)
            check("케이뱅크 잔액 = 480,000원", kb2["bal"] == "480,000원", kb2["bal"])
            check("케이뱅크 들어온 돈 = +380,000원 / 나간 돈 = 0원", kb2["inSum"] == "+380,000원" and kb2["outSum"] == "0원",
                  kb2["inSum"] + " / " + kb2["outSum"])
            check("케이뱅크 내역에 알바·이체 수입만 (치킨·버스 없음)",
                  any("알바" in r and "+300,000원" in r for r in kb2["rows"])
                  and any("이체 받음" in r and "+50,000원" in r and "← 국민은행" in r for r in kb2["rows"])
                  and not any("치킨" in r or "버스" in r for r in kb2["rows"]), kb2["rows"])
            page.screenshot(path=SHOTS + "/03-bank-history.png")

            page.evaluate("document.querySelector('#acctViewList [data-trf]').click()")
            page.wait_for_timeout(450)
            check("은행 내역의 이체를 누르면 이체 상세", sheet() == "trfview", sheet())
            close_all_sheets()

            page.click('#acctRows [data-acct-view="acc-kb"]')
            page.wait_for_timeout(600)
            kb1 = page.evaluate("""() => ({
                title: document.querySelector('#acctViewTitle').textContent,
                inSum: document.querySelector('#acctViewIn').textContent,
                outSum: document.querySelector('#acctViewOut').textContent,
                rows: [...document.querySelectorAll('#acctViewList .ahv-row')].map(r => r.innerText.replace(/\\s+/g, ' ').trim())
            })""")
            check("국민은행 나간 돈 = -119,500원 (지출 21,500 + 이체 80,000 + 빌려줌 18,000)",
                  kb1["outSum"] == "-119,500원", kb1["outSum"])
            check("국민은행 이체는 '-50,000원 (→ 케이뱅크)'로 보임",
                  any("이체 보냄" in r and "-50,000원" in r and "→ 케이뱅크" in r for r in kb1["rows"]), kb1["rows"])
            check("국민은행 내역에 알바(다른 은행 수입)는 없음", not any("알바" in r for r in kb1["rows"]), kb1["rows"])
            close_all_sheets()

            # ---------- 5) 설정 → 내 자산·잔액 ----------
            page.click("#menuBtn")
            page.wait_for_timeout(450)
            page.click('[data-dw-sheet="menu"]')
            page.wait_for_timeout(550)
            page.click('[data-menu="acct"]')
            page.wait_for_timeout(600)
            mgr = page.evaluate("""() => ({
                sheet: (() => { const s = [...document.querySelectorAll('#overlay .sheet')].filter(x => !x.hidden);
                    return s.length ? s[0].getAttribute('data-sheet') : null; })(),
                rows: [...document.querySelectorAll('#acctMgrList .acctm-row')].map(r => r.innerText.replace(/\\s+/g, ' ').trim()),
                toggles: [...document.querySelectorAll('[data-acctm-excl]')].map(i => i.getAttribute('data-acctm-excl') + ':' + i.checked)
            })""")
            check("설정 › 내 자산·잔액 시트가 열림", mgr["sheet"] == "acctmgr", mgr["sheet"])
            check("자산 3개가 포함 토글과 함께 보임", len(mgr["rows"]) == 3 and all("전체 자산 합계에 포함" in r for r in mgr["rows"]),
                  mgr["rows"])
            check("처음엔 모두 포함", all(t.endswith(":true") for t in mgr["toggles"]), mgr["toggles"])

            # 적금을 전체 자산에서 빼기
            page.uncheck('[data-acctm-excl="acc-sv"]')
            page.wait_for_timeout(700)
            excl = snap()
            check("적금을 빼면 전체 자산 = 860,500원", excl["acctTotal"] == "860,500원", excl["acctTotal"])
            check("빼도 잔액은 카드에 그대로 보임 (268,000원 + 제외 배지)",
                  any("청년 적금" in r and "268,000원" in r and "제외" in r for r in excl["acctRows"]), excl["acctRows"])
            check("자산 탭에 '전체 자산 합계에서 빼두었어요' 안내", "빼두었어요" in excl["exclNote"], excl["exclNote"])
            check("적금을 빼면 모은 돈 표시가 사라짐", excl["savedPill"] == "", excl["savedPill"])
            check("홈 내 통장·현금은 그대로 860,500원", excl["ready"] == "860,500", excl["ready"])
            page.screenshot(path=SHOTS + "/04-settings-assets.png")

            # 자산 탭에서 제외 배지·안내가 보이는 화면
            close_all_sheets()
            page.wait_for_timeout(450)
            page.screenshot(path=SHOTS + "/07-asset-tab-excluded.png")
            page.click("#menuBtn")
            page.wait_for_timeout(450)
            page.click('[data-dw-sheet="menu"]')
            page.wait_for_timeout(550)
            page.click('[data-menu="acct"]')
            page.wait_for_timeout(600)

            # 국민은행도 빼면 홈 내 통장·현금이 줄어든다
            page.uncheck('[data-acctm-excl="acc-kb"]')
            page.wait_for_timeout(700)
            excl2 = snap()
            check("국민은행까지 빼면 전체 자산 = 480,000원", excl2["acctTotal"] == "480,000원", excl2["acctTotal"])
            check("국민은행까지 빼면 내 통장·현금 = 480,000원", excl2["ready"] == "480,000", excl2["ready"])
            page.check('[data-acctm-excl="acc-kb"]')
            page.check('[data-acctm-excl="acc-sv"]')
            page.wait_for_timeout(700)
            restored = snap()
            check("다시 모두 포함하면 전체 자산 원복", restored["acctTotal"] == "1,128,500원" and restored["ready"] == "860,500",
                  restored["acctTotal"] + " / " + restored["ready"])

            # 이름·잔액 수정 (설정에서)
            page.click('[data-acctm-edit="acc-kb2"]')
            page.wait_for_timeout(550)
            check("설정에서 자산을 누르면 수정 시트", sheet() == "acct", sheet())
            page.fill("#acctName", "케이뱅크 주거래")
            page.fill("#acctOpening", "150000")
            page.click("#acctSave")
            page.wait_for_timeout(800)
            edited = page.evaluate("""() => ({
                sheet: (() => { const s = [...document.querySelectorAll('#overlay .sheet')].filter(x => !x.hidden);
                    return s.length ? s[0].getAttribute('data-sheet') : null; })(),
                rows: [...document.querySelectorAll('#acctMgrList .acctm-row')].map(r => r.innerText.replace(/\\s+/g, ' ').trim()),
                acctRows: [...document.querySelectorAll('#acctRows .acct-row')].map(r => r.innerText.replace(/\\s+/g, ' ').trim())
            })""")
            check("수정 저장 뒤 설정 자산 관리로 돌아옴", edited["sheet"] == "acctmgr", edited["sheet"])
            check("이름·초기 잔액 수정 반영 (케이뱅크 주거래 / 530,000원)",
                  any("케이뱅크 주거래" in r and "530,000원" in r for r in edited["rows"]), edited["rows"])
            check("자산 탭 카드에도 바로 반영", any("케이뱅크 주거래" in r and "530,000원" in r for r in edited["acctRows"]),
                  edited["acctRows"])
            close_all_sheets()

            # ---------- 6) 파서 회귀 ----------
            close_all_sheets()
            page.click('[data-tab="home"]')
            page.wait_for_timeout(450)

            def pv(text):
                page.fill("#entryInput", text)
                page.wait_for_timeout(250)
                return page.evaluate("""() => ({
                    pv: document.querySelector('#preview').innerText.replace(/\\s+/g, ' ').trim(),
                    loan: document.querySelector('#loanLine').hidden ? '' : document.querySelector('#loanLine').innerText.replace(/\\s+/g, ' ').trim(),
                    disabled: document.querySelector('#submitBtn').disabled
                })""")
            for q, must in [("어제 치킨 2만", "20,000"), ("14일 다이소 5천", "5,000"),
                            ("커피5000", "5,000"), ("손기택 1.8", "18,000")]:
                r = pv(q)
                check("파서 회귀: " + q, (must in r["pv"] or must in r["loan"]) and not r["disabled"], r)

            # ---------- 7) 이체 '전액' 버튼 ----------
            close_all_sheets()
            page.click('[data-tab="fixed"]')
            page.wait_for_timeout(450)
            page.click("#acctTransferBtn")
            page.wait_for_timeout(500)
            page.select_option("#trfFrom", "acc-kb")
            page.select_option("#trfTo", "acc-kb2")
            page.wait_for_timeout(250)
            all_state = page.evaluate("""() => ({
                disabled: document.querySelector('#trfAll').disabled,
                label: document.querySelector('#trfAll').innerText.trim()
            })""")
            check("전액 버튼이 잔액 있을 때 활성", all_state["label"] == "전액" and all_state["disabled"] is False, all_state)
            page.click("#trfAll")
            page.wait_for_timeout(300)
            filled = page.evaluate("""() => ({
                amt: document.querySelector('#trfAmount').value,
                note: document.querySelector('#trfNote').innerText.replace(/\\s+/g, ' ').trim()
            })""")
            check("전액을 누르면 보내는 자산 잔액(380,500)이 채워짐", filled["amt"] == "380,500", filled)
            check("전액을 채우면 옮긴 뒤 잔액 0원 안내", "380,500 → 0원" in filled["note"], filled["note"])
            page.screenshot(path=SHOTS + "/06-transfer-all-btn.png")

            page.select_option("#trfFrom", "acc-sv")
            page.wait_for_timeout(350)
            sw = page.evaluate("document.querySelector('#trfAmount').value")
            check("보내는 자산을 바꾸면 그 자산 잔액(268,000)으로 다시 채움", sw == "268,000", sw)
            page.select_option("#trfFrom", "acc-kb")
            page.wait_for_timeout(350)
            back = page.evaluate("document.querySelector('#trfAmount').value")
            check("다시 국민은행을 고르면 380,500으로 다시 채움", back == "380,500", back)

            page.click("#trfSave")
            page.wait_for_timeout(700)
            full = page.evaluate("""() => ({
                acctRows: [...document.querySelectorAll('#acctRows .acct-row')].map(r => r.innerText.replace(/\\s+/g, ' ').trim()),
                out: document.querySelector('#totalOut').textContent
            })""")
            check("전액 이체 후 국민은행 잔액 0원, 총 지출은 그대로",
                  any("국민은행" in r and "0원" in r for r in full["acctRows"]) and full["out"] == "53,500", full)

            page.click("#acctTransferBtn")
            page.wait_for_timeout(500)
            page.select_option("#trfFrom", "acc-kb")
            page.wait_for_timeout(300)
            zero = page.evaluate("document.querySelector('#trfAll').disabled")
            check("잔액 0원인 자산을 고르면 전액 버튼이 비활성", zero is True, zero)
            close_all_sheets()

            b.close()
    finally:
        srv.terminate()

    print("CONSOLE ERRORS:", errs)
    print("SUPABASE REQUESTS:", supabase)
    ok = len([r for r in results if r[0]]) == len(results)
    print("RESULT:", "ALL PASS (%d)" % len(results) if ok and not errs and not supabase else "FAIL")
    if errs or supabase or not ok:
        sys.exit(1)


if __name__ == "__main__":
    main()
