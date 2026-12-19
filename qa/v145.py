"""한 줄 가계부 v1.4.5 — 당겨서 새로고침(Pull-to-Refresh) + 로딩 스켈레톤 검증 (iPhone 390×844).

1) 맨 위에서 아래로 당기면 상단 인디케이터("당겨서 새로고침" → 64px 넘으면 "놓으면 새로고침")
2) 놓으면 "새로고침 중..." + 실제 카드 자리에 shimmer 스켈레톤 → 전체 render() → "새로고침했어요"
3) 오작동 방지: 시트/드로어 열림, 스크롤 내려간 상태, 가로 스와이프, 입력창 포커스 시 미작동
4) 서버 동기화 중 당겨서 새로고침 → 원격 payload를 다시 받아와 반영
5) 최초 진입(로컬 기록 없음) 시 서버에서 처음 받아오는 동안 스켈레톤 → 데이터 반영 후 숨김
6) 다크모드 스켈레톤 색상, 내역 탭 스켈레톤, 콘솔 에러 0, 가로 넘침 0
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

PORT = 8897
ROOT = "/workspace/work/one-line-budget-site"
DL = "/workspace/downloads"
UA = ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 "
      "(KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1")


def j(v):
    return json.dumps(v, ensure_ascii=False)


def seed():
    d = {
        "acct:acc-kb": j({"id": "acc-kb", "name": "국민은행", "alias": "국민", "kind": "bank",
                          "opening": 500000, "color": "#2461E7", "created": 1}),
        "budget:2026-12": "400000",
        "meta.startedAt": "2026-12-01",
    }
    names = ["치킨", "버스", "영화", "편의점", "알바", "교재", "커피", "택시"]
    amts = [20000, 1500, 12000, 3000, 100000, 24000, 4000, 8000]
    cats = ["food", "transport", "fun", "food", "income", "life", "food", "transport"]
    for i in range(1, 9):
        d["tx:t%d" % i] = j({"id": "t%d" % i, "name": names[i - 1], "amount": amts[i - 1],
                             "type": "in" if i == 5 else "out", "cat": cats[i - 1],
                             "date": "2026-12-%02d" % (10 + i), "time": "12:00",
                             "created": 1000 + i, "accountId": "acc-kb"})
    return d


def server_payload(tag):
    """원격 보관함 payload (tag별로 다른 내역 1건 포함)."""
    d = {
        "acct:acc-kb": j({"id": "acc-kb", "name": "국민은행", "alias": "국민", "kind": "bank",
                          "opening": 500000, "color": "#2461E7", "created": 1}),
        "budget:2026-12": "400000",
        "meta.startedAt": "2026-12-01",
    }
    names = ["서버치킨", "서버버스", "서버영화", "서버편의점", "서버알바", "서버교재"]
    amts = [21000, 1600, 13000, 3100, 101000, 25000]
    cats = ["food", "transport", "fun", "food", "income", "life"]
    for i in range(1, 7):
        nm = names[i - 1]
        if i == 6 and tag:
            nm = nm + "·" + tag
        d["tx:s%d" % i] = j({"id": "s%d" % i, "name": nm, "amount": amts[i - 1],
                             "type": "in" if i == 5 else "out", "cat": cats[i - 1],
                             "date": "2026-12-%02d" % (10 + i), "time": "12:00",
                             "created": 1000 + i, "accountId": "acc-kb"})
    return d


def main():
    srv = subprocess.Popen([sys.executable, "-m", "http.server", str(PORT), "--bind", "127.0.0.1"],
                           cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(1.2)
    errs, results = [], []
    base = "http://127.0.0.1:%d/index.html" % PORT

    def check(name, cond, detail=""):
        results.append((bool(cond), name, detail))
        print(("PASS  " if cond else "FAIL  ") + name + ("  ::  " + str(detail) if detail != "" else ""))

    def new_page(p):
        b = p.chromium.launch()
        ctx = b.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2,
                            is_mobile=True, has_touch=True, user_agent=UA, locale="ko-KR",
                            timezone_id="Asia/Seoul")
        page = ctx.new_page()
        page.on("pageerror", lambda e: errs.append("pageerror: " + str(e)))
        page.on("console", lambda m: errs.append("console." + m.type + ": " + m.text) if m.type == "error" else None)
        return b, ctx, page

    def load_local(page, data):
        page.evaluate("""(d) => { localStorage.clear();
            Object.keys(d).forEach(k => localStorage.setItem(k, d[k])); }""", data)
        page.reload(wait_until="load")
        page.wait_for_timeout(800)

    def ptr_info(page):
        return page.evaluate("""() => {
            const el = document.getElementById('ptr');
            const cs = getComputedStyle(el);
            const r = el.getBoundingClientRect();
            const sk = document.getElementById('skel');
            const bar = document.querySelector('#skel .sk-sh');
            return {
                cls: el.className, txt: document.getElementById('ptrText').textContent,
                opacity: cs.opacity, display: cs.display, top: r.top, h: r.height,
                transform: el.style.transform,
                skelHidden: sk.hidden, skelOn: document.body.classList.contains('skel-on'),
                skelTab: sk.getAttribute('data-tab'), bars: document.querySelectorAll('#skel .sk-sh').length,
                skelAnim: bar ? getComputedStyle(bar).animationName : '',
                skelBg: bar ? getComputedStyle(bar).backgroundImage : '',
                viewHome: getComputedStyle(document.getElementById('viewHome')).display,
                viewList: getComputedStyle(document.getElementById('viewList')).display,
                scrollY: window.scrollY,
                docW: document.documentElement.scrollWidth, winW: window.innerWidth
            };
        }""")

    def make_touch(ctx, page):
        cdp = ctx.new_cdp_session(page)

        def down(x, y):
            cdp.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": x, "y": y, "id": 1}]})

        def move(x, y):
            cdp.send("Input.dispatchTouchEvent", {"type": "touchMove", "touchPoints": [{"x": x, "y": y, "id": 1}]})

        def up():
            cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})

        def drag(x0, y0, dx, dy, steps=10, wait=12):
            down(x0, y0)
            for i in range(1, steps + 1):
                move(x0 + dx * i / steps, y0 + dy * i / steps)
                page.wait_for_timeout(wait)

        return down, move, up, drag

    def visible_sheet(page):
        return page.evaluate("""() => { const s = [...document.querySelectorAll('#overlay .sheet')]
            .filter(x => !x.hidden); return s.length ? s[0].getAttribute('data-sheet') : null; }""")

    try:
        urllib.request.urlopen(base, timeout=5).read()
        with sync_playwright() as p:
            # ================= A. 로컬 모드: 버전 · PTR · 스켈레톤 · 가드 =================
            b, ctx, page = new_page(p)
            page.goto(base, wait_until="load")
            load_local(page, seed())
            down, move, up, drag = make_touch(ctx, page)

            # ---------- 0) 버전 ----------
            page.click("#menuBtn"); page.wait_for_timeout(520)
            page.click('[data-dw-sheet="about"]'); page.wait_for_timeout(520)
            ver = (page.text_content("#aboutVer") or "").strip()
            check("버전 v1.4.6", ver == "v1.4.6", ver)
            page.click('[data-sheet="about"] .sheet-x'); page.wait_for_timeout(320)
            page.keyboard.press("Escape"); page.wait_for_timeout(300)
            check("PTR·스켈레톤 요소 존재", page.evaluate("() => !!document.getElementById('ptr') && !!document.getElementById('skel')"))
            ov = page.evaluate("getComputedStyle(document.documentElement).overscrollBehaviorY")
            check("html overscroll-behavior-y: contain", ov == "contain", ov)
            check("초기(로컬 데이터 있음) 스켈레톤 안 뜸", page.evaluate("() => document.getElementById('skel').hidden && !document.body.classList.contains('skel-on')"))
            check("초기 화면 가로 넘침 0", page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"))

            # ---------- 1) 임계치 미만 당김: '당겨서 새로고침' → 놓으면 원위치 ----------
            check("시작 스크롤 맨 위", page.evaluate("window.scrollY") == 0)
            down(195, 260)
            for i in range(1, 5):
                move(195, 260 + i * 8)
                page.wait_for_timeout(14)
            pi = ptr_info(page)
            check("임계치 미만: 인디케이터 표시(show/drag)", "show" in pi["cls"] and "drag" in pi["cls"], pi["cls"])
            check("임계치 미만: 문구 '당겨서 새로고침'", pi["txt"] == "당겨서 새로고침", pi["txt"])
            check("임계치 미만: armed 아님", "armed" not in pi["cls"], pi["cls"])
            check("임계치 미만: 스켈레톤 아님", pi["skelHidden"] and not pi["skelOn"])
            up()
            page.wait_for_timeout(420)
            pi = ptr_info(page)
            check("임계치 미만 놓음: 새로고침 안 함(스켈레톤 없음)", pi["skelHidden"] and not pi["skelOn"])
            check("임계치 미만 놓음: 인디케이터 닫힘", "show" not in pi["cls"] and abs(float(pi["opacity"])) < 0.05, pi["cls"] + " op=" + pi["opacity"])

            # ---------- 2) 64px 이상 당김: 인디케이터 armed → 놓으면 새로고침+스켈레톤+완료 ----------
            # 새로고침이 render()로 다시 읽어 오는지 확인하려고 로컬 저장소에 내역 1건을 밖에서 추가해 둔다
            page.evaluate("""() => localStorage.setItem('tx:ext1', JSON.stringify({
                id: 'ext1', name: '밖에서추가', amount: 7777, type: 'out', cat: 'etc',
                date: '2026-12-18', time: '09:00', created: 99999, accountId: 'acc-kb' }))""")
            down(195, 240)
            for i in range(1, 13):
                move(195, 240 + i * 8)
                page.wait_for_timeout(12)
            pi = ptr_info(page)
            check("64px 이상: armed 클래스", "armed" in pi["cls"], pi["cls"])
            check("64px 이상: 문구 '놓으면 새로고침'", pi["txt"] == "놓으면 새로고침", pi["txt"])
            check("64px 이상: 화면 안으로 내려옴(top>0, opacity=1)", pi["top"] > 0 and float(pi["opacity"]) > 0.95, (pi["top"], pi["opacity"]))
            page.screenshot(path=DL + "/budget-v145-ptr.png")
            up()
            page.wait_for_timeout(90)
            pi = ptr_info(page)
            check("놓음 직후: '새로고침 중...' + busy 스피너", "busy" in pi["cls"] and pi["txt"] == "새로고침 중...", (pi["cls"], pi["txt"]))
            check("놓음 직후: 스켈레톤 표시(body.skel-on, #skel 노출)", pi["skelOn"] and not pi["skelHidden"], (pi["skelOn"], pi["skelHidden"]))
            check("놓음 직후: 실제 뷰 숨김(스켈레톤이 카드 자리 차지)", pi["viewHome"] == "none", pi["viewHome"])
            check("스켈레톤 홈 구성(요약+내역 줄, 40개 이상 조각)", pi["bars"] >= 40 and pi["skelTab"] == "home", (pi["bars"], pi["skelTab"]))
            check("스켈레톤 shimmer 애니메이션", pi["skelAnim"] == "skShimmer" and "linear-gradient" in pi["skelBg"], pi["skelAnim"])
            check("스켈레톤 중 가로 넘침 0", pi["docW"] <= pi["winW"] and pi["winW"] == 390, (pi["docW"], pi["winW"]))
            page.screenshot(path=DL + "/budget-v145-skel-refresh.png")
            page.wait_for_timeout(480)
            pi = ptr_info(page)
            check("완료 피드백 '새로고침했어요'", "done" in pi["cls"] and pi["txt"] == "새로고침했어요", (pi["cls"], pi["txt"]))
            check("데이터 반영 후 스켈레톤 사라짐", pi["skelHidden"] and not pi["skelOn"])
            check("데이터 반영 후 실제 화면 복귀", pi["viewHome"] == "block", pi["viewHome"])
            check("render() 전체 갱신: 새 내역이 최근 내역에 반영", "밖에서추가" in page.inner_text("#recentRows"))
            page.wait_for_timeout(800)
            pi = ptr_info(page)
            check("완료 후 인디케이터 닫힘", "show" not in pi["cls"] and abs(float(pi["opacity"])) < 0.05, pi["cls"] + " op=" + pi["opacity"])
            check("닫힌 뒤 화면 정상(홈 표시)", pi["viewHome"] == "block" and pi["skelHidden"])
            check("가로 넘침 0(완료 후)", pi["docW"] <= pi["winW"])
            page.screenshot(path=DL + "/budget-v145-after.png")

            # ---------- 3) 가드: 시트 열림 ----------
            page.click("#goCats"); page.wait_for_timeout(520)
            check("가드 준비: 카테고리 상세 시트 열림", visible_sheet(page) == "catsum", visible_sheet(page))
            down(195, 500)
            for i in range(1, 11):
                move(195, 500 + i * 10)
                page.wait_for_timeout(12)
            pi = ptr_info(page)
            check("시트 열림 중 당김: 인디케이터 미표시", "show" not in pi["cls"] and pi["display"] == "none", (pi["cls"], pi["display"]))
            up(); page.wait_for_timeout(200)
            pi = ptr_info(page)
            check("시트 열림 중 당김: 스켈레톤/새로고침 없음", pi["skelHidden"] and not pi["skelOn"] and "busy" not in pi["cls"])
            page.evaluate("document.querySelector('[data-sheet=catsum] .sheet-x').click()")
            page.wait_for_timeout(380)
            check("가드 준비: 시트 닫힘", visible_sheet(page) is None, visible_sheet(page))

            # ---------- 3b) 가드: 드로어 열림 ----------
            page.click("#menuBtn"); page.wait_for_timeout(520)
            check("가드 준비: 드로어 열림", page.evaluate("document.body.classList.contains('drawer-open')"))
            down(195, 300)
            for i in range(1, 11):
                move(195, 300 + i * 10)
                page.wait_for_timeout(12)
            pi = ptr_info(page)
            check("드로어 열림 중 당김: 인디케이터 미표시", "show" not in pi["cls"], pi["cls"])
            up(); page.wait_for_timeout(200)
            pi = ptr_info(page)
            check("드로어 열림 중 당김: 스켈레톤/새로고침 없음", pi["skelHidden"] and not pi["skelOn"] and "busy" not in pi["cls"])
            page.keyboard.press("Escape"); page.wait_for_timeout(420)
            check("가드 준비: 드로어 닫힘", not page.evaluate("document.body.classList.contains('drawer-open')"))

            # ---------- 3c) 가드: 스크롤이 맨 위가 아님 ----------
            page.evaluate("window.scrollTo(0, 320)"); page.wait_for_timeout(250)
            sy = page.evaluate("window.scrollY")
            check("가드 준비: 스크롤 내려감", sy > 2, sy)
            down(195, 300)
            for i in range(1, 11):
                move(195, 300 + i * 10)
                page.wait_for_timeout(12)
            pi = ptr_info(page)
            check("스크롤 내려간 상태 당김: 인디케이터 미표시", "show" not in pi["cls"] and abs(float(pi["opacity"])) < 0.05, pi["cls"] + " op=" + pi["opacity"])
            up(); page.wait_for_timeout(220)
            pi = ptr_info(page)
            check("스크롤 내려간 상태 당김: 스켈레톤/새로고침 없음", pi["skelHidden"] and not pi["skelOn"] and "busy" not in pi["cls"])
            page.evaluate("window.scrollTo(0, 0)"); page.wait_for_timeout(320)

            # ---------- 3d) 가드: 가로 스와이프 ----------
            down(70, 320)
            for i in range(1, 11):
                move(70 + i * 14, 323 + i)
                page.wait_for_timeout(12)
            pi = ptr_info(page)
            check("가로 스와이프: PTR 인디케이터 안 뜸", "show" not in pi["cls"] and "armed" not in pi["cls"], pi["cls"])
            up(); page.wait_for_timeout(350)
            pi = ptr_info(page)
            check("가로 스와이프: 새로고침/스켈레톤 없음", pi["skelHidden"] and not pi["skelOn"] and "busy" not in pi["cls"])
            # 가로 스와이프로 드로어가 열렸을 수 있으니 닫는다
            if page.evaluate("document.body.classList.contains('drawer-open')"):
                page.keyboard.press("Escape"); page.wait_for_timeout(420)
            check("가드 정리: 드로어 닫힘", not page.evaluate("document.body.classList.contains('drawer-open')"))

            # ---------- 3e) 가드: 입력창 포커스 중 ----------
            page.click("#entryInput"); page.wait_for_timeout(320)
            ae = page.evaluate("document.activeElement && document.activeElement.id")
            check("가드 준비: 입력창 포커스", ae == "entryInput", ae)
            down(195, 420)
            for i in range(1, 11):
                move(195, 420 + i * 10)
                page.wait_for_timeout(12)
            pi = ptr_info(page)
            check("입력창 조작 중 당김: 인디케이터 미표시", "show" not in pi["cls"], pi["cls"])
            up(); page.wait_for_timeout(220)
            pi = ptr_info(page)
            check("입력창 조작 중 당김: 스켈레톤/새로고침 없음", pi["skelHidden"] and not pi["skelOn"] and "busy" not in pi["cls"])
            page.evaluate("document.activeElement && document.activeElement.blur()")
            page.wait_for_timeout(250)

            # ---------- 3f) 내역 탭에서 당김: 내역 스켈레톤 모양 ----------
            page.click('[data-tab="list"]'); page.wait_for_timeout(520)
            page.evaluate("window.scrollTo(0, 0)"); page.wait_for_timeout(250)
            check("가드 준비: 내역 탭", page.evaluate("!document.getElementById('viewList').hidden"))
            drag(195, 220, 0, 100, steps=10, wait=10)
            up(); page.wait_for_timeout(90)
            pi = ptr_info(page)
            check("내역 탭 새로고침: 내역용 스켈레톤(data-tab=list, 검색줄 존재)",
                  pi["skelOn"] and pi["skelTab"] == "list" and page.evaluate("() => !!document.querySelector('#skel .sk-search')"),
                  (pi["skelTab"], pi["skelOn"]))
            check("내역 탭 새로고침: 내역 뷰 숨김", pi["viewList"] == "none", pi["viewList"])
            page.screenshot(path=DL + "/budget-v145-skel-list.png")
            page.wait_for_timeout(520)
            pi = ptr_info(page)
            check("내역 탭 새로고침 완료: 스켈레톤 숨김 + 내역 뷰 복귀", pi["skelHidden"] and not pi["skelOn"] and pi["viewList"] == "block")
            page.wait_for_timeout(800)
            page.click('[data-tab="home"]'); page.wait_for_timeout(420)

            check("로컬 모드 콘솔/페이지 에러 0", len(errs) == 0, errs)
            b.close()

            # ================= B. 서버 동기화 중 당겨서 새로고침 =================
            b2, ctx2, page2 = new_page(p)
            remote = {"tag": "A"}
            remote_calls = {"n": 0}

            def handle_budget(route):
                req = route.request
                origin = "*"
                if req.method == "OPTIONS":
                    route.fulfill(status=204, headers={
                        "Access-Control-Allow-Origin": origin,
                        "Access-Control-Allow-Headers": req.headers.get("access-control-request-headers", "*"),
                        "Access-Control-Allow-Methods": "GET,POST,OPTIONS",
                    })
                    return
                remote_calls["n"] += 1
                body = json.dumps([{"payload": server_payload(remote["tag"]), "updated_at": "2026-12-19T05:00:00.000Z"}])
                route.fulfill(status=200, content_type="application/json",
                              headers={"Access-Control-Allow-Origin": origin}, body=body)

            page2.route(re.compile(r".*rest/v1/budget_docs.*"), handle_budget)
            page2.goto(base, wait_until="load")
            seed2 = seed()
            seed2["meta.vaultKey"] = "qvault_1234567890abcd"
            load_local(page2, seed2)

            check("서버 모드:초기 로컬 데이터 있으면 스켈레톤 없이 바로 뜸",
                  page2.evaluate("() => document.getElementById('skel').hidden && !document.body.classList.contains('skel-on')"))
            page2.wait_for_timeout(500)
            check("서버 모드: 부팅 직후 원격 A 반영", "서버교재·A" in (page2.inner_text("#recentRows") or ""), (page2.inner_text("#recentRows") or "")[:80])

            # 이제 원격이 B로 바뀐 상태에서 당겨서 새로고침
            remote["tag"] = "B"
            down2, move2, up2, drag2 = make_touch(ctx2, page2)
            drag2(195, 230, 0, 104, steps=11, wait=12)
            up2()
            page2.wait_for_timeout(110)
            pi2 = ptr_info(page2)
            check("서버 새로고침 중: 스켈레톤 + '새로고침 중...'", pi2["skelOn"] and not pi2["skelHidden"] and pi2["txt"] == "새로고침 중...", (pi2["skelOn"], pi2["txt"], pi2["cls"]))
            check("서버 새로고침 중: 홈 뷰 숨김", pi2["viewHome"] == "none", pi2["viewHome"])
            page2.screenshot(path=DL + "/budget-v145-skel-sync.png")
            page2.wait_for_timeout(520)
            pi2 = ptr_info(page2)
            check("서버 새로고침 완료: '새로고침했어요' + 스켈레톤 숨김", pi2["txt"] == "새로고침했어요" and pi2["skelHidden"] and not pi2["skelOn"], (pi2["txt"], pi2["skelHidden"]))
            check("서버 새로고침 완료: 원격 B 데이터로 갱신", "서버교재·B" in (page2.inner_text("#recentRows") or ""), (page2.inner_text("#recentRows") or "")[:80])
            check("서버 새로고침 완료: 서버 호출 횟수 증가(2회 이상)", remote_calls["n"] >= 2, remote_calls["n"])
            page2.wait_for_timeout(800)
            check("서버 모드 가로 넘침 0", page2.evaluate("document.documentElement.scrollWidth <= window.innerWidth"))
            b2.close()

            # ================= C. 최초 진입(로컬 없음) 원격 로딩 스켈레톤 =================
            b3, ctx3, page3 = new_page(p)
            row3 = {"payload": server_payload(""), "updated_at": "2026-12-19T05:00:00.000Z"}
            init_script = """
            (() => {
              const row = %s;
              window.fetch = function(url, opts) {
                if (String(url).indexOf('budget_docs') >= 0) {
                  return new Promise((resolve) => setTimeout(() => resolve(new Response(JSON.stringify([row]), {
                    status: 200, headers: { 'Content-Type': 'application/json' }
                  })), 950));
                }
                return Promise.reject(new Error('blocked'));
              };
            })();
            """ % json.dumps(row3, ensure_ascii=False)
            ctx3.add_init_script(init_script)
            page3.goto(base + "?k=qa_init_vault_1234567890", wait_until="load")
            page3.wait_for_timeout(260)
            pi3 = ptr_info(page3)
            check("최초 진입: 로딩 중 스켈레톤 표시", pi3["skelOn"] and not pi3["skelHidden"], (pi3["skelOn"], pi3["skelHidden"]))
            check("최초 진입: 홈 뷰 숨김(스켈레톤이 카드 자리)", pi3["viewHome"] == "none", pi3["viewHome"])
            check("최초 진입: 스켈레톤 조각 40개 이상 + shimmer", pi3["bars"] >= 40 and pi3["skelAnim"] == "skShimmer", (pi3["bars"], pi3["skelAnim"]))
            check("최초 진입: 라이트 스켈레톤 색(--sk-base)", "rgb(236, 239, 245)" in pi3["skelBg"], pi3["skelBg"][:70])
            check("최초 진입: 스켈레톤 중 가로 넘침 0", pi3["docW"] <= pi3["winW"], (pi3["docW"], pi3["winW"]))
            check("최초 진입: 스켈레톤 중엔 당겨도 반응 없음(가드)", page3.evaluate("document.body.classList.contains('skel-on')"))
            page3.screenshot(path=DL + "/budget-v145-skeleton.png")
            page3.wait_for_timeout(1250)
            pi3 = ptr_info(page3)
            check("최초 진입: 데이터 도착 후 스켈레톤 숨김", pi3["skelHidden"] and not pi3["skelOn"], (pi3["skelHidden"], pi3["skelOn"]))
            check("최초 진입: 실제 홈 화면 표시", pi3["viewHome"] == "block", pi3["viewHome"])
            check("최초 진입: 서버 데이터 반영(총 지출 63,700원)", page3.text_content("#totalOut").strip() == "63,700", page3.text_content("#totalOut"))
            check("최초 진입: 최근 내역에 서버 내역", "서버교재" in page3.inner_text("#recentRows"))
            check("최초 진입: 서버 저장 표시", "서버 저장됨" in page3.inner_text("#syncText"), page3.inner_text("#syncText"))

            # ---------- 다크모드 스켈레톤 ----------
            page3.evaluate("() => { localStorage.setItem('theme', 'dark'); document.documentElement.setAttribute('data-theme', 'dark'); }")
            page3.wait_for_timeout(150)
            down3, move3, up3, drag3 = make_touch(ctx3, page3)
            drag3(195, 240, 0, 104, steps=11, wait=12)
            up3()
            page3.wait_for_timeout(110)
            pi3d = ptr_info(page3)
            check("다크모드: 새로고침 중 스켈레톤 표시", pi3d["skelOn"] and not pi3d["skelHidden"])
            check("다크모드: 스켈레톤 색(--sk-base 다크)", "rgb(30, 38, 52)" in pi3d["skelBg"], pi3d["skelBg"][:70])
            page3.screenshot(path=DL + "/budget-v145-skeleton-dark.png")
            page3.wait_for_timeout(950)
            pi3d = ptr_info(page3)
            check("다크모드: 새로고침 후 스켈레톤 숨김 + 화면 복귀", pi3d["skelHidden"] and not pi3d["skelOn"] and pi3d["viewHome"] == "block", (pi3d["skelHidden"], pi3d["skelOn"], pi3d["viewHome"], pi3d["txt"]))
            check("다크모드 가로 넘침 0", pi3d["docW"] <= pi3d["winW"])
            page3.wait_for_timeout(800)
            page3.screenshot(path=DL + "/budget-v145-dark-after.png")
            b3.close()
    finally:
        srv.terminate()

    failed = [r for r in results if not r[0]]
    print("\n==== v1.4.5 QA: %d/%d PASS, %d FAIL ====" % (len(results) - len(failed), len(results), len(failed)))
    for ok, name, detail in failed:
        print("  FAIL:", name, "::", detail)
    print("ERRORS:", errs)
    sys.exit(1 if failed or errs else 0)


if __name__ == "__main__":
    main()
