# -*- coding: utf-8 -*-
"""视觉分析模型回退：默认 Gemini 优先，核心层按「模型不可用」信号自动切换。"""
import pytest

from core.ecommerce import analysis
from core.ecommerce.analysis import (
    DEFAULT_ANALYSIS_MODEL, EcommerceAnalysisError, _model_unavailable, model_candidates,
)


def test_model_candidates_prefers_gemini():
    assert DEFAULT_ANALYSIS_MODEL.startswith('gemini')
    assert model_candidates('gemini-4-neon')[0] == 'gemini-4-neon'
    # 显式候选优先于默认表，且去重保序
    assert model_candidates('b', ('a', 'b', 'c')) == ['b', 'a', 'c']


def test_unavailable_markers():
    assert _model_unavailable(403, 'API Key 所属分组已停用')
    assert _model_unavailable(503, '{"error": "model_not_found"}')
    assert not _model_unavailable(400, 'invalid_duration')
    assert not _model_unavailable(500, '分组已停用')


def test_analyze_stream_falls_back_when_model_unavailable(monkeypatch):
    calls = []

    def fake(base_url, api_key, model, system_prompt, user_prompt, **kwargs):
        calls.append(model)
        if model == 'gemini-4-neon':
            raise EcommerceAnalysisError('API Key 所属分组已停用', 403, 'API Key 所属分组已停用')
        return 'ok', ''

    monkeypatch.setattr(analysis, '_analyze_once', fake)
    assert analysis.analyze_stream('u', 'k', 'gemini-4-neon', 's', 'p') == ('ok', '')
    assert calls == ['gemini-4-neon', 'gemini-4-hydrogen']


def test_no_fallback_after_content_emitted(monkeypatch):
    calls = []

    def fake(base_url, api_key, model, system_prompt, user_prompt, *, on_content=None, **kwargs):
        calls.append(model)
        on_content('半截')
        raise EcommerceAnalysisError('API Key 所属分组已停用', 403, 'API Key 所属分组已停用')

    monkeypatch.setattr(analysis, '_analyze_once', fake)
    with pytest.raises(EcommerceAnalysisError):
        analysis.analyze_stream('u', 'k', 'gemini-4-neon', 's', 'p', on_content=lambda _t: None)
    assert calls == ['gemini-4-neon']
