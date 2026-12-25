"""Tests for the mental-health-agent (Serenity) app.

These tests validate the pure, testable logic in app.py without requiring
Streamlit runtime, IBM Watsonx credentials, or network access.

app.py is a Streamlit script with module-level UI code, so we load only the
top-of-file definitions (config + helper functions) into an isolated module.
"""

import sys
import types
from pathlib import Path
from unittest.mock import MagicMock


ROOT = Path(__file__).resolve().parents[1]
APP_PATH = ROOT / "app.py"


class _MockStreamlit(types.ModuleType):
    """Module-like mock that returns no-op callables for any Streamlit API."""

    def __init__(self):
        super().__init__("streamlit")
        self.session_state = self._SessionState()
        # cache decorators must return the wrapped function unchanged
        self.cache_resource = lambda *a, **k: (lambda fn: fn)
        self.cache_data = lambda *a, **k: (lambda fn: fn)

    class _SessionState(dict):
        def __getattr__(self, name):
            try:
                return self[name]
            except KeyError as e:
                raise AttributeError(name) from e

        def __setattr__(self, name, value):
            self[name] = value

    def __getattr__(self, name):
        if name.startswith("_"):
            raise AttributeError(name)
        mock = MagicMock()
        mock.__enter__ = MagicMock(return_value=MagicMock())
        mock.__exit__ = MagicMock(return_value=False)
        mock.__iter__ = MagicMock(return_value=iter([MagicMock(), MagicMock()]))
        mock.__call__ = MagicMock(return_value=mock)
        setattr(self, name, mock)
        return mock


def _install_import_mocks():
    sys.modules["streamlit"] = _MockStreamlit()

    dotenv = types.ModuleType("dotenv")
    dotenv.load_dotenv = lambda *a, **k: True
    sys.modules["dotenv"] = dotenv

    ibm_pkg = types.ModuleType("ibm_watsonx_ai")
    ibm_foundation = types.ModuleType("ibm_watsonx_ai.foundation_models")

    class _Dummy:
        def __init__(self, *a, **k):
            pass

    ibm_pkg.APIClient = _Dummy
    ibm_pkg.Credentials = _Dummy
    ibm_foundation.ModelInference = _Dummy
    sys.modules["ibm_watsonx_ai"] = ibm_pkg
    sys.modules["ibm_watsonx_ai.foundation_models"] = ibm_foundation

    plotly = types.ModuleType("plotly")
    go_mod = types.ModuleType("plotly.graph_objects")
    px_mod = types.ModuleType("plotly.express")
    for attr in ["Figure", "Scatter", "Bar", "Pie", "Indicator", "Layout"]:
        setattr(go_mod, attr, MagicMock())
    for attr in ["line_polar", "bar", "pie", "scatter", "line", "imshow"]:
        setattr(px_mod, attr, MagicMock())
    plotly.graph_objects = go_mod
    plotly.express = px_mod
    sys.modules["plotly"] = plotly
    sys.modules["plotly.graph_objects"] = go_mod
    sys.modules["plotly.express"] = px_mod

    if "pandas" not in sys.modules:
        try:
            import pandas  # noqa: F401
        except Exception:
            sys.modules["pandas"] = types.ModuleType("pandas")


def _load_app_core():
    """Load config + helper functions from app.py without executing UI body."""
    _install_import_mocks()

    source = APP_PATH.read_text(encoding="utf-8")
    # Cut at the session-state / UI boundary so we only evaluate safe definitions.
    marker = "# Session-state initialisation"
    idx = source.find(marker)
    if idx == -1:
        # Fallback: stop before init_state definition.
        idx = source.find("def init_state")
    core_source = source[:idx] if idx != -1 else source

    mod = types.ModuleType("app_core")
    mod.__file__ = str(APP_PATH)
    # Ensure project root is importable for any relative expectations.
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))

    exec(compile(core_source, str(APP_PATH), "exec"), mod.__dict__)
    return mod


app = _load_app_core()


def test_agent_instructions_has_required_identity_and_safety_fields():
    ai = app.AGENT_INSTRUCTIONS
    for key in [
        "agent_name",
        "agent_role",
        "agent_tagline",
        "empathy_level",
        "communication_style",
        "specializations",
        "crisis_resources",
        "safe_messaging_guidelines",
        "crisis_detection",
        "stress_scale_questions",
        "self_care_categories",
        "awareness_topics",
    ]:
        assert key in ai, f"missing AGENT_INSTRUCTIONS key: {key}"

    assert ai["agent_name"] == "Serenity"
    assert isinstance(ai["specializations"], list) and ai["specializations"]
    assert isinstance(ai["crisis_resources"], dict) and ai["crisis_resources"]
    assert isinstance(ai["stress_scale_questions"], list) and len(ai["stress_scale_questions"]) >= 5
    assert isinstance(ai["self_care_categories"], list) and ai["self_care_categories"]
    assert isinstance(ai["awareness_topics"], dict) and ai["awareness_topics"]


def test_detect_crisis_flags_known_crisis_phrases():
    assert app.detect_crisis("I want to kill myself") is True
    assert app.detect_crisis("I feel like there is no reason to live anymore") is True
    assert app.detect_crisis("thinking about self-harm") is True
    assert app.detect_crisis("I CAN'T GO ON like this") is True


def test_detect_crisis_ignores_benign_messages():
    assert app.detect_crisis("I feel stressed about exams") is False
    assert app.detect_crisis("I need tips for better sleep") is False
    assert app.detect_crisis("Feeling a bit anxious today but managing") is False
    assert app.detect_crisis("") is False


def test_build_system_prompt_includes_identity_policies_and_resources():
    prompt = app.build_system_prompt()

    # Identity
    assert "Serenity" in prompt
    assert "Mental Health Awareness & Wellness Educator" in prompt

    # Safety / policy guidance
    assert "NOT a therapist or doctor" in prompt
    assert "Never diagnose or prescribe medication" in prompt
    assert "safe messaging guidelines for suicide and self-harm" in prompt.lower()

    # Crisis resources surfaced
    for region in app.AGENT_INSTRUCTIONS["crisis_resources"]:
        assert region in prompt

    # Specializations included
    assert "Anxiety & Stress Management" in prompt
