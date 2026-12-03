from backend.services.enrichment import EnrichmentService
from backend.services.text_signals import TextExtraction


def test_enrichment_status_combinations():
    ok = TextExtraction("ok")
    partial = TextExtraction("partial")
    unavailable = TextExtraction("unavailable")
    failed = TextExtraction("failed")
    assert EnrichmentService._status(ok, ok) == "ok"
    assert EnrichmentService._status(ok, unavailable) == "partial"
    assert EnrichmentService._status(partial, unavailable) == "partial"
    assert EnrichmentService._status(unavailable, unavailable) == "unavailable"
    assert EnrichmentService._status(failed, unavailable) == "failed"
