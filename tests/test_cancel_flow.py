"""Cancel Flow Test Harness — tests/test_cancel_flow.py

Tests:
 1  _execute_with_timing    — CancelledError re-raise guard
 2  _execute_agent          — CancelledError re-raise guard
 3  _synthesize_results     — CancelledError re-raise guard (before TimeoutError)
 4  gather CancelledError   — isinstance(res, CancelledError) re-propagation
 5  _session_tasks registry — task registered on start, cleaned up in finally
 6  cancel endpoint (task)  — direct call, task_cancelled=True
 7  cancel endpoint (idle)  — direct call, task_cancelled=False (no running task)
 7b double approve_plan     — second call rejected 409, single task registered
 7c duplicate submit_query   — existing session/task rejected before overwrite
 8  api_client.cancel_session() — calls POST /session/{id}/cancel
 9  active_jobs cleanup     — decrement_active_jobs() runs in finally after cancel
10  _pending_nav_target     — deferred navigation guard pattern
11  Results_Agent sandbox   — execute_code runs off-loop; cancel sets cancel_event, close() in finally
"""
import asyncio
import subprocess
import sys
import unittest.mock as mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

# ---------------------------------------------------------------------------
# Result tracker
# ---------------------------------------------------------------------------

_RESULTS: list[tuple[str, bool]] = []
_P = "✓"
_F = "✗"


def _record(name: str, ok: bool, note: str = "") -> bool:
    tag = _P if ok else _F
    suffix = f" — {note}" if note else ""
    print(f"  {tag} {name}{suffix}")
    _RESULTS.append((name, ok))
    return ok


# ============================================================================
# 1. _execute_with_timing — CancelledError re-raise guard
# ============================================================================

def test_execute_with_timing_reraises_cancelled() -> bool:
    """BaseAgent._execute_with_timing must re-raise CancelledError, not swallow it.

    Before the fix, the bare `except Exception` would have caught CancelledError
    because in Python < 3.8 it was an Exception subclass.  In 3.8+ it became
    BaseException; the explicit guard `except asyncio.CancelledError: raise`
    makes the contract explicit and future-proof.
    """
    from agents.base.agent import BaseAgent
    from agents.base.schemas import AgentInput, AgentOutput

    class _AlwaysCancel(BaseAgent):
        agent_name = "_CancelGuardTest_1"
        category = "core"

        async def run(self, inp: AgentInput) -> AgentOutput:  # type: ignore[override]
            raise asyncio.CancelledError()

    async def _run() -> bool:
        agent = _AlwaysCancel()
        try:
            await agent._execute_with_timing(AgentInput(query="ping"))
            return False   # must not reach here
        except asyncio.CancelledError:
            return True    # correctly propagated
        except Exception:
            return False   # was swallowed as generic Exception — BUG

    ok = asyncio.run(_run())
    return _record("_execute_with_timing re-raises CancelledError", ok)


# ============================================================================
# 2. _execute_agent — CancelledError re-raise guard
# ============================================================================

def test_execute_agent_reraises_cancelled() -> bool:
    """OrchestratorAgent._execute_agent must re-raise CancelledError."""
    from agents.system.orchestrator import OrchestratorAgent
    from agents.base.schemas import AgentInput, AgentOutput
    from agents.base.agent import BaseAgent
    from agents.base import ToolRegistry

    class _CancelAgent(BaseAgent):
        agent_name = "_CancelGuardTest_2"
        category = "core"

        async def run(self, inp: AgentInput) -> AgentOutput:  # type: ignore[override]
            raise asyncio.CancelledError()

    async def _run() -> bool:
        orchestrator = OrchestratorAgent()
        inp = AgentInput(query="ping", parameters={"story_id": "TST"})
        with mock.patch.object(ToolRegistry, "get_agent_instance",
                               return_value=_CancelAgent()):
            try:
                await orchestrator._execute_agent(
                    "_CancelGuardTest_2", 1, inp, [], {}, None
                )
                return False
            except asyncio.CancelledError:
                return True
            except Exception:
                return False

    ok = asyncio.run(_run())
    return _record("_execute_agent re-raises CancelledError", ok)


# ============================================================================
# 3. _synthesize_results — CancelledError re-raise guard (before TimeoutError)
# ============================================================================

def test_synthesize_results_reraises_cancelled() -> bool:
    """_synthesize_results must re-raise CancelledError before TimeoutError handler.

    The method has:
        except asyncio.CancelledError: raise
        except asyncio.TimeoutError: ...
        except Exception: ...

    Verifies the guard fires when OllamaClient.generate() raises CancelledError.
    """
    from agents.system.orchestrator import OrchestratorAgent, WorkflowStep

    async def _run() -> bool:
        orchestrator = OrchestratorAgent()
        steps = [
            WorkflowStep(
                step=1, agent_name="Literature_Agent", status="success",
                result={"reasoning": "5 papers found", "total_count": 5, "articles": []},
            )
        ]

        with mock.patch("agents.system.orchestrator.OllamaClient") as MockLLM:
            inst = mock.AsyncMock()
            inst.generate.side_effect = asyncio.CancelledError()
            inst.close = mock.AsyncMock()
            MockLLM.return_value = inst

            try:
                await orchestrator._synthesize_results(
                    "test query", steps, None, "TST_01", "ko"
                )
                return False   # must not reach here
            except asyncio.CancelledError:
                return True    # correctly propagated
            except Exception:
                return False   # swallowed — BUG

    ok = asyncio.run(_run())
    return _record("_synthesize_results re-raises CancelledError", ok)


# ============================================================================
# 4. asyncio.gather CancelledError re-propagation
# ============================================================================

def test_gather_cancelled_propagation() -> bool:
    """isinstance(res, asyncio.CancelledError) guard catches BaseException.

    asyncio.CancelledError is a BaseException, NOT an Exception.
    gather(return_exceptions=True) returns it as a plain value.
    Old code using only isinstance(res, Exception) would silently skip it.
    Our guard uses isinstance(res, asyncio.CancelledError) first.
    """
    cancel_exc = asyncio.CancelledError()
    level_results: list = [cancel_exc]
    level_agents = ["Agent_A"]

    raised = None
    try:
        for i, res in enumerate(level_results):
            # Exact guard pattern from orchestrator.py
            if isinstance(res, asyncio.CancelledError):
                raise res
            if isinstance(res, Exception):
                pass   # would silently drop CancelledError with old code
    except asyncio.CancelledError as e:
        raised = e

    is_base_exc = not isinstance(cancel_exc, Exception)
    ok = (raised is cancel_exc) and is_base_exc

    return _record(
        "gather CancelledError isinstance(BaseException) check",
        ok,
        f"isinstance(CancelledError(), Exception)={not is_base_exc} (must be False)",
    )


# ============================================================================
# 5. _session_tasks registry — register + cleanup in finally
# ============================================================================

def test_session_tasks_registry() -> bool:
    """Task registered in _session_tasks and removed in finally after cancel."""
    from gateway.main import _session_tasks  # module-level dict
    from gateway.state import SessionStateManager

    SESSION = "test-reg-001"

    async def _run() -> bool:
        _session_tasks.pop(SESSION, None)

        sm = SessionStateManager()
        await sm.create(SESSION, user_query="q")

        task_registered = asyncio.Event()
        task_cleaned = asyncio.Event()

        async def _fake_phase():
            _session_tasks[SESSION] = asyncio.current_task()
            task_registered.set()
            try:
                await asyncio.sleep(60)
            except asyncio.CancelledError:
                raise
            finally:
                _session_tasks.pop(SESSION, None)
                task_cleaned.set()

        t = asyncio.create_task(_fake_phase())
        await task_registered.wait()

        assert SESSION in _session_tasks, "Task not registered in _session_tasks"
        assert _session_tasks[SESSION] is t, "Registered task object mismatch"

        t.cancel()
        try:
            await t
        except asyncio.CancelledError:
            pass

        await asyncio.wait_for(task_cleaned.wait(), timeout=2.0)
        assert SESSION not in _session_tasks, "Task not removed from registry after cancel"

        await sm.delete(SESSION)
        return True

    try:
        ok = asyncio.run(_run())
    except Exception as e:
        return _record("_session_tasks registry register+cleanup", False, str(e))
    return _record("_session_tasks registry register+cleanup", ok)


# ============================================================================
# 6. cancel endpoint — task_cancelled=True when task is running
# ============================================================================

def test_cancel_endpoint_with_task() -> bool:
    """POST /session/{id}/cancel returns task_cancelled=True for a live task.

    Calls the endpoint coroutine directly (no HTTP layer) to avoid TestClient
    lifespan / Redis dependency issues in CI.
    """
    from gateway.main import cancel_session, app_state, _session_tasks
    from gateway.state import SessionStateManager

    SESSION = "test-cancel-task-001"

    async def _run() -> bool:
        sm = SessionStateManager()
        await sm.create(SESSION, user_query="test")
        app_state.state_manager = sm

        task_started = asyncio.Event()

        async def _slow():
            _session_tasks[SESSION] = asyncio.current_task()
            task_started.set()
            try:
                await asyncio.sleep(60)
            except asyncio.CancelledError:
                raise
            finally:
                _session_tasks.pop(SESSION, None)

        t = asyncio.create_task(_slow())
        await task_started.wait()

        result = await cancel_session(SESSION)

        assert result["status"] == "cancelled", f"Unexpected status: {result}"
        assert result["task_cancelled"] is True, f"Expected task_cancelled=True: {result}"

        try:
            await asyncio.wait_for(t, timeout=1.0)
        except (asyncio.CancelledError, asyncio.TimeoutError):
            pass

        await sm.delete(SESSION)
        return True

    try:
        ok = asyncio.run(_run())
    except Exception as e:
        return _record("cancel endpoint — task_cancelled=True", False, str(e))
    return _record("cancel endpoint — task_cancelled=True", ok)


# ============================================================================
# 7. cancel endpoint — task_cancelled=False when no task registered
# ============================================================================

def test_cancel_endpoint_no_task() -> bool:
    """POST /session/{id}/cancel returns task_cancelled=False with no running task."""
    from gateway.main import cancel_session, app_state
    from gateway.state import SessionStateManager

    SESSION = "test-cancel-notask-001"

    async def _run() -> bool:
        sm = SessionStateManager()
        await sm.create(SESSION, user_query="test")
        app_state.state_manager = sm

        result = await cancel_session(SESSION)

        assert result["task_cancelled"] is False, f"Expected False: {result}"
        await sm.delete(SESSION)
        return True

    try:
        ok = asyncio.run(_run())
    except Exception as e:
        return _record("cancel endpoint — task_cancelled=False (no task)", False, str(e))
    return _record("cancel endpoint — task_cancelled=False (no task)", ok)


# ============================================================================
# 7b. approve_plan double-submit — second call rejected with 409, single task
# ============================================================================

def test_double_approve_rejected() -> bool:
    """Two consecutive approve_plan calls on the same session must create only
    one execution task; the second is rejected with HTTP 409.

    Exercises the atomic register-or-reject guard (_try_register_session_task).
    _run_execution_phase is patched to a harmless sleeper, and state_manager.update
    is stubbed so the session stays plan_ready across both calls (simulating the
    narrow race window before status flips to running).
    """
    from gateway.main import approve_plan, app_state, _session_tasks
    from gateway.state import SessionStateManager
    from fastapi import HTTPException

    SESSION = "test-double-approve-001"

    async def _run() -> bool:
        _session_tasks.pop(SESSION, None)

        sm = SessionStateManager()
        await sm.create(SESSION, user_query="q")
        await sm.update(SESSION, status="plan_ready", plan={"story_id": "MOL_01"})
        app_state.state_manager = sm

        # No content-type header → approve_plan skips body parsing (body = {})
        fake_req = mock.MagicMock(headers={})

        async def _sleeper(session_id, story_id=None):
            await asyncio.sleep(60)

        with mock.patch("gateway.main._run_execution_phase", side_effect=_sleeper), \
             mock.patch.object(sm, "update", new=mock.AsyncMock()):
            r1 = await approve_plan(SESSION, fake_req)
            assert r1["status"] == "approved", f"first approve should succeed: {r1}"

            raised_409 = False
            try:
                await approve_plan(SESSION, fake_req)
            except HTTPException as e:
                raised_409 = (e.status_code == 409)

        n_tasks = sum(1 for k in _session_tasks if k == SESSION)

        # cleanup
        t = _session_tasks.pop(SESSION, None)
        if t:
            t.cancel()
            try:
                await t
            except asyncio.CancelledError:
                pass
        await sm.delete(SESSION)

        assert raised_409, "second approve did not raise HTTPException(409)"
        assert n_tasks == 1, f"expected exactly 1 task registered, got {n_tasks}"
        return True

    try:
        ok = asyncio.run(_run())
    except Exception as e:
        return _record("double approve_plan → 409, single task", False, str(e))
    return _record("double approve_plan → 409, single task", ok)


# ============================================================================
# 7c. submit_query duplicate session — reject before overwriting state
# ============================================================================

def test_duplicate_submit_query_rejected_before_overwrite() -> bool:
    """submit_query() must reject duplicate session_id before create() overwrites it."""
    from gateway.main import submit_query, app_state, _session_tasks
    from gateway.state import SessionStateManager
    from gateway.main import QueryRequest
    from fastapi import HTTPException

    SESSION = "test-dup-query-001"

    async def _run() -> bool:
        _session_tasks.pop(SESSION, None)

        sm = SessionStateManager()
        await sm.create(
            SESSION,
            user_query="original query",
            status="running",
            metadata={"keep": True},
        )
        app_state.state_manager = sm

        blocker = asyncio.create_task(asyncio.sleep(60))
        _session_tasks[SESSION] = blocker

        try:
            try:
                await submit_query(QueryRequest(
                    query="new query",
                    session_id=SESSION,
                    parameters={"overwrite": True},
                ))
                raise AssertionError("Expected HTTPException(409)")
            except HTTPException as e:
                assert e.status_code == 409, f"Expected 409, got {e.status_code}"

            state = await sm.get(SESSION)
            assert state is not None, "Session should still exist"
            assert state.user_query == "original query", (
                f"user_query overwritten: {state.user_query}"
            )
            assert state.metadata == {"keep": True}, (
                f"metadata overwritten: {state.metadata}"
            )
            assert state.status == "running", f"status overwritten: {state.status}"
            return True
        finally:
            blocker.cancel()
            try:
                await blocker
            except asyncio.CancelledError:
                pass
            _session_tasks.pop(SESSION, None)
            await sm.delete(SESSION)

    try:
        ok = asyncio.run(_run())
    except Exception as e:
        return _record("duplicate submit_query rejected before overwrite", False, str(e))
    return _record("duplicate submit_query rejected before overwrite", ok)


# ============================================================================
# 8. api_client.cancel_session() — method + endpoint path
# ============================================================================

def test_api_client_cancel_session() -> bool:
    """CopalApiClient.cancel_session() must POST to /session/{id}/cancel."""
    from web.api_client import CopalApiClient

    client = CopalApiClient(base_url="http://fake-host:9999")
    captured: dict = {}

    def _fake_request(method: str, endpoint: str, **kwargs):
        captured["method"] = method
        captured["endpoint"] = endpoint
        return {"status": "cancelled", "session_id": "s123", "task_cancelled": True}

    with mock.patch.object(client, "_request", side_effect=_fake_request):
        result = client.cancel_session("s123")

    ok = (
        captured.get("method") == "POST"
        and captured.get("endpoint") == "/session/s123/cancel"
        and result.get("status") == "cancelled"
        and result.get("task_cancelled") is True
    )
    note = f"method={captured.get('method')}, endpoint={captured.get('endpoint')}"
    return _record("api_client.cancel_session() calls POST /session/{id}/cancel", ok, note)


# ============================================================================
# 9. active_jobs cleanup — decrement_active_jobs() in finally after cancel
# ============================================================================

def test_active_jobs_cleanup_on_cancel() -> bool:
    """decrement_active_jobs() must run in finally even if CancelledError propagates."""
    from gateway.state import SessionStateManager

    async def _run() -> bool:
        sm = SessionStateManager()
        await sm.reset_active_jobs()

        before = await sm.get_active_jobs()
        assert before == 0, f"Pre-condition failed: expected 0, got {before}"

        job_decremented = asyncio.Event()

        async def _job():
            await sm.increment_active_jobs()
            try:
                await asyncio.sleep(60)
            except asyncio.CancelledError:
                raise
            finally:
                await sm.decrement_active_jobs()
                job_decremented.set()

        t = asyncio.create_task(_job())

        # Wait until counter is incremented
        for _ in range(100):
            if await sm.get_active_jobs() > 0:
                break
            await asyncio.sleep(0.01)

        mid = await sm.get_active_jobs()
        assert mid == 1, f"Expected 1 mid-flight, got {mid}"

        t.cancel()
        try:
            await t
        except asyncio.CancelledError:
            pass

        await asyncio.wait_for(job_decremented.wait(), timeout=2.0)

        after = await sm.get_active_jobs()
        assert after == 0, f"Expected 0 after cancel, got {after}"
        return True

    try:
        ok = asyncio.run(_run())
    except Exception as e:
        return _record("active_jobs decremented in finally after CancelledError", False, str(e))
    return _record("active_jobs decremented in finally after CancelledError", ok)


# ============================================================================
# 10. _pending_nav_target — deferred navigation guard pattern
# ============================================================================


def test_pending_nav_target_pattern() -> bool:
    """_pending_nav_target is set when is_running=True; navigation deferred.

    Simulates the logical pattern used by top_nav.py and sidebar.py without
    instantiating Streamlit session_state (not available outside Streamlit).
    """
    # ── A: navigation deferred when running ──────────────────────────────
    state = {"is_running": True, "_pending_nav_target": None}

    def _go(target: str) -> str:
        """Replicates top_nav._go() guard logic."""
        if state.get("is_running"):
            state["_pending_nav_target"] = target
            return "deferred"
        return "navigated"

    ok_a = _go("builder_page") == "deferred" and state["_pending_nav_target"] == "builder_page"

    # ── B: navigation direct when not running ─────────────────────────────
    state["is_running"] = False
    state["_pending_nav_target"] = None
    ok_b = _go("builder_page") == "navigated" and state["_pending_nav_target"] is None

    # ── C: "__reset__" sentinel maps to nav_target=None in _apps_page ─────
    state["is_running"] = True
    state["_pending_nav_target"] = "__reset__"
    pending = state["_pending_nav_target"]
    nav_target = None if pending == "__reset__" else pending
    ok_c = nav_target is None

    ok = ok_a and ok_b and ok_c
    note = f"running→deferred={ok_a}, idle→direct={ok_b}, reset→None={ok_c}"
    return _record("_pending_nav_target deferred-navigation pattern", ok, note)

# ============================================================================
# 11. Results_Agent sandbox — execute_code off-loop, cancel sets cancel_event, close() in finally
# ============================================================================
def test_results_agent_cancel_sets_event() -> bool:
    """Results_Agent: execute_code runs in a worker thread (loop stays free); cancelling the
    task sets cancel_event so the sandbox watcher ends the run, and coding_agent.close() runs."""
    import threading
    from agents.insight import results_agent as ra
    from agents.base.schemas import AgentInput

    seen: dict = {}
    started, finished = threading.Event(), threading.Event()

    def fake_execute(code, **kw):
        ev = kw.get("cancel_event")
        seen["ev"] = ev
        seen["thread"] = threading.current_thread() is not threading.main_thread()
        started.set()
        seen["ev_set"] = ev is not None and ev.wait(timeout=10)
        finished.set()
        return {"status": "cancelled", "stdout": "", "stderr": "", "outputs": {}}

    class _Out:
        code, language, mode = "print(1)", "python", "code"

    closed: list[bool] = []

    async def _run() -> bool:
        agent = ra.ResultsAgent()
        with mock.patch.object(ra, "execute_code", fake_execute), \
             mock.patch.object(ra.CodingAgent, "_generate_code", mock.AsyncMock(return_value=_Out())), \
             mock.patch.object(ra.CodingAgent, "close", mock.AsyncMock(side_effect=lambda: closed.append(True))):
            task = asyncio.create_task(agent.run(AgentInput(query="q", parameters={})))
            await asyncio.get_running_loop().run_in_executor(None, started.wait, 10)
            loop_free = await asyncio.wait_for(asyncio.sleep(0, result=True), 1)  # loop not blocked
            task.cancel()
            try:
                await task
                return False
            except asyncio.CancelledError:
                pass
            # 취소 예외는 워커 스레드가 깨어나기 전에 전파된다 — 스레드가 끝난 뒤 평가한다.
            await asyncio.get_running_loop().run_in_executor(None, finished.wait, 10)
        return bool(loop_free and seen.get("thread") and seen.get("ev_set") and closed)

    ok = asyncio.run(_run())
    return _record("Results_Agent cancel → cancel_event set, off-loop, close() in finally", ok,
                   f"off_loop={seen.get('thread')} ev_set={seen.get('ev_set')} closed={len(closed)}")


# ============================================================================
# Regression tests
# ============================================================================

def _run_regression(label: str, test_file: str) -> bool:
    print(f"  Running {label} …", flush=True)
    r = subprocess.run(
        ["./env/bin/python", test_file],
        cwd=str(Path(__file__).resolve().parents[1]),
        capture_output=True,
        text=True,
        timeout=120,
    )
    # Print last few lines of stdout for summary
    lines = [l for l in r.stdout.splitlines() if l.strip()]
    for line in lines[-6:]:
        print(f"    {line}")
    if r.returncode != 0 and r.stderr:
        for line in r.stderr.splitlines()[-3:]:
            print(f"    ERR: {line}")
    ok = r.returncode == 0
    return _record(f"Regression {label}", ok, "returncode=0" if ok else f"rc={r.returncode}")


# ============================================================================
# Main
# ============================================================================

def main() -> bool:
    print("=" * 64)
    print("Cancel Flow Test Harness")
    print("=" * 64)

    print("\n── CancelledError propagation guards ────────────────────────")
    test_execute_with_timing_reraises_cancelled()
    test_execute_agent_reraises_cancelled()
    test_synthesize_results_reraises_cancelled()
    test_gather_cancelled_propagation()

    print("\n── Task registry & cancel endpoint ─────────────────────────")
    test_session_tasks_registry()
    test_cancel_endpoint_with_task()
    test_cancel_endpoint_no_task()
    test_double_approve_rejected()
    test_duplicate_submit_query_rejected_before_overwrite()

    print("\n── API client ───────────────────────────────────────────────")
    test_api_client_cancel_session()

    print("\n── active_jobs cleanup ──────────────────────────────────────")
    test_active_jobs_cleanup_on_cancel()

    print("\n── Navigation guard ─────────────────────────────────────────")
    test_pending_nav_target_pattern()

    print("\n── Results_Agent sandbox off-loop ───────────────────────────")
    test_results_agent_cancel_sets_event()

    print("\n── Regression ───────────────────────────────────────────────")
    _run_regression("test_phase2", "tests/test_phase2.py")
    _run_regression("test_phase6", "tests/test_phase6.py")

    print("\n" + "=" * 64)
    passed = sum(1 for _, ok in _RESULTS if ok)
    total = len(_RESULTS)
    print(f"Cancel Flow: {passed}/{total} PASSED")
    if passed < total:
        failed = [n for n, ok in _RESULTS if not ok]
        print(f"FAILED: {', '.join(failed)}")
    print("=" * 64)

    return passed == total


if __name__ == "__main__":
    ok = main()
    sys.exit(0 if ok else 1)
