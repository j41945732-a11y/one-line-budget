"""내역 수정 창 가로 흔들림 방지 검증 (iPhone 390×844).

실제 Supabase 보관함(vault_key)은 절대 건드리지 않는다.
정적 서버 + mock localStorage만 쓰고, vaultKey를 심지 않으므로 서버 요청 자체가 없다.

검증:
  1) 홈·분석·내역·자산 탭에서 문서/바디 가로 넘침이 없다.
  2) 빠른 입력 '치킨 1.25' 소수점 금액(12,500원) 기록이 그대로 동작한다(회귀).
  3) 내역 수정 창을 연 상태에서
     - documentElement.scrollWidth <= innerWidth, body/overlay/sheet scrollWidth <= clientWidth
     - 수정 창 안 어떤 요소도 시트 좌우 경계를 넘지 않는다(자산 칩 줄은 줄바꿈)
     - 가로 스크롤 시도(scrollLeft/scrollTo)를 해도 아무것도 움직이지 않는다
     - 세로 스크롤은 된다
     - touch-action: 수정 창은 pan-y, 전역 더블탭 확대 방지는 manipulation 유지
     - overscroll-behavior-x: 없음(none)으로 잠금
  4) 수정 창에서 금액을 바꿔 저장하면 금액·이름·날짜가 그대로 저장된다(회귀).
  5) 자산 탭의 계좌별 잔액/빚 칸, 자산 내역 시트도 가로 넘침이 없다.
  6) 콘솔 에러 0건. 스크린샷 downloads/budget-edit-fixed.png 저장.
"""
import json
import os
import subprocess
import sys
import time
import urllib.request
from datetime import date as _date

os.environ["LD_LIBRARY_PATH"] = "/workspace/work/libs/sysroot/usr/lib/x86_64-linux-gnu:" + os.environ.get("LD_LIBRARY_PATH", "")

from playwright.sync_api import sync_playwright

PORT = 8865
ROOT = "/workspace/work/one-line-budget-site"
SHOT = "/workspace/downloads/budget-edit-fixed.png"
UA = ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 "
      "(KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1")


def seed():
    data = {
        "acct:a-toss": {"id": "a-toss", "name": "토스뱅크", "alias": "토스", "kind": "bank", "color": "#2461E7", "opening": 450},
        "acct:a-kakao": {"id": "a-kakao", "name": "카카오뱅크", "alias": "카뱅", "kind": "bank", "color": "#f5ec00", "opening": 0},
        "acct:a-nh": {"id": "a-nh", "name": "농협", "alias": "농협", "kind": "bank", "color": "#4e7a27", "opening": 0},
        "acct:a-kb": {"id": "a-kb", "name": "국민은행", "alias": "국민", "kind": "bank", "color": "#FA7A22", "opening": 7300},
        "acct:a-ke": {"id": "a-ke", "name": "케이뱅크", "alias": "케뱅", "kind": "bank", "color": "#012f7b", "opening": 92571},
        "acct:a-cash": {"id": "a-cash", "name": "현금", "alias": "현금", "kind": "cash", "color": "#12945F", "opening": 10000},
        "acct:a-inv": {"id": "a-inv", "name": "토스 증권", "alias": "토증", "kind": "invest", "color": "#38BDF8", "opening": 0},
        "tx:t1": {"id": "t1", "name": "투자", "amount": 72521, "type": "out", "cat": "etc",
                  "date": "2026-12-18", "time": "11:28", "created": 1797560919265, "accountId": "a-inv"},
        "tx:t2": {"id": "t2", "name": "치킨", "amount": 20000, "type": "out", "cat": "food",
                  "date": "2026-12-17", "time": "20:30", "created": 1797560919266, "accountId": "a-kb"},
        "tx:t3": {"id": "t3", "name": "알바", "amount": 300000, "type": "in", "cat": "income",
                  "date": "2026-12-16", "time": "09:00", "created": 1797560919267, "accountId": "a-toss"},
        "tx:t4": {"id": "t4", "name": "피시방", "amount": 5000, "type": "out", "cat": "fun",
                  "date": "2026-12-15", "time": "17:26", "created": 1797560919268, "accountId": "a-ke"},
        "budget:2026-12": "400000",
        "loan:ln-1": {"id": "ln-1", "dir": "lend", "name": "김민찬", "amount": 2810000, "memo": "",
                      "date": "2026-12-13", "accountId": "", "settled": False, "created": 1},
        "loan:ln-2": {"id": "ln-2", "dir": "borrow", "name": "최재성", "amount": 12500, "memo": "",
                      "date": "2026-12-16", "accountId": "a-cash", "settled": False, "created": 2},
        "recur:r1": {"id": "r1", "name": "통신비", "amount": 33000, "type": "out", "cat": "life",
                     "day": 25, "created": 3},
        "fav:f1": {"id": "f1", "name": "급식", "amount": 4500, "type": "out", "cat": "food", "created": 4},
        "meta.startedAt": "2026-12-13",
    }
    return {k: (v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)) for k, v in data.items()}


DOC_CHECK = """() => {
  const de = document.documentElement, b = document.body;
  const ov = document.getElementById('overlay');
  const sheet = [...document.querySelectorAll('#overlay .sheet')].find(s => !s.hidden);
  const out = {
    vw: window.innerWidth,
    docSW: de.scrollWidth, docCW: de.clientWidth,
    bodySW: b.scrollWidth, bodyCW: b.clientWidth,
    ovHidden: ov.hidden, ovSW: ov.scrollWidth, ovCW: ov.clientWidth
  };
  if (sheet) {
    const r = sheet.getBoundingClientRect();
    const cs = getComputedStyle(sheet);
    out.sheet = {
      name: sheet.getAttribute('data-sheet'),
      sw: sheet.scrollWidth, cw: sheet.clientWidth,
      sh: sheet.scrollHeight, ch: sheet.clientHeight,
      left: r.left, right: r.right, width: r.width,
      overflowX: cs.overflowX, overflowY: cs.overflowY,
      overscrollX: cs.overscrollBehaviorX, touchAction: cs.touchAction
    };
    /* 시트 안 요소가 시트 좌우 경계를 넘는지 (스크롤 컨테이너도 이제는 없어야 한다) */
    const bad = [];
    sheet.querySelectorAll('*').forEach(el => {
      const b2 = el.getBoundingClientRect();
      if (b2.width === 0 && b2.height === 0) return;
      const cs2 = getComputedStyle(el);
      if (cs2.display === 'none' || cs2.visibility === 'hidden') return;
      if (b2.right - r.right > 0.5 || r.left - b2.left > 0.5 || el.scrollWidth - el.clientWidth > 1) {
        bad.push({tag: el.tagName, id: el.id, cls: String(el.className).slice(0, 50),
                  overRight: +(b2.right - r.right).toFixed(1), overLeft: +(r.left - b2.left).toFixed(1),
                  sw: el.scrollWidth, cw: el.clientWidth});
      }
    });
    out.sheetBad = bad;
  }
  out.htmlOX = getComputedStyle(de).overflowX;
  out.htmlOverscrollX = getComputedStyle(de).overscrollBehaviorX;
  out.bodyOX = getComputedStyle(b).overflowX;
  out.bodyOverscrollX = getComputedStyle(b).overscrollBehaviorX;
  out.htmlTouch = getComputedStyle(de).touchAction;
  out.bodyTouch = getComputedStyle(b).touchAction;
  out.btnTouch = getComputedStyle(document.querySelector('#editSave')).touchAction;
  out.overlayOX = getComputedStyle(ov).overflowX;
  out.overlayOverscroll = getComputedStyle(ov).overscrollBehaviorX;
  return out;
}"""


def main():
    srv = subprocess.Popen([sys.executable, "-m", "http.server", str(PORT), "--bind", "127.0.0.1"],
                           cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(1.2)
    os.makedirs(os.path.dirname(SHOT), exist_ok=True)
    errs, supabase, bad = [], [], []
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
            page.wait_for_timeout(800)

            # 1) 탭별 가로 넘침
            for tab in ("home", "analysis", "list", "fixed"):
                page.click('[data-tab="%s"]' % tab)
                page.wait_for_timeout(450)
                r = page.evaluate(DOC_CHECK)
                if r["docSW"] > r["vw"] or r["bodySW"] > r["bodyCW"]:
                    bad.append("FAIL tab %s: doc/body 가로 넘침 %r" % (tab, r))
                if tab == "fixed":
                    page.screenshot(path="/workspace/downloads/olb-qa-assets-tab.png")

            # 2) 빠른 입력: 소수점 금액 회귀 + 내역 한 건 추가
            page.click('[data-tab="home"]'); page.wait_for_timeout(350)
            page.fill("#entryInput", "치킨 1.25")
            page.wait_for_timeout(300)
            pv = page.evaluate("document.querySelector('#preview').innerText.replace(/\\s+/g, ' ').trim()")
            if "-12,500원" not in pv:
                bad.append("FAIL 소수점 미리보기: %r" % pv)
            before = page.evaluate("""() => Object.keys(localStorage).filter(k => k.indexOf('tx:') === 0)""")
            page.click("#submitBtn", timeout=4000)
            page.wait_for_timeout(650)
            added = page.evaluate("""(before) => { const out = {};
                for (let i = 0; i < localStorage.length; i++) {
                  const k = localStorage.key(i);
                  if (k.indexOf('tx:') === 0 && before.indexOf(k) < 0) out[k] = JSON.parse(localStorage.getItem(k));
                } return out; }""", before)
            if len(added) != 1:
                bad.append("FAIL 빠른 입력 추가 건수: %r" % added)
            else:
                t = list(added.values())[0]
                if not (t["name"] == "치킨" and t["amount"] == 12500):
                    bad.append("FAIL 소수점 저장 값: %r" % t)

            # 3) 내역 수정 창 열기 (내역 탭 첫 tx)
            page.click('[data-tab="list"]'); page.wait_for_timeout(450)
            opened = False
            for i in range(len(page.query_selector_all("#listGroups .row"))):
                page.query_selector_all("#listGroups .row")[i].click()
                page.wait_for_timeout(300)
                name = page.evaluate("""() => { const s = [...document.querySelectorAll('#overlay .sheet')]
                    .find(x => !x.hidden); return s ? s.getAttribute('data-sheet') : null; }""")
                if name == "edit":
                    opened = True
                    break
                page.evaluate("document.querySelectorAll('#overlay .sheet').forEach(s => { if (!s.hidden) s.querySelector('.sheet-x').click(); })")
                page.wait_for_timeout(200)
            if not opened:
                bad.append("FAIL 내역 수정 창을 열지 못함")
            page.wait_for_timeout(350)

            r = page.evaluate(DOC_CHECK)
            if r["docSW"] > r["vw"] or r["bodySW"] > r["bodyCW"]:
                bad.append("FAIL edit 시트 문서 가로 넘침: %r" % r)
            if r.get("ovSW", 0) > r.get("ovCW", 0):
                bad.append("FAIL edit 오버레이 가로 넘침: %r" % r)
            sh = r.get("sheet") or {}
            if sh.get("name") != "edit":
                bad.append("FAIL edit 시트 아님: %r" % sh)
            if sh.get("sw", 999) > sh.get("cw", 0):
                bad.append("FAIL edit 시트 scrollWidth > clientWidth: %r" % sh)
            if sh.get("overflowX") != "hidden":
                bad.append("FAIL edit 시트 overflow-x: %r" % sh.get("overflowX"))
            if sh.get("touchAction") != "pan-y":
                bad.append("FAIL edit 시트 touch-action: %r" % sh.get("touchAction"))
            if sh.get("overscrollX") != "none":
                bad.append("FAIL edit 시트 overscroll-behavior-x: %r" % sh.get("overscrollX"))
            if r.get("sheetBad"):
                bad.append("FAIL edit 시트 안 넘침 요소: %r" % r["sheetBad"][:6])
            if r.get("htmlOX") != "hidden" or r.get("bodyOX") != "hidden":
                bad.append("FAIL html/body overflow-x 잠금: %r %r" % (r.get("htmlOX"), r.get("bodyOX")))
            if r.get("overlayOX") != "hidden":
                bad.append("FAIL overlay overflow-x: %r" % r.get("overlayOX"))
            if r.get("htmlOverscrollX") != "none" or r.get("bodyOverscrollX") != "none":
                bad.append("FAIL html/body overscroll-behavior-x: %r %r" % (r.get("htmlOverscrollX"), r.get("bodyOverscrollX")))
            if "manipulation" not in (r.get("htmlTouch") or "") or r.get("btnTouch") != "manipulation":
                bad.append("FAIL 더블탭 확대 방지 touch-action 유지: html=%r btn=%r" % (r.get("htmlTouch"), r.get("btnTouch")))

            # 자산 칩 줄이 가로 스크롤을 갖지 않는지(줄바꿈)
            chips = page.evaluate("""() => { const el = document.querySelector('#editAccts');
                if (!el || el.offsetParent === null) return null;
                const cs = getComputedStyle(el);
                return {sw: el.scrollWidth, cw: el.clientWidth, ox: cs.overflowX, wrap: cs.flexWrap,
                        n: el.children.length, ol: cs.overscrollBehaviorX}; }""")
            if chips and (chips["sw"] > chips["cw"] + 1 or chips["wrap"] != "wrap" or chips["ox"] == "auto"):
                bad.append("FAIL 자산 칩 줄 가로 스크롤 남음: %r" % chips)

            # 가로 스크롤 시도 → 아무것도 움직이지 않아야 한다
            page.evaluate("""() => {
                const s = [...document.querySelectorAll('#overlay .sheet')].find(x => !x.hidden);
                try { s.scrollLeft = 120; } catch (e) {}
                try { document.getElementById('overlay').scrollLeft = 120; } catch (e) {}
                try { document.documentElement.scrollLeft = 120; } catch (e) {}
                try { document.body.scrollLeft = 120; } catch (e) {}
                try { window.scrollTo(120, 0); } catch (e) {}
            }""")
            page.wait_for_timeout(120)
            moved = page.evaluate("""() => {
                const s = [...document.querySelectorAll('#overlay .sheet')].find(x => !x.hidden);
                return {winX: window.scrollX, de: document.documentElement.scrollLeft, body: document.body.scrollLeft,
                        ov: document.getElementById('overlay').scrollLeft, sheet: s.scrollLeft}; }""")
            if any(v != 0 for v in moved.values()):
                bad.append("FAIL 가로 스크롤 시도 후 움직임: %r" % moved)

            # 세로 스크롤은 되어야 한다
            page.evaluate("""() => { const s = [...document.querySelectorAll('#overlay .sheet')].find(x => !x.hidden); s.scrollTop = 60; }""")
            page.wait_for_timeout(150)
            top = page.evaluate("""() => { const s = [...document.querySelectorAll('#overlay .sheet')].find(x => !x.hidden); return s.scrollTop; }""")
            if top <= 0:
                bad.append("FAIL edit 시트 세로 스크롤 안 됨")
            page.evaluate("""() => { const s = [...document.querySelectorAll('#overlay .sheet')].find(x => !x.hidden); s.scrollTop = 0; }""")
            page.wait_for_timeout(200)

            # 스크린샷 (수정 창 열린 상태) — 토스트가 사라진 뒤, 날짜 칸까지 보이게 살짝 내림
            page.wait_for_function("() => !document.querySelector('#toast').classList.contains('show')", timeout=8000)
            page.evaluate("""() => { const s = [...document.querySelectorAll('#overlay .sheet')].find(x => !x.hidden); s.scrollTop = 60; }""")
            page.wait_for_timeout(250)
            page.screenshot(path=SHOT)
            page.evaluate("""() => { const s = [...document.querySelectorAll('#overlay .sheet')].find(x => !x.hidden); s.scrollTop = 0; }""")
            page.wait_for_timeout(150)

            # 4) 금액 수정 → 저장 회귀
            cur_id = page.evaluate("""() => { const s = [...document.querySelectorAll('#overlay .sheet')].find(x => !x.hidden);
                return document.querySelector('#editName').value; }""")
            page.fill("#editAmount", "12345")
            page.dispatch_event("#editAmount", "input")
            page.wait_for_timeout(120)
            shown = page.input_value("#editAmount")
            if shown != "12,345":
                bad.append("FAIL 금액 입력 포맷: %r" % shown)
            page.click("#editSave")
            page.wait_for_timeout(500)
            saved = page.evaluate("""(name) => { const out = [];
                for (let i = 0; i < localStorage.length; i++) {
                  const k = localStorage.key(i);
                  if (k.indexOf('tx:') === 0) { const t = JSON.parse(localStorage.getItem(k)); if (t.name === name) out.push(t); }
                } return out; }""", cur_id)
            if not saved or not any(t["amount"] == 12345 for t in saved) or len(saved) != 2:
                bad.append("FAIL 수정 저장 금액: %r (%r)" % (saved, cur_id))

            # 수정 창 다시 열어 값 확인
            page.click('[data-tab="list"]'); page.wait_for_timeout(300)
            reopened = False
            for i in range(len(page.query_selector_all("#listGroups .row"))):
                page.query_selector_all("#listGroups .row")[i].click()
                page.wait_for_timeout(250)
                nm = page.evaluate("""() => { const s = [...document.querySelectorAll('#overlay .sheet')]
                    .find(x => !x.hidden); return s ? s.getAttribute('data-sheet') : null; }""")
                if nm == "edit":
                    reopened = True
                    break
                page.evaluate("document.querySelectorAll('#overlay .sheet').forEach(s => { if (!s.hidden) s.querySelector('.sheet-x').click(); })")
                page.wait_for_timeout(150)
            if not reopened:
                bad.append("FAIL 수정 창 재진입 실패")
            else:
                r2 = page.evaluate(DOC_CHECK)
                if r2["docSW"] > r2["vw"] or (r2.get("sheet") or {}).get("sw", 0) > (r2.get("sheet") or {}).get("cw", 0):
                    bad.append("FAIL 재진입 수정 창 가로 넘침: %r" % r2)
                if page.input_value("#editAmount") != "12,345":
                    bad.append("FAIL 재진입 금액 표시: %r" % page.input_value("#editAmount"))
            page.evaluate("document.querySelectorAll('#overlay .sheet').forEach(s => { if (!s.hidden) s.querySelector('.sheet-x').click(); })")
            page.wait_for_timeout(250)

            # 5) 자산 탭: 계좌별 잔액·빚 칸 + 자산 내역 시트
            page.click('[data-tab="fixed"]'); page.wait_for_timeout(500)
            r = page.evaluate(DOC_CHECK)
            if r["docSW"] > r["vw"] or r["bodySW"] > r["bodyCW"]:
                bad.append("FAIL 자산 탭 가로 넘침: %r" % r)
            rows = page.query_selector_all("#acctRows [data-acct-view]")
            if rows:
                rows[0].click()
                page.wait_for_timeout(500)
                r = page.evaluate(DOC_CHECK)
                if r.get("sheetBad") or (r.get("sheet") or {}).get("sw", 0) > (r.get("sheet") or {}).get("cw", 0):
                    bad.append("FAIL 자산 내역 시트 가로 넘침: %r" % r)
                page.evaluate("document.querySelectorAll('#overlay .sheet').forEach(s => { if (!s.hidden) s.querySelector('.sheet-x').click(); })")
                page.wait_for_timeout(200)
            page.click("#loanHomeAll")
            page.wait_for_timeout(500)
            r = page.evaluate(DOC_CHECK)
            if r.get("sheetBad") or (r.get("sheet") or {}).get("sw", 0) > (r.get("sheet") or {}).get("cw", 0):
                bad.append("FAIL 빌린 돈·빌려준 돈 시트 가로 넘침: %r" % r)
            page.evaluate("document.querySelectorAll('#overlay .sheet').forEach(s => { if (!s.hidden) s.querySelector('.sheet-x').click(); })")
            page.wait_for_timeout(150)

            b.close()
    finally:
        srv.terminate()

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
