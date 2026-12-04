from karaokeizer.run_ctc_audio_truth_queue import greedy_decode


def test_greedy_decode_collapses_repeats_blanks_and_word_separators() -> None:
    labels = ("-", "A", "B", "|")
    assert greedy_decode([0, 1, 1, 0, 2, 2, 3, 3, 1], labels) == "AB A"
