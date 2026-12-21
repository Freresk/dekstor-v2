from __future__ import annotations

import array

from dekstor_v2.voice.stt import _apply_agc, _rms


def test_agc_lifts_quiet_speech_but_not_silence():
    quiet = array.array("h", [400] * 2000).tobytes()
    gained = _apply_agc(quiet, _rms(quiet))
    assert _rms(gained) > _rms(quiet)
    silent = array.array("h", [0] * 2000).tobytes()
    assert _apply_agc(silent, _rms(silent)) == silent
    loud = array.array("h", [5000] * 2000).tobytes()
    assert _apply_agc(loud, _rms(loud)) == loud
