#!/usr/bin/env python
"""bioconda 주석 데이터(post-link)의 다운로드 주소 순서에서 미러를 맨 앞으로 옮긴다.

bioconductor-org.hs.eg.db 같은 패키지는 설치될 때 share/bioconductor-data-packages/dataURLs.json 의
주소를 위에서부터 시도한다. 첫 주소(bioconductor.org)는 한국에서 Cloudflare LAX 로 연결돼 수십 KB/s 까지
떨어진다. 같은 목록에 이미 들어 있는 depot.galaxyproject.org 를 먼저 쓰게 순서만 바꾼다 — md5 는 그대로라
받은 파일이 원본과 다르면 설치가 거부된다.

새 파일로 바꿔 끼운다(os.replace): 이 파일은 conda 패키지 캐시와 하드링크라 제자리에서 쓰면 캐시가 바뀐다.

    ./env/bin/python scripts/bioc_mirror.py <prefix>/share/bioconductor-data-packages/dataURLs.json
    ./env/bin/python scripts/bioc_mirror.py --restore <같은 파일>    # bioconductor.org 를 다시 맨 앞으로

--restore 는 미러에 접속되지 않을 때 쓴다. post-link 는 첫 주소 연결에 실패하면 다음 주소로 넘어가지
못하고 죽으므로(set -e), 이전 실행이 미러를 앞에 둔 채면 설치가 거기서 멈춘다.
"""
import json
import os
import sys
import tempfile

MIRROR = "depot.galaxyproject.org"
ORIGIN = "bioconductor.org"


def reorder(d: dict, first: str = MIRROR) -> dict:
    for v in d.values():
        v["urls"].sort(key=lambda u: first not in u)  # 안정 정렬: first 가 든 주소만 앞으로
    return d


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if a != "--restore"]
    path = args[0]
    with open(path) as f:
        data = reorder(json.load(f), ORIGIN if "--restore" in sys.argv else MIRROR)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path))
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(data, f)
        os.chmod(tmp, 0o644)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):  # 쓰다 실패하면 임시 파일을 남기지 않는다
            os.unlink(tmp)
        raise
