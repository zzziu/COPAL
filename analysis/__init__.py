"""COPAL 데이터 분석 (local 설치 전용).

사용자가 올린 데이터를 저장소 안의 고정 파이프라인(`analysis/pipelines/`)으로 분석한다.
사용자 설정은 코드가 아니라 `params.json` 으로 넘기고, 실행은 Landlock·메모리 상한 아래에서 한다.
"""
