from karaokeizer.build_strict_consensus_transcripts import proposal_is_strict


def proposal(**overrides):
    value = {
        "status": "ready_for_candidate_merge",
        "quality": {"pass": True},
        "exact_independent_support": 2,
        "selected_mean_word_probability": 0.8,
    }
    value.update(overrides)
    return value


def test_strict_consensus_requires_independent_high_confidence_support():
    assert proposal_is_strict(proposal())
    assert not proposal_is_strict(proposal(exact_independent_support=1))
    assert not proposal_is_strict(proposal(selected_mean_word_probability=0.54))
    assert not proposal_is_strict(proposal(quality={"pass": False}))
    assert not proposal_is_strict(proposal(status="requires_bounded_review"))
