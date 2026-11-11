"""실행 중인 분석 작업 수를 출력한다 (API 없이 상태 파일로 판단). stop/restart/update.sh 가 쓴다.

    ./env/bin/python -m analysis.busy
"""
from analysis.runner import running_count

if __name__ == "__main__":
    print(running_count())
