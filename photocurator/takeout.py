"""Google Takeout 폴더 구조 해석: 미디어 파일과 메타데이터 JSON(sidecar) 매칭."""
import json
import re
from pathlib import Path

PHOTO_EXT = {".jpg", ".jpeg", ".png", ".heic", ".heif", ".webp", ".gif", ".bmp", ".tif", ".tiff", ".dng"}
VIDEO_EXT = {".mp4", ".mov", ".m4v", ".3gp", ".avi", ".mkv", ".webm", ".mts"}
MEDIA_EXT = PHOTO_EXT | VIDEO_EXT

SIDECAR_SUFFIX = ".supplemental-metadata"
EDITED_SUFFIXES = ("-edited", "-수정됨", "-편집됨")
_COUNTER_KEY = re.compile(r"^(.*)\((\d+)\)$")
_COUNTER_MEDIA = re.compile(r"^(.*)\((\d+)\)(\.[^.]+)$")
_YEAR_FOLDER = re.compile(r"^(Photos from \d{4}|\d{4}년의 사진)$")


def is_year_folder(folder: str) -> bool:
    return bool(_YEAR_FOLDER.match(folder))


class SidecarIndex:
    """한 폴더 안의 JSON 파일들을 미디어 파일명으로 찾을 수 있게 한다.

    Takeout은 JSON 이름을 `<미디어명>.supplemental-metadata.json` 으로 만들되
    길이 제한으로 잘라내고, 같은 이름이 여럿이면 `(n)` 을 JSON 쪽에는 맨 끝에,
    미디어 쪽에는 확장자 앞에 붙인다. 구형 내보내기는 `<미디어명>.json` 이다.
    """

    def __init__(self, json_paths):
        self.entries = []  # (key, counter, path)
        for p in json_paths:
            key = p.name[: -len(".json")]
            m = _COUNTER_KEY.match(key)
            if m:
                self.entries.append((m.group(1), int(m.group(2)), p))
            # 원래 파일명에 (n)이 들어 있던 경우를 위해 원형도 등록
            self.entries.append((key, None, p))

    def _lookup(self, media_name: str, counter):
        full = media_name + SIDECAR_SUFFIX
        best = None
        for key, n, path in self.entries:
            if n != counter or not full.startswith(key):
                continue
            if len(key) >= len(media_name) or len(key) >= 40:
                if best is None or len(key) > len(best[0]):
                    best = (key, path)
        return best[1] if best else None

    def find(self, media_name: str):
        names = [media_name]
        stem, dot, ext = media_name.rpartition(".")
        for suf in EDITED_SUFFIXES:
            if stem.endswith(suf):
                names.append(stem[: -len(suf)] + dot + ext)
        for name in names:
            hit = self._lookup(name, None)
            if hit:
                return hit
            m = _COUNTER_MEDIA.match(name)
            if m:
                hit = self._lookup(m.group(1) + m.group(3), int(m.group(2)))
                if hit:
                    return hit
        return None


def read_sidecar(path: Path):
    """sidecar JSON에서 필요한 필드만 뽑는다. 사진 메타데이터가 아니면 None."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or "photoTakenTime" not in data:
        return None
    out = {"url": data.get("url") or None, "taken_ts": None, "lat": None, "lon": None}
    try:
        out["taken_ts"] = int(data["photoTakenTime"]["timestamp"])
    except (KeyError, TypeError, ValueError):
        pass
    for field in ("geoData", "geoDataExif"):
        geo = data.get(field) or {}
        lat, lon = geo.get("latitude"), geo.get("longitude")
        if lat or lon:
            out["lat"], out["lon"] = lat, lon
            break
    return out


def is_trashed(sidecar: Path) -> bool:
    try:
        data = json.loads(sidecar.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(data, dict) and data.get("trashed") is True


def scan(root: Path, include=None):
    """root 아래의 모든 미디어 파일을 (미디어 경로, sidecar 경로 또는 None)로 돌려준다.

    include를 주면 root 바로 아래의 그 이름 폴더들만 훑는다(root에 대상이 아닌 폴더가 섞여 있을 때).

    이미 휴지통에 있는 항목은 뺀다. 넣어 두면 휴지통의 사본이 best로 뽑혀
    살아 있는 사본이 삭제 후보가 될 수 있다.
    """
    tops = [root] if include is None else [root / name for name in include]
    dirs = sorted(p for top in tops for p in top.rglob("*") if p.is_dir()) + tops
    for dirpath in dirs:
        files = [p for p in dirpath.iterdir() if p.is_file()]
        media = [p for p in files if p.suffix.lower() in MEDIA_EXT]
        if not media:
            continue
        index = SidecarIndex([p for p in files if p.suffix.lower() == ".json"])
        found = {p: index.find(p.name) for p in media}
        # 라이브 포토의 동영상 등: sidecar가 없으면 같은 이름의 사진 것을 빌린다
        by_stem = {p.stem: s for p, s in found.items() if s and p.suffix.lower() in PHOTO_EXT}
        trashed = {s: is_trashed(s) for s in set(found.values()) | set(by_stem.values()) if s}
        for p in media:
            sidecar = found[p] or by_stem.get(p.stem)
            if not (sidecar and trashed[sidecar]):
                yield p, sidecar
