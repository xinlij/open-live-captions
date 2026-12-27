import re

import pytest

from open_live_captions import qr


def test_error_correction_matches_the_published_example():
    # "HELLO WORLD" at 1-M, the worked example in most QR tutorials.
    data = bytes(
        [32, 91, 11, 120, 209, 114, 220, 77, 67, 64, 236, 17, 236, 17, 236, 17]
    )
    assert list(qr._error_correction(data, 10)) == [
        *(196, 35, 39, 119, 235, 215, 231, 226, 93, 23)
    ]


def test_format_and_version_checksums_match_the_standard():
    assert qr._with_checksum(0, 0b10100110111, 10) ^ 0b101010000010010 == 0x5412
    assert qr._with_checksum(5, 0b10100110111, 10) ^ 0b101010000010010 == 0x40CE
    assert qr._with_checksum(7, 0b1111100100101, 12) == 0x07C94


@pytest.mark.parametrize(
    ("length", "size"), [(1, 21), (14, 21), (15, 25), (106, 41), (107, 45), (180, 53)]
)
def test_the_smallest_code_that_fits_is_used(length, size):
    matrix = qr.encode("a" * length)
    assert len(matrix) == size and all(len(row) == size for row in matrix)


def test_text_that_does_not_fit_is_refused():
    with pytest.raises(ValueError):
        qr.encode("a" * 181)


def test_svg_has_a_quiet_zone():
    image = qr.svg("hi")
    assert 'viewBox="0 0 29 29"' in image
    assert min(int(x) for x in re.findall(r"M(\d+) \d+h1", image)) == 4
