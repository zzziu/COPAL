"""Quantum Mixin — PennyLane 기반 양자 회로 보조 기능 (선택적 의존성)

quantum_enabled=True 가 기본값이다. False 이면 pennylane import 없이 전혀 로드되지 않습니다.
설치 여부와 무관하게 모듈 로드 시점에 ImportError가 발생하지 않습니다.
"""
from __future__ import annotations

from loguru import logger


class QuantumMixin:
    """
    PennyLane 기반 양자 회로 기능을 에이전트에 믹스인하는 클래스.

    사용법:
        class MyAgent(QuantumMixin, BaseAgent):
            ...
            async def run(self, input):
                if self.quantum_available():
                    dev = self.build_quantum_device()
                    ...
                else:
                    # classical fallback
    """

    # 인스턴스별 캐시 — None=아직 확인 안 함, True/False=확인 완료
    _quantum_available_cache: bool | None = None

    def quantum_available(self) -> bool:
        """
        양자 컴퓨팅 가용 여부 확인 (1회 캐시).

        1. settings.quantum_enabled == False → 즉시 False
        2. quantum_enabled == True → pennylane 지연 import 시도
           성공 시 True, ImportError 시 logger.warning 후 False
        """
        if self._quantum_available_cache is not None:
            return self._quantum_available_cache

        from config.settings import get_settings
        settings = get_settings()

        if not settings.quantum_enabled:
            self._quantum_available_cache = False
            return False

        try:
            import pennylane  # noqa: F401
            self._quantum_available_cache = True
            logger.debug("PennyLane available — quantum path enabled")
        except ImportError:
            logger.warning(
                "quantum_enabled=True 이지만 pennylane 미설치 → classical 경로로 폴백합니다. "
                "'pip install pennylane pennylane-lightning' 로 설치하세요."
            )
            self._quantum_available_cache = False

        return self._quantum_available_cache

    def build_quantum_device(self):
        """
        settings에 따라 PennyLane 디바이스를 생성하고 반환.

        반환:
            qml.device 객체, 실패 시 None
        """
        from config.settings import get_settings
        settings = get_settings()

        try:
            import pennylane as qml
            dev = qml.device(
                settings.quantum_backend,
                wires=settings.quantum_wires,
                shots=settings.quantum_shots,
            )
            logger.debug(
                f"Quantum device created: backend={settings.quantum_backend}, "
                f"wires={settings.quantum_wires}, shots={settings.quantum_shots}"
            )
            return dev
        except Exception as e:
            logger.warning(f"Quantum device 생성 실패: {e} → classical 경로를 사용합니다.")
            return None

    def draw_circuit_to_b64(self, qnode, args: tuple, title: str = "") -> str | None:
        """
        PennyLane QNode를 matplotlib 회로도로 변환하여 base64 PNG 반환.

        Args:
            qnode: @qml.qnode 장식된 함수
            args:  회로 호출에 사용할 대표 인자 (구조 표시용, 최적화 없음)
            title: 그래프 제목

        Returns:
            base64 PNG 문자열, 실패 시 None
        """
        try:
            import io
            import base64
            import matplotlib
            matplotlib.use("Agg")
            import matplotlib.pyplot as plt
            import pennylane as qml

            fig, ax = qml.draw_mpl(qnode, decimals=2, style="pennylane")(*args)

            if title:
                fig.suptitle(title, fontsize=10, fontweight="bold", y=1.03)

            fig.patch.set_facecolor("white")
            for a in (ax if hasattr(ax, "__iter__") else [ax]):
                try:
                    a.set_facecolor("white")
                except Exception:
                    pass

            buf = io.BytesIO()
            fig.savefig(buf, format="png", bbox_inches="tight", dpi=150, facecolor="white")
            buf.seek(0)
            b64 = base64.b64encode(buf.read()).decode("utf-8")
            plt.close(fig)
            return b64
        except Exception as e:
            logger.warning(f"Circuit diagram 생성 실패: {e}")
            return None

    def quantum_metadata(self, used: bool) -> dict:
        """
        양자 사용 여부와 설정을 메타데이터 딕셔너리로 반환.

        Args:
            used: 실제로 양자 경로를 사용했으면 True, classical 폴백이면 False

        Returns:
            {"quantum_used": bool, "quantum_backend": str, "quantum_wires": int}
        """
        from config.settings import get_settings
        settings = get_settings()

        return {
            "quantum_used": used,
            "quantum_backend": settings.quantum_backend,
            "quantum_wires": settings.quantum_wires,
        }
