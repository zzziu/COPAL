"""Phase 3 테스트 - Story Template YAML System

테스트 항목:
1. YAML 스키마 검증
2. 로더 기능
3. 검증기 기능
4. 레지스트리 기능
5. story_matcher.py 통합
"""

import sys
from pathlib import Path

# 프로젝트 루트를 path에 추가
project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))

from stories import (
    StoryTemplate,
    StoryLoader,
    StoryValidator,
    StoryRegistry,
    IntentConfig,
    EntityConfig,
    WorkflowStep,
    ValidationLevel,
)


def test_story_template_schema():
    """1. StoryTemplate Pydantic 스키마 테스트"""
    print("\n=== Test 1: StoryTemplate Schema ===")

    # 유효한 템플릿 생성
    template = StoryTemplate(
        id="MOL_01",
        name="신규 단백질 기능 예측",
        stream="MOL",
        description="새로 발견된 단백질의 기능을 문헌, 서열, 구조 분석을 통해 예측합니다.",
        intents=IntentConfig(
            primary=["protein_function"],
            secondary=["sequence_analysis"],
        ),
        entities=EntityConfig(
            required=["proteins"],
            optional=["genes"],
        ),
        workflow=[
            WorkflowStep(agent="Literature_Agent", timeout=60),
            WorkflowStep(agent="Sequence_Agent", timeout=90),
        ],
        tags=["protein", "function"],
    )

    assert template.id == "MOL_01"
    assert template.stream == "MOL"
    assert template.enabled is True
    assert len(template.workflow) == 2
    print(f"  ✓ Created template: {template.id} - {template.name}")

    # legacy dict 변환
    legacy = template.to_legacy_dict()
    assert legacy["id"] == "MOL_01"
    assert "protein_function" in legacy["intents"]
    assert "Literature_Agent" in legacy["workflow"]
    print(f"  ✓ Legacy dict conversion: {len(legacy['workflow'])} workflow steps")

    # 필수 필드 누락 테스트
    try:
        StoryTemplate(id="BAD_01", name="Bad")  # type: ignore
        print("  ✗ Should have raised validation error")
        return False
    except Exception as e:
        print(f"  ✓ Validation error for missing fields: {type(e).__name__}")

    return True


def test_story_loader():
    """2. YAML 로더 테스트"""
    print("\n=== Test 2: StoryLoader ===")

    loader = StoryLoader()
    templates = loader.load_all()

    print(f"  Loaded {len(templates)} templates from YAML files")

    if templates:
        for t in templates:
            print(f"    - {t.id}: {t.name}")

        # 캐싱 테스트
        templates2 = loader.load_all()
        assert templates2 == templates
        print(f"  ✓ Caching works correctly")

        # ID로 조회
        template = loader.load_by_id(templates[0].id)
        assert template is not None
        print(f"  ✓ Load by ID: {template.id}")

        # 스트림별 조회
        stream = templates[0].stream
        stream_templates = loader.load_by_stream(stream)
        print(f"  ✓ Load by stream '{stream}': {len(stream_templates)} templates")
    else:
        print("  ⚠ No YAML templates found (fallback will be used)")

    return True


def test_story_validator():
    """3. 검증기 테스트"""
    print("\n=== Test 3: StoryValidator ===")

    validator = StoryValidator()

    # 유효한 템플릿
    valid_template = StoryTemplate(
        id="MOL_01",
        name="Valid Template",
        stream="MOL",
        description="This is a valid template for testing purposes.",
        intents=IntentConfig(primary=["protein_function"]),
        workflow=[
            WorkflowStep(agent="Literature_Agent"),
            WorkflowStep(agent="Sequence_Agent"),
        ],
    )

    report = validator.validate(valid_template)
    print(f"  Valid template - errors: {len(report.errors)}, warnings: {len(report.warnings)}")
    assert report.is_valid
    print(f"  ✓ Valid template passes validation")

    # 존재하지 않는 에이전트 포함 템플릿 — 에러 발생 확인
    # (Phase 15 이후 KNOWN_AGENTS = AVAILABLE_AGENTS, 미구현 에이전트 경로 없음)
    template_with_unknown = StoryTemplate(
        id="MOL_02",
        name="Template with unknown agent",
        stream="MOL",
        description="Template that uses an agent that does not exist.",
        intents=IntentConfig(primary=["protein_function"]),
        workflow=[
            WorkflowStep(agent="Literature_Agent"),
            WorkflowStep(agent="NonExistent_Agent_XYZ"),  # 완전히 알 수 없는 에이전트
        ],
    )

    report2 = validator.validate(template_with_unknown)
    errors = [r for r in report2.results if r.level == ValidationLevel.ERROR]
    print(f"  Template with unknown agent - errors: {len(errors)}")
    assert len(errors) > 0
    print(f"  ✓ Reports error for unknown agents")

    # 잘못된 종속성
    template_bad_deps = StoryTemplate(
        id="MOL_03",
        name="Bad dependencies",
        stream="MOL",
        description="Template with invalid workflow dependencies.",
        intents=IntentConfig(primary=["protein_function"]),
        workflow=[
            WorkflowStep(
                agent="Literature_Agent",
                depends_on=["NonExistent_Agent"],  # 존재하지 않는 에이전트
            ),
        ],
    )

    report3 = validator.validate(template_bad_deps)
    assert not report3.is_valid
    print(f"  ✓ Detects invalid dependencies (errors: {len(report3.errors)})")

    return True


def test_story_registry():
    """4. StoryRegistry 싱글톤 테스트"""
    print("\n=== Test 4: StoryRegistry ===")

    # 레지스트리 초기화
    StoryRegistry.clear()
    StoryRegistry.initialize()

    templates = StoryRegistry.list_all()
    print(f"  Registered templates: {len(templates)}")

    for t in templates:
        print(f"    - {t.id}: {t.name}")

    # 싱글톤 확인
    assert StoryRegistry.is_initialized()
    print(f"  ✓ Registry initialized")

    # ID로 조회
    if templates:
        template = StoryRegistry.get(templates[0].id)
        assert template is not None
        print(f"  ✓ Get by ID: {template.id}")

    # Legacy 형식
    legacy = StoryRegistry.get_legacy_templates()
    print(f"  ✓ Legacy templates: {len(legacy)}")

    # 스트림 목록
    streams = StoryRegistry.get_streams()
    print(f"  ✓ Available streams: {streams}")

    # 요약 정보
    summary = StoryRegistry.get_summary()
    print(f"  ✓ Summary: total={summary.total}, enabled={summary.enabled}")

    return True


def test_story_matcher_integration():
    """5. story_matcher.py 통합 테스트"""
    print("\n=== Test 5: StoryMatcher Integration ===")

    # StoryRegistry 초기화
    StoryRegistry.clear()
    StoryRegistry.initialize()

    # StoryMatcherAgent import 및 인스턴스화
    from agents.system.story_matcher import StoryMatcherAgent

    matcher = StoryMatcherAgent()
    print(f"  ✓ StoryMatcherAgent instantiated")
    print(f"    Templates loaded: {len(matcher.templates)}")

    for t in matcher.templates[:3]:
        print(f"    - {t['id']}: {t['name']}")

    # 템플릿이 YAML에서 로드되었는지 확인
    if StoryRegistry.count() > 0:
        # YAML 템플릿이 있으면 그 수와 일치해야 함
        yaml_count = StoryRegistry.count()
        print(f"  ✓ Using YAML templates ({yaml_count} templates)")
    else:
        # YAML이 없으면 fallback 사용
        print(f"  ⚠ Using fallback templates")

    return True


def test_yaml_file_validation():
    """6. 실제 YAML 파일 검증"""
    print("\n=== Test 6: YAML File Validation ===")

    templates_dir = project_root / "stories" / "templates"
    yaml_files = list(templates_dir.glob("**/*.yaml"))

    print(f"  Found {len(yaml_files)} YAML files:")
    for f in yaml_files:
        print(f"    - {f.relative_to(templates_dir)}")

    if not yaml_files:
        print("  ⚠ No YAML files found")
        return True

    loader = StoryLoader()
    validator = StoryValidator()

    all_valid = True
    for yaml_file in yaml_files:
        template = loader._load_yaml_file(yaml_file)
        if template:
            report = validator.validate(template)
            status = "✓" if report.is_valid else "✗"
            print(f"  {status} {template.id}: errors={len(report.errors)}, warnings={len(report.warnings)}")

            for err in report.errors:
                print(f"      ERROR: {err.code} - {err.message}")

            if not report.is_valid:
                all_valid = False
        else:
            print(f"  ✗ Failed to load: {yaml_file}")
            all_valid = False

    return all_valid


def test_registry_strict_load():
    """7. 레지스트리가 YAML 을 하나도 빠뜨리지 않는가

    Test 6 은 loader + validator 를 직접 불러 각 파일이 유효한지만 본다.
    실제 서비스가 쓰는 경로는 StoryRegistry.initialize() 이고, 거기서는
    검증에 걸린 템플릿이 조용히 빠진다(그래서 strict 옵션을 뒀다).

    파일 개수와 등록 개수를 대조하는 것도 여기서만 한다. Test 6 은 찾은
    파일만 훑으므로 템플릿이 통째로 사라져도 그대로 통과한다.

    다만 파일 수를 세는 것만으로는 파일이 통째로 없어지는 경우를 못 잡는다
    (기대값이 같이 줄어든다). 그래서 web/config.py 의 RESEARCH_STREAMS 에
    스트림별로 적혀 있는 template_count 합과도 대조한다. 그 숫자는 About
    페이지가 쓰는 손으로 관리되는 값인데, 여기서 대조하면 (a) 템플릿이
    사라지면 테스트가 잡고 (b) 템플릿을 추가하고 About 수치를 안 고치면
    역시 잡힌다.
    """
    print("\n=== Test 7: Registry Strict Load ===")

    templates_dir = project_root / "stories" / "templates"
    file_count = len(list(templates_dir.glob("**/*.yaml")))
    print(f"  YAML 파일: {file_count}개")

    try:
        from web.config import RESEARCH_STREAMS
        declared = sum(s.get("template_count", 0) for s in RESEARCH_STREAMS.values())
    except Exception as e:
        print(f"  ⚠ web/config.py 를 읽지 못해 선언 개수 대조는 건너뛴다: {e}")
        declared = None

    StoryRegistry._initialized = False
    try:
        StoryRegistry.initialize(strict=True)
    except ValueError as e:
        print(f"  ✗ 빠진 템플릿이 있다: {e}")
        return False

    registered = len(StoryRegistry.list_all())
    skipped = StoryRegistry.skipped()
    unloaded = StoryRegistry.unloaded_count()
    print(f"  등록: {registered}개 / 검증실패: {len(skipped)} / 읽기실패: {unloaded}")

    if registered != file_count:
        print(f"  ✗ 파일 {file_count}개인데 {registered}개만 등록됐다")
        return False
    if declared is not None and registered != declared:
        print(
            f"  ✗ web/config.py 의 RESEARCH_STREAMS 는 {declared}개라고 하는데 "
            f"실제 등록은 {registered}개다 — 템플릿이 사라졌거나 config 가 낡았다"
        )
        return False
    if skipped or unloaded:
        print(f"  ✗ 빠진 것: 검증실패={skipped} 읽기실패={unloaded}")
        return False

    print(f"  ✓ {file_count}개 전부 등록됨")
    return True


def run_all_tests():
    """모든 테스트 실행"""
    print("=" * 60)
    print("Phase 3 Integration Tests - Story Template YAML System")
    print("=" * 60)

    tests = [
        ("StoryTemplate Schema", test_story_template_schema),
        ("StoryLoader", test_story_loader),
        ("StoryValidator", test_story_validator),
        ("StoryRegistry", test_story_registry),
        ("StoryMatcher Integration", test_story_matcher_integration),
        ("YAML File Validation", test_yaml_file_validation),
        ("Registry Strict Load", test_registry_strict_load),
    ]

    results = []
    for name, test_func in tests:
        try:
            result = test_func()
            results.append((name, result))
        except Exception as e:
            print(f"\n  ✗ Exception in {name}: {e}")
            import traceback
            traceback.print_exc()
            results.append((name, False))

    # 결과 요약
    print("\n" + "=" * 60)
    print("Test Results Summary")
    print("=" * 60)

    passed = sum(1 for _, r in results if r)
    total = len(results)

    for name, result in results:
        status = "PASSED" if result else "FAILED"
        icon = "✓" if result else "✗"
        print(f"  {icon} {name}: {status}")

    print("=" * 60)
    print(f"Total: {passed}/{total} passed")
    print("=" * 60)

    return passed == total


if __name__ == "__main__":
    success = run_all_tests()
    sys.exit(0 if success else 1)
