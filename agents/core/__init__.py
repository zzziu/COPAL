# Core Agents Module
"""
공통 에이전트 (8개)
- Literature_Agent: 문헌 검색 및 요약
- Knowledge_Agent: 데이터베이스 통합 조회
- Sequence_Agent: 서열 분석
- Structure_Agent: 구조 예측/분석
- Hypothesis_Agent: 가설 수립
- Inference_Agent: 데이터 기반 추론
- Protocol_Agent: 프로토콜 생성
- Recommendation_Agent: 후속 연구 추천
"""
from .literature_agent import LiteratureAgent
from .sequence_agent import SequenceAgent
from .structure_agent import StructureAgent
from .knowledge_agent import KnowledgeAgent
from .hypothesis_agent import HypothesisAgent
from .inference_agent import InferenceAgent
from .protocol_agent import ProtocolAgent
from .recommendation_agent import RecommendationAgent
from .coding_agent import CodingAgent

__all__ = [
    "LiteratureAgent",
    "SequenceAgent",
    "StructureAgent",
    "KnowledgeAgent",
    "HypothesisAgent",
    "InferenceAgent",
    "ProtocolAgent",
    "RecommendationAgent",
    "CodingAgent",
]
