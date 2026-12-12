import numpy as np
import pytest

from analizador_makina.musical_key import camelot_name, estimate_key, parse_key, to_camelot


def chord(freqs, secs=10, sr=16000):
    t = np.arange(int(secs * sr)) / sr
    return sum(np.sin(2 * np.pi * f * t) for f in freqs).astype(np.float32) * 0.1


def test_a_minor():
    k, _ = estimate_key([chord([220.0, 261.63, 329.63, 440.0])])
    assert k == "8A"


def test_c_major():
    k, _ = estimate_key([chord([261.63, 329.63, 392.0, 523.25])])
    assert k == "8B"


def test_camelot_table():
    assert to_camelot(9, "minor") == "8A"
    assert to_camelot(0, "major") == "8B"
    assert to_camelot(6, "major") == "2B"
    assert camelot_name("8A").startswith("La menor")


@pytest.mark.parametrize("text,code", [("8a", "8A"), ("Am", "8A"), ("A minor", "8A"), ("La menor", "8A"),
                                       ("F#m", "11A"), ("Do mayor", "8B"), ("Sib menor", "3A"), ("xyz", None)])
def test_parse_key(text, code):
    assert parse_key(text) == code
