"""한 줄 가계부 v1.5.3 — 요일·날짜 인식과 금액·항목 어순 검증 (iPhone 390×844).

사용자 신고 2건의 회귀 방지:
  1) '일요일 2천 노래방'          — 수정 전: 항목 '일요일'(기타) · '노래방'이 사라짐 · 날짜 없음
  2) '저번주 일요일 노래방 2천'   — 수정 전: 항목 '저번주 일요일 노래방' · 날짜 없음
기준: 한 주는 월요일~일요일(한국 표준).
  · 접두사 없는 '일요일' → 가장 최근에 지난 일요일(오늘이 일요일이면 오늘)
  · '저번주'/'지난주' → 지난주 그 요일, '지지난주' → 그 전 주 그 요일
  · '이번주 X'가 아직 안 온 요일이면 지난주 같은 요일로 당김(미래 날짜를 만들지 않음)
  · '일욜'·'월요' 같은 줄임말과 '이번주' 단독은 날짜로 보지 않음
  · '12월 20일 일요일'·'어제 일요일'처럼 다른 날짜 옆에 붙은 요일은 덧붙임으로 보고 버림
  · 요일이 금액 앞/중간/뒤 어디에 와도 금액 2,000원 · 항목 '노래방' · 분류 여가(fun)
기존 기능 회귀: 어제·그제·12/14·12.14·1.25(금액)·커피5000·GS25 4천5백·빌림·외상·할부.
정적 서버 + mock localStorage만 쓰고 Supabase는 건드리지 않는다.
"""
import json
import os
import subprocess
import sys
import time
import urllib.request
from datetime import date, timedelta
from zoneinfo import ZoneInfo

os.environ["LD_LIBRARY_PATH"] = "/workspace/.libs/sysroot/usr/lib/x86_64-linux-gnu:" + os.environ.get("LD_LIBRARY_PATH", "")
from playwright.sync_api import sync_playwright

PORT = 8903
ROOT = "/workspace/work/one-line-budget-site"
UA = ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 "
      "(KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1")

WD = {"월": 0, "화": 1, "수": 2, "목": 3, "금": 4, "토": 5, "일": 6}
CAT_LABEL = {"fun": "여가", "food": "식비", "transport": "교통", "shop": "쇼핑", "life": "생활", "etc": "기타"}


def day_label(iso, today):
    if iso == today.isoformat():
        return "오늘"
    if iso == (today - timedelta(days=1)).isoformat():
        return "어제"
    y, m, d = (int(x) for x in iso.split("-"))
    if y == today.year:
        return "%d월 %d일" % (m, d)
    return "%d. %d. %d." % (y, m, d)


def recent(today, w):
    back = (today.weekday() - WD[w]) % 7
    return (today - timedelta(days=back)).isoformat()


def week(today, k, w):
    """k: 0 이번주, -1 지난주, -2 지지난주 (월~일 기준). 미래면 7일 당김."""
    d = today + timedelta(days=k * 7 + (WD[w] - today.weekday()))
    if d > today:
        d -= timedelta(days=7)
    return d.isoformat()


def on_day(t, d):
    """'N일' — 이번 달 그 날. 오늘보다 뒤 숫자면 지난달 (앱의 dateThisMonthOn과 같음)."""
    y, m = t.year, t.month
    if d > t.day:
        m -= 1
        if m < 1:
            m, y = 12, y - 1
    return "%04d-%02d-%02d" % (y, m, d)


def this_year_on(today, m, d):
    iso = "%04d-%02d-%02d" % (today.year, m, d)
    if iso > today.isoformat():
        iso = "%04d-%02d-%02d" % (today.year - 1, m, d)
    return iso


# (입력, 기대) — 기대: name, amount, cat id, iso(함수로 계산), save(=실제 기록까지 확인)
CASES = [
    # ── 신고된 두 입력과 여러 어순 ──
    ("일요일 2천 노래방", dict(name="노래방", amount=2000, cat="fun", iso=lambda t: recent(t, "일"), save=True)),
    ("저번주 일요일 노래방 2천", dict(name="노래방", amount=2000, cat="fun", iso=lambda t: week(t, -1, "일"), save=True)),
    ("지난주 일요일 2천 노래방", dict(name="노래방", amount=2000, cat="fun", iso=lambda t: week(t, -1, "일"), save=True)),
    ("2천 노래방 일요일", dict(name="노래방", amount=2000, cat="fun", iso=lambda t: recent(t, "일"), save=True)),
    ("노래방 2천 저번주 일요일", dict(name="노래방", amount=2000, cat="fun", iso=lambda t: week(t, -1, "일"), save=True)),
    ("일요일 2천원 노래방", dict(name="노래방", amount=2000, cat="fun", iso=lambda t: recent(t, "일"))),
    ("일요일에 노래방 2천", dict(name="노래방", amount=2000, cat="fun", iso=lambda t: recent(t, "일"))),
    ("저번주일요일 노래방 2천", dict(name="노래방", amount=2000, cat="fun", iso=lambda t: week(t, -1, "일"))),
    ("저번 주 일요일 노래방 2천", dict(name="노래방", amount=2000, cat="fun", iso=lambda t: week(t, -1, "일"))),
    ("지지난주 일요일 노래방 2천", dict(name="노래방", amount=2000, cat="fun", iso=lambda t: week(t, -2, "일"))),
    # ── 이번주/지난주 여러 요일 ──
    ("이번주 월요일 커피 4500", dict(name="커피", amount=4500, cat="food", iso=lambda t: week(t, 0, "월"), save=True)),
    ("지난주 금요일 치킨 2만", dict(name="치킨", amount=20000, cat="food", iso=lambda t: week(t, -1, "금"), save=True)),
    ("저번주 수요일 피시방 1만", dict(name="피시방", amount=10000, cat="fun", iso=lambda t: week(t, -1, "수"))),
    ("이번주 일요일 노래방 2천", dict(name="노래방", amount=2000, cat="fun", iso=lambda t: week(t, 0, "일"))),  # 안 온 요일은 당김
    ("토요일 치킨 2만", dict(name="치킨", amount=20000, cat="food", iso=lambda t: recent(t, "토"), save=True)),
    ("일요일 택시 5천", dict(name="택시", amount=5000, cat="transport", iso=lambda t: recent(t, "일"))),
    # ── 다른 날짜 옆에 붙은 요일은 덧붙임 ──
    ("12월 20일 일요일 노래방 2천", dict(name="노래방", amount=2000, cat="fun", iso=lambda t: this_year_on(t, 12, 20))),
    ("어제 일요일 노래방 2천", dict(name="노래방", amount=2000, cat="fun", iso=lambda t: (t - timedelta(days=1)).isoformat())),
    # ── 기존 날짜·금액 회귀 ──
    ("어제 치킨 2만", dict(name="치킨", amount=20000, cat="food", iso=lambda t: (t - timedelta(days=1)).isoformat(), save=True)),
    ("그제 카페 4500", dict(name="카페", amount=4500, cat="food", iso=lambda t: (t - timedelta(days=2)).isoformat())),
    ("14일 다이소 5천", dict(name="다이소", amount=5000, cat="shop", iso=lambda t: on_day(t, 14))),
    ("12/14 GS25 4천5백", dict(name="GS25", amount=4500, cat="etc", iso=lambda t: this_year_on(t, 12, 14))),
    ("12.14 커피 5천", dict(name="커피", amount=5000, cat="food", iso=lambda t: this_year_on(t, 12, 14))),
    ("커피5000", dict(name="커피", amount=5000, cat="food", iso=None)),
    ("GS25 4천5백", dict(name="GS25", amount=4500, cat="etc", iso=None)),
    ("1.25", dict(name="지출", amount=12500, cat="etc", iso=None)),
]

# 날짜로 보면 안 되는 입력 (📅 없어야 함)
NOT_DATE = [
    ("일욜 2천 노래방", "일욜"),
    ("월요 커피 3천", "월요"),
    ("이번주 커피 4500", "이번주"),
    ("2천 노래방", "노래방"),
    ("노트북 120만 6개월", "노트북"),
]

# 미리보기만 보는 기존 기능 (빌림·외상)
PV_ONLY = [
    ("어제 손기택 2만 빌림", ["📅 어제", "빌린 돈 등록", "손기택"]),
    ("일요일 편의점 5천 외상", ["📅", "🧾 외상", "편의점", "-5,000원"]),
    ("어제 노트북 120만 6개월", ["📅 어제", "6개월 할부", "노트북"]),
]


def seed(today):
    return {
        "acct:acc-kb": json.dumps({"id": "acc-kb", "name": "국민은행", "alias": "국민", "kind": "bank",
                                   "opening": 900000, "color": "#2461E7"}, ensure_ascii=False),
        "budget:" + today.strftime("%Y-%m"): "500000",
        "meta.startedAt": today.strftime("%Y-%m-01"),
    }


def main():
    srv = subprocess.Popen([sys.executable, "-m", "http.server", str(PORT), "--bind", "127.0.0.1"],
                           cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(1.2)
    errs, supabase = [], []
    fails, checks = [], []
    url = "http://127.0.0.1:%d/index.html" % PORT

    def check(name, ok, detail=""):
        checks.append(name)
        if not ok:
            fails.append("%s -> %s" % (name, detail))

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
            today_s = page.evaluate("""() => { const d = new Date(), p = n => String(n).padStart(2, '0');
                return d.getFullYear() + '-' + p(d.getMonth() + 1) + '-' + p(d.getDate()); }""")
            today = date.fromisoformat(today_s)
            page.evaluate("""(d) => { localStorage.clear();
                Object.keys(d).forEach(k => localStorage.setItem(k, d[k])); }""", seed(today))
            page.reload(wait_until="load")
            page.wait_for_timeout(800)

            ver = page.evaluate("""() => { const el = document.querySelector('#aboutVer'); return el ? el.textContent : ''; }""")
            if ver.strip() in ('', '-'):
                page.click("#menuBtn"); page.wait_for_timeout(430)
                page.click('[data-dw-sheet="about"]'); page.wait_for_timeout(520)
                ver = (page.text_content("#aboutVer") or "").strip()
                page.evaluate("""() => { document.querySelectorAll('#overlay .sheet').forEach(s => { if (!s.hidden) s.querySelector('.sheet-x').click(); }); }""")
                page.wait_for_timeout(260)
                page.keyboard.press("Escape"); page.wait_for_timeout(260)
            check("버전 v1.5.3", ver == "v1.5.3", ver)

            def pv_of(text):
                page.fill("#entryInput", text)
                page.wait_for_timeout(260)
                return page.evaluate("""() => ({
                    pv: document.querySelector('#preview').innerText.replace(/\\s+/g, ' ').trim(),
                    btn: document.querySelector('#submitBtn').disabled ? 'disabled'
                         : document.querySelector('#submitBtn').innerText.trim(),
                    dateOn: document.querySelector('#dateBtn').classList.contains('on')
                })""")

            def txs():
                return page.evaluate("""() => { const o = {};
                    for (let i = 0; i < localStorage.length; i++) {
                        const k = localStorage.key(i);
                        if (k.indexOf('tx:') === 0) o[k] = JSON.parse(localStorage.getItem(k));
                    } return o; }""")

            print("today:", today_s, ["월", "화", "수", "목", "금", "토", "일"][today.weekday()], "요일")
            # ── 1) 미리보기 ──
            for q, exp in CASES:
                snap = pv_of(q)
                pv = snap["pv"]
                want_tail = "%s · %s · -%s원" % (CAT_LABEL[exp["cat"]], exp["name"], format(exp["amount"], ","))
                check("미리보기 %r: 분류·항목·금액" % q, want_tail in pv and snap["btn"] != "disabled", pv)
                iso = exp["iso"](today) if exp["iso"] else None
                if iso:
                    lab = day_label(iso, today)
                    if lab == "오늘":
                        check("미리보기 %r: 오늘은 날짜 배지 없음" % q, "📅" not in pv, pv)
                    else:
                        check("미리보기 %r: 날짜 배지 📅 %s" % (q, lab), ("📅 " + lab) in pv, pv)
                    check("미리보기 %r: 달력 버튼 켜짐" % q, snap["dateOn"], snap["dateOn"])
                else:
                    check("미리보기 %r: 날짜 아님(📅 없음)" % q, "📅" not in pv and not snap["dateOn"], pv)

            for q, word in NOT_DATE:
                snap = pv_of(q)
                check("날짜 오인 없음 %r" % q, "📅" not in snap["pv"] and not snap["dateOn"] and word in snap["pv"], snap["pv"])

            for q, wants in PV_ONLY:
                snap = pv_of(q)
                for w in wants:
                    check("기존 기능 미리보기 %r: %s" % (q, w), w in snap["pv"], snap["pv"])

            # ── 2) 실제 기록(저장) 확인 ──
            for q, exp in CASES:
                if not exp.get("save"):
                    continue
                before = set(txs().keys())
                page.fill("#entryInput", q)
                page.wait_for_timeout(280)
                page.click("#submitBtn", timeout=4000)
                page.wait_for_timeout(600)
                after = txs()
                new = [after[k] for k in after if k not in before]
                ok = len(new) == 1
                if ok:
                    tx = new[0]
                    iso = exp["iso"](today)
                    ok = (tx.get("name") == exp["name"] and tx.get("amount") == exp["amount"]
                          and tx.get("type") == "out" and tx.get("cat") == exp["cat"] and tx.get("date") == iso)
                    detail = (tx.get("name"), tx.get("amount"), tx.get("type"), tx.get("cat"), tx.get("date"))
                else:
                    detail = len(new)
                check("저장 %r: %s %d원 %s %s" % (q, exp["name"], exp["amount"], exp["cat"], exp["iso"](today)), ok, detail)

            # 가로 넘침 0 (390 화면)
            page.fill("#entryInput", "저번주 일요일 노래방 2천")
            page.wait_for_timeout(300)
            ov = page.evaluate("() => document.documentElement.scrollWidth - document.documentElement.clientWidth")
            check("가로 넘침 0", ov <= 0, ov)
            b.close()
    finally:
        srv.terminate()

    check("콘솔·페이지 에러 0", not errs, errs)
    check("Supabase 요청 0", not supabase, supabase)
    print("checks: %d, fails: %d" % (len(checks), len(fails)))
    for f in fails:
        print("  FAIL", f)
    print("VERDICT:", "OK" if not fails else "FAIL")
    sys.exit(0 if not fails else 1)


if __name__ == "__main__":
    main()
