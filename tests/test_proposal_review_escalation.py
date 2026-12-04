from karaokeizer.build_proposal_review_escalation import build_queue


def test_only_review_required_proposals_are_escalated() -> None:
    source = {"jobs": [
        {"track": 1, "region_index": region, "window_index": 1, "model": "base.en", "id": str(region)}
        for region in (1, 2)
    ]}
    proposals = {"proposals": [
        {"track": 1, "region_index": 1, "status": "ready_for_candidate_merge"},
        {"track": 1, "region_index": 2, "status": "requires_bounded_review"},
    ]}
    queue = build_queue(source, proposals, "large-v3")
    assert queue["selected_region_count"] == 1
    assert queue["job_count"] == 1
    assert queue["jobs"][0]["region_index"] == 2
