from backend.services.clip import SimpleBertTokenizer


def _vocab(path):
    rows = ["[PAD]", "[UNK]", "[CLS]", "[SEP]", "[的]", "[羽]", "[毛]", "[球]", "playing", "##ball"]
    path.write_text("\n".join(rows), encoding="utf-8")
    return path


def test_tokenizer_adds_special_tokens_and_mask(tmp_path):
    tokenizer = SimpleBertTokenizer(_vocab(tmp_path / "vocab.txt"), max_length=8)
    ids, mask, types = tokenizer.encode("羽毛球")
    assert ids.shape == (1, 8)
    assert ids[0, 0] == 2 and ids[0, 4] == 3
    assert mask.tolist() == [[1, 1, 1, 1, 1, 0, 0, 0]]
    assert types.tolist() == [[0] * 8]


def test_tokenizer_wordpiece_and_truncation(tmp_path):
    tokenizer = SimpleBertTokenizer(_vocab(tmp_path / "vocab.txt"), max_length=6)
    ids, mask, _ = tokenizer.encode("playing football")
    assert ids[0, 1] == 8
    assert ids[0, 2] == 1  # football 被拆成词表外的词
    assert ids.shape[1] == 6
    assert int(mask.sum()) <= 6