from langfuse._client.propagation import LANGFUSE_TRACE_ID_BAGGAGE_KEY
from opentelemetry import baggage, trace
from opentelemetry import context as otel_context
from opentelemetry.trace import NonRecordingSpan, SpanContext, TraceFlags

from foo_coworkers.observability.tracing import _joined_remote_trace, masked


def test_masked_redacts_strings_at_any_depth_and_keeps_other_values() -> None:
    data = {"query": "password: Hunter2xyz99", "hits": [{"title": "ok", "score": 0.5}], "n": 3, "flag": None}
    assert masked(data, "[x]") == {
        "query": "[x]",
        "hits": [{"title": "ok", "score": 0.5}],
        "n": 3,
        "flag": None,
    }


def test_a_span_under_a_remote_parent_claims_its_trace_so_it_is_not_an_app_root() -> None:
    remote = SpanContext(
        trace_id=0xABC, span_id=0xDEF, is_remote=True, trace_flags=TraceFlags(TraceFlags.SAMPLED)
    )
    token = otel_context.attach(trace.set_span_in_context(NonRecordingSpan(remote)))
    try:
        with _joined_remote_trace():
            assert baggage.get_baggage(LANGFUSE_TRACE_ID_BAGGAGE_KEY) == trace.format_trace_id(0xABC)
        assert baggage.get_baggage(LANGFUSE_TRACE_ID_BAGGAGE_KEY) is None
    finally:
        otel_context.detach(token)


def test_a_span_without_a_remote_parent_leaves_the_baggage_alone() -> None:
    with _joined_remote_trace():
        assert baggage.get_baggage(LANGFUSE_TRACE_ID_BAGGAGE_KEY) is None
