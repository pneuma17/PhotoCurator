"""검토 페이지에서 내보낸 삭제 목록(decisions.json)의 사진을 Google Photos 휴지통으로 보낸다.

Google Photos에는 삭제 API가 없어서, 사용자가 직접 로그인한 브라우저를 조종해
사진 페이지를 하나씩 열고 삭제 단축키(#)를 누른다. 휴지통의 사진은 30일간 복구할 수 있다.
"""
import json
import re
import subprocess
import time
import urllib.request
from pathlib import Path

BROWSERS = [
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
]
CONFIRM = re.compile(r"휴지통으로 이동|Move to trash|Move to bin")
TRASHED = re.compile(r"후 완전히 삭제됩니다|will be permanently deleted")
ONLY_THIS = re.compile(r"현재 사진만|This photo only|Current photo only")
DONE = ("deleted", "already-trashed", "already-gone")
_COUNTER = re.compile(r"\(\d+\)(?=\.[^.]+$)")
_EDITED = re.compile(r"-(edited|수정됨|편집됨)(?=\.[^.]+$)")
MAX_CONSECUTIVE_FAILURES = 3


class NotLoggedIn(Exception):
    pass


def find_browser() -> str:
    for p in BROWSERS + [str(Path.home() / r"AppData\Local\Google\Chrome\Application\chrome.exe")]:
        if Path(p).exists():
            return p
    raise SystemExit("Chrome 또는 Edge를 찾지 못했습니다. --browser 로 실행 파일 경로를 지정하세요.")


def launch_browser(exe: str, profile: Path, port: int, start_url: str, extra_args=()):
    """자동화 전용 프로필로 브라우저를 띄운다. 평소 쓰는 프로필과 로그인 정보는 건드리지 않는다."""
    profile.mkdir(parents=True, exist_ok=True)
    proc = subprocess.Popen([exe, f"--remote-debugging-port={port}", f"--user-data-dir={profile}",
                             "--no-first-run", "--no-default-browser-check", *extra_args, start_url])
    for _ in range(40):
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=1)
            return proc
        except OSError:
            time.sleep(0.5)
    raise SystemExit("브라우저 디버깅 포트에 연결하지 못했습니다.")


def display_name(name: str) -> str:
    """Takeout이 붙인 (1), -edited 를 떼어 Google Photos에 보이는 원래 파일명으로 되돌린다."""
    return _EDITED.sub("", _COUNTER.sub("", name))


def _visible(locator, timeout_ms: int) -> bool:
    try:
        locator.wait_for(state="visible", timeout=timeout_ms)
        return True
    except Exception:
        return False


def _in_trash(page, timeout_ms: int) -> bool:
    """휴지통에 있는 사진을 열면 'N일 후 완전히 삭제됩니다' 안내가 보인다."""
    return _visible(page.get_by_text(TRASHED).first, timeout_ms)


def _redirected(page, item) -> bool:
    """연사 묶음에서 이미 지운 사진의 주소를 열면 묶음의 남은 사진으로 넘어간다."""
    return "/photo/" in page.url and item["url"].rsplit("/", 1)[1] not in page.url


def process_one(page, item, dry_run: bool, verify_name: bool) -> str:
    """사진 한 장을 열어 (확인 후) 휴지통으로 보낸다. 결과 상태 문자열을 돌려준다."""
    page.goto(item["url"], wait_until="domcontentloaded", timeout=30000)
    if "accounts.google.com" in page.url:
        raise NotLoggedIn()
    page.wait_for_timeout(1500)
    if _in_trash(page, 1000):
        return "already-trashed"
    if _redirected(page, item):
        return "already-gone"
    if verify_name:
        # 열린 사진이 목록의 사진과 같은지 정보 패널의 파일명으로 확인한다
        # 실제 이름에 (0) 같은 번호가 들어 있는 사진도 있어, 목록의 이름 그대로도 함께 찾는다
        target = page.get_by_text(item["name"], exact=True).or_(page.get_by_text(display_name(item["name"]))).first
        if not _visible(target, 1500):
            page.keyboard.press("i")
            if not _visible(target, 4000):
                return "already-gone" if _redirected(page, item) else "skipped:name-not-found"
    if dry_run:
        return "ok:dry-run"
    page.keyboard.press("#")
    # 확인 버튼은 대화상자 안에서만 찾는다. 툴바의 휴지통 아이콘도 이름이 "휴지통으로 이동"이라
    # 페이지 전체에서 찾으면 아이콘을 누르고 삭제된 것으로 착각한다.
    dialog = page.locator("[role=dialog], [role=alertdialog]").locator("visible=true")
    # 연사(버스트) 사진은 대화상자 대신 "사진 총 N장 / 현재 사진만 해당" 메뉴가 뜬다. 항상 현재 사진만 고른다.
    only_this = page.get_by_role("menuitem", name=ONLY_THIS).first
    if not _visible(dialog.first.or_(only_this).first, 5000):
        return "failed:no-confirm-dialog"
    if only_this.is_visible():
        only_this.click()
        if not _visible(dialog.first, 2500):
            dialog = None       # 메뉴 선택만으로 삭제되는 경우. 아래에서 휴지통 상태로 확인한다
    if dialog is not None:
        button = dialog.get_by_role("button", name=CONFIRM).first
        if not _visible(button, 2000):
            page.keyboard.press("Escape")
            return "failed:unexpected-dialog"
        button.click()
        try:
            button.wait_for(state="hidden", timeout=8000)
        except Exception:
            return "failed:dialog-not-closed"
    else:
        page.wait_for_timeout(1500)
    # 버튼을 눌렀다고 믿지 않고, 사진을 다시 열어 휴지통 상태인지 확인한다
    # 삭제 직후에는 아직 반영되지 않은 화면이 열릴 수 있어 몇 번 다시 연다
    for wait_ms in (0, 2000, 5000):
        page.wait_for_timeout(wait_ms)
        page.goto(item["url"], wait_until="domcontentloaded", timeout=30000)
        if _in_trash(page, 6000) or _redirected(page, item):
            return "deleted"
    return "failed:not-in-trash"


def load_pending(decisions: Path, log: Path):
    items = [it for it in json.loads(decisions.read_text(encoding="utf-8")) if it.get("url")]
    done = set()
    if log.exists():
        for line in log.read_text(encoding="utf-8").splitlines():
            rec = json.loads(line)
            if rec["status"] in DONE:
                done.add(rec["url"])
    return [it for it in items if it["url"] not in done], len(items)


def run_items(page, items, log: Path, dry_run: bool, verify_name: bool, delay: float = 1.0):
    """items를 차례로 처리하고 결과를 log에 한 줄씩 남긴다. 상태별 개수를 돌려준다."""
    counts, streak = {}, 0
    with log.open("a", encoding="utf-8") as f:
        for n, item in enumerate(items, 1):
            try:
                status = process_one(page, item, dry_run, verify_name)
            except NotLoggedIn:
                print("로그인되어 있지 않습니다. 브라우저에서 로그인한 뒤 다시 실행하세요.")
                break
            except Exception as e:
                status = f"failed:{type(e).__name__}"
            counts[status] = counts.get(status, 0) + 1
            print(f"  [{n}/{len(items)}] {item['name']}: {status}", flush=True)
            if not dry_run:
                f.write(json.dumps({"url": item["url"], "name": item["name"], "status": status,
                                    "time": time.strftime("%Y-%m-%d %H:%M:%S")}, ensure_ascii=False) + "\n")
                f.flush()
            streak = 0 if status in DONE + ("ok:dry-run",) else streak + 1
            if streak >= MAX_CONSECUTIVE_FAILURES:
                print(f"연속 {streak}번 실패해 중단합니다. Google Photos 화면이 바뀌었을 수 있습니다.")
                break
            time.sleep(delay)
    return counts


def run(decisions: Path, data_dir: Path, limit, dry_run: bool, verify_name: bool, browser, port: int):
    from playwright.sync_api import sync_playwright

    log = data_dir / "delete_log.jsonl"
    pending, total = load_pending(decisions, log)
    print(f"삭제 목록 {total}장 중 이미 처리 {total - len(pending)}장, 남은 것 {len(pending)}장")
    if limit:
        pending = pending[:limit]
    if not pending:
        return

    launch_browser(browser or find_browser(), data_dir / "browser-profile", port, "https://photos.google.com/")
    print("\n열린 브라우저에서 사진을 정리할 Google 계정으로 로그인하세요.")
    input("Google Photos 화면이 보이면 여기서 Enter 를 누르세요... ")
    if dry_run:
        print(f"\n[연습 모드] {len(pending)}장을 열어 확인만 하고 삭제하지 않습니다.")
    else:
        print(f"\n{len(pending)}장을 휴지통으로 보냅니다. (30일 안에 휴지통에서 복구 가능)")
        if input("계속하려면 '삭제' 라고 입력하세요: ").strip() != "삭제":
            print("취소했습니다.")
            return

    with sync_playwright() as pw:
        chrome = pw.chromium.connect_over_cdp(f"http://127.0.0.1:{port}")
        page = chrome.contexts[0].new_page()
        counts = run_items(page, pending, log, dry_run, verify_name)
        page.close()
    print("\n결과: " + ", ".join(f"{k} {v}장" for k, v in counts.items()))
    if not dry_run:
        print(f"기록: {log}")
