from backend.api.serializers import hit_out
from backend.domain.models import ConceptScore, ScoreSignal, SearchHit
from backend.services.explain import build_search_reasons, build_signals, build_similar_reasons


def test_build_signals_order_and_rounding():
    signals = build_signals(coarse=0.123456, fine=0.2, title=0.3, manual=0.0, final=0.5)
    assert [item.name for item in signals] == ["coarse", "fine", "title", "manual", "clip", "final"]
    assert signals[0].value == 0.1235
    assert signals[5].value == 0.5


def test_search_reasons_include_concepts_title_tags_and_time():
    reasons = build_search_reasons(
        [ConceptScore("badminton", 0.62), ConceptScore("sport", 0.31)],
        title_score=0.9,
        manual_tags=["badminton"],
        best_time_s=3.2,
        clip_score=0.42,
        label=lambda value: {"badminton": "羽毛球", "sport": "运动"}.get(value, value),
    )
    text = " ".join(reasons)
    assert "羽毛球 0.62" in text
    assert "标题匹配 0.90" in text
    assert "人工标签：羽毛球" in text
    assert "3.2s" in text
    assert "CLIP 语义 0.42" in text


def test_search_reasons_are_empty_when_no_signal():
    reasons = build_search_reasons(
        [], title_score=0.05, manual_tags=[], best_time_s=0.0, label=str
    )
    assert reasons == ()


def test_similar_reasons_include_shared_concepts():
    reasons = build_similar_reasons(
        [ConceptScore("badminton", 0.5)], score=0.42, label=lambda value: "羽毛球"
    )
    assert "共同概念：羽毛球" in " ".join(reasons)
    assert "视觉相似度 0.42" in " ".join(reasons)


def test_hit_out_serializes_signals_and_reasons():
    hit = SearchHit(
        video_id="v1",
        title="demo",
        score=0.5,
        coarse_score=0.4,
        fine_score=0.3,
        duration_s=3.0,
        thumb_url="/t",
        stream_url="/s",
        best_frame_index=1,
        best_time_s=1.2,
        concepts=(ConceptScore("badminton", 0.6),),
        matched_concepts=(ConceptScore("badminton", 0.6),),
        manual_tags=("badminton",),
        text_score=0.7,
        signals=(ScoreSignal("final", 0.5),),
        reasons=("标题匹配 0.70",),
    )
    payload = hit_out(hit)
    assert payload.video_id == "v1"
    assert payload.signals[0].name == "final"
    assert payload.reasons == ["标题匹配 0.70"]
    assert payload.manual_tags == ["badminton"]