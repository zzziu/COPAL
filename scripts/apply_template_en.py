"""번역 결과를 스토리 템플릿 YAML 에 description_en / 단계 description_en 으로 넣는다.

  ./env/bin/python scripts/apply_template_en.py OUTDIR [--dry-run]

OUTDIR 에는 out_*.json 이 있어야 한다. 각 항목은
  {"id": "OMI_03", "description_en": "...", "steps_en": ["...", ...]}

YAML 은 줄 단위로 고친다(ruamel 없이 주석·따옴표·들여쓰기를 보존하기 위해서다).
  - 최상위 `description:` 블록 바로 뒤에 `description_en: |` 블록을 넣는다.
  - workflow 의 각 단계 `description:` 줄 바로 뒤에 같은 들여쓰기로 `description_en:` 줄을 넣는다.
이미 있으면 건너뛴다(여러 번 돌려도 같은 결과).
"""
import argparse
import json
import re
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]


def q(text: str) -> str:
    """YAML 큰따옴표 스칼라 한 줄."""
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ").strip() + '"'


def apply_one(path: Path, desc_en: str, steps_en: list[str], dry: bool) -> tuple[bool, str]:
    lines = path.read_text().splitlines(keepends=True)
    data = yaml.safe_load(path.read_text())
    want_steps = [s for s in data.get("workflow", []) if s.get("description")]
    if len(steps_en) != len(want_steps):
        return False, f"단계 수 불일치: 번역 {len(steps_en)} vs 파일 {len(want_steps)}"

    out, i, used_steps, did_desc = [], 0, 0, False
    in_top_desc = False
    while i < len(lines):
        line = lines[i]
        stripped = line.rstrip("\n")

        # 최상위 description — 한 줄 형식("description: 내용")
        if not did_desc and re.match(r"^description:\s*(?![|>]\s*$)\S", stripped):
            out.append(line)
            i += 1
            if "description_en:" not in "".join(lines):
                out.append(f"description_en: {q(desc_en)}\n")
            did_desc = True
            continue

        # 최상위 description — 블록 형식("description: |")
        if not did_desc and re.match(r"^description:\s*[|>]?\s*$", stripped):
            in_top_desc = True
            out.append(line)
            i += 1
            while i < len(lines) and (lines[i].startswith("  ") or not lines[i].strip()):
                if lines[i].strip() == "" and i + 1 < len(lines) and not lines[i + 1].startswith("  "):
                    break
                out.append(lines[i])
                i += 1
            if "description_en:" not in "".join(lines):
                out.append(f"\ndescription_en: {q(desc_en)}\n")
            did_desc = True
            in_top_desc = False
            continue

        # workflow 단계의 description
        m = re.match(r"^(\s+)description:\s*(.+?)\s*$", stripped)
        if m and not in_top_desc and used_steps < len(steps_en):
            indent = m.group(1)
            out.append(line)
            nxt = lines[i + 1] if i + 1 < len(lines) else ""
            if "description_en:" not in nxt:
                out.append(f"{indent}description_en: {q(steps_en[used_steps])}\n")
            used_steps += 1
            i += 1
            continue

        out.append(line)
        i += 1

    if not did_desc:
        return False, "최상위 description 블록을 찾지 못함"
    if used_steps != len(steps_en):
        return False, f"단계 {used_steps}/{len(steps_en)} 만 처리"

    text = "".join(out)
    try:
        check = yaml.safe_load(text)
    except yaml.YAMLError as e:
        return False, f"YAML 깨짐: {e}"
    if check.get("id") != data.get("id") or len(check.get("workflow", [])) != len(data.get("workflow", [])):
        return False, "구조가 바뀌었다"
    if not dry:
        path.write_text(text)
    return True, f"description_en + 단계 {used_steps}개"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("outdir")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    items = []
    for p in sorted(Path(a.outdir).glob("out_*.json")):
        items += json.loads(p.read_text())
    byid = {x["id"]: x for x in items}
    print(f"번역 {len(byid)}개 템플릿")

    ok = fail = 0
    for path in sorted(ROOT.glob("stories/templates/*/*.yaml")):
        tid = yaml.safe_load(path.read_text())["id"]
        t = byid.get(tid)
        if not t:
            print(f"  ✗ {tid}: 번역 없음")
            fail += 1
            continue
        good, msg = apply_one(path, t["description_en"], t["steps_en"], a.dry_run)
        print(f"  {'✓' if good else '✗'} {tid}: {msg}")
        ok += good
        fail += not good
    print(f"\n성공 {ok} / 실패 {fail}" + ("  (dry-run — 파일은 그대로)" if a.dry_run else ""))
    sys.exit(1 if fail else 0)


if __name__ == "__main__":
    main()
