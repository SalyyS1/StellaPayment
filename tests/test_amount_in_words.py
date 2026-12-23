import pytest

from utils.utils import vnd2text


@pytest.mark.parametrize("amount, words", [
    (0, "Không đồng"),
    (5, "Năm đồng"),
    (2_000, "Hai nghìn đồng"),
    (10_000, "Mười nghìn đồng"),
    (11_000, "Mười một nghìn đồng"),
    (15_000, "Mười lăm nghìn đồng"),
    (20_000, "Hai mươi nghìn đồng"),
    (21_000, "Hai mươi mốt nghìn đồng"),
    (55_500, "Năm mươi lăm nghìn năm trăm đồng"),
    (100_000, "Một trăm nghìn đồng"),
    (101_000, "Một trăm lẻ một nghìn đồng"),
    (105_000, "Một trăm lẻ năm nghìn đồng"),
    (110_001, "Một trăm mười nghìn không trăm lẻ một đồng"),
    (1_000_000, "Một triệu đồng"),
    (1_005_000, "Một triệu không trăm lẻ năm nghìn đồng"),
    (1_000_015, "Một triệu không trăm mười lăm đồng"),
    (1_234_567, "Một triệu hai trăm ba mươi bốn nghìn năm trăm sáu mươi bảy đồng"),
    (1_000_000_000, "Một tỷ đồng"),
    (2_000_050_000, "Hai tỷ không trăm năm mươi nghìn đồng"),
    (1_000_000_000_000, "Một nghìn tỷ đồng"),
    # The largest number that Discord accepts in a command.
    (9_007_199_254_740_991, "Chín triệu không trăm lẻ bảy nghìn một trăm chín mươi chín tỷ hai trăm năm mươi bốn triệu bảy trăm bốn mươi nghìn chín trăm chín mươi mốt đồng"),
])
def test_amount_in_words(amount, words):
    assert vnd2text(amount) == words
