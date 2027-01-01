"""What Sound says when sound moves."""
from types import SimpleNamespace

import pytest

from handtop_sound import notify, state


@pytest.fixture
def box(monkeypatch, tmp_path):
    b = SimpleNamespace(shown=[], outputs=[], recording=[])
    monkeypatch.setattr(notify, "STATE", str(tmp_path / "last.json"))
    monkeypatch.setattr(notify.displays, "connected", lambda: ("K", "SAMSUNG", True))
    monkeypatch.setattr(notify, "_show", lambda *a: (b.shown.append(a), 7)[1])
    monkeypatch.setattr(notify, "_still_muted", lambda: True)
    monkeypatch.setattr(state, "outputs", lambda _graph, _display: b.outputs)
    monkeypatch.setattr(state, "recording", lambda _graph: b.recording)

    def now(kind, name, quiet=False, recording=(), **more):
        b.shown.clear()
        b.outputs = [state.Item(name, name, kind, 1, active=True, **more)]
        b.recording = list(recording)
        notify.changed(quiet, graph=object())
        return [s[0] for s in b.shown]
    b.now = now
    return b


def test_says_where_sound_plays_once(box):
    assert box.now("speaker", "Handheld speaker", quiet=True) == []           # login
    assert box.now("speaker", "Handheld speaker") == []
    assert box.now("headphones", "Headphones") == ["Sound plays on headphones"]
    assert box.now("headphones", "Headphones") == []
    assert box.now("bluetooth", "QCY C1") == ["Sound plays on QCY C1"]
    assert box.shown[0][2] == 7                                               # in the place of the one before
    assert box.now("speaker", "Handheld speaker") == ["Sound plays on the handheld speaker"]
    assert box.now("display", "SAMSUNG", muted=True) == ["Sound plays on SAMSUNG"]
    assert "Vol+" in box.shown[0][1]


def test_nothing_is_said_about_what_was_there_at_login(box):
    assert box.now("bluetooth", "QCY C1", quiet=True) == [] and box.now("bluetooth", "QCY C1") == []


def test_says_once_which_app_uses_the_headset(box):
    box.now("bluetooth", "QCY C1", quiet=True)
    assert box.now("bluetooth", "QCY C1", recording=["Chromium"]) == []       # still in music mode
    assert box.now("bluetooth", "QCY C1", recording=["Chromium"], call=True) == ["Reduced sound quality"]
    assert box.shown[0][1].startswith("Chromium is using your headset's microphone.")
    assert box.now("bluetooth", "QCY C1", recording=["Chromium", "Audacity"], call=True) == []
    assert box.now("bluetooth", "QCY C1") == []
    assert box.now("bluetooth", "QCY C1", recording=["Audacity"], call=True) == ["Reduced sound quality"]


@pytest.mark.parametrize("names,start", [([], "An app is"), (["A"], "A is"), (["A", "B"], "A and B are"),
                                         (["A", "B", "C"], "3 apps are")])
def test_names_the_apps(names, start):
    assert state.using_microphone(names).startswith(start)


def test_a_broken_file_is_no_problem(box):
    with open(notify.STATE, "w", encoding="utf-8") as f:
        f.write("[")
    assert box.now("speaker", "Handheld speaker") == ["Sound plays on the handheld speaker"]


def test_a_moment_of_silence_between_speaker_and_jack_is_no_mute(monkeypatch):
    said = ["Volume: 0.40 [MUTED]", "Volume: 0.40"]
    monkeypatch.setattr(notify.time, "sleep", lambda _s: None)
    monkeypatch.setattr(notify.subprocess, "run", lambda *_a, **_k: SimpleNamespace(stdout=said.pop(0)))
    assert not notify._still_muted() and said == []
    said += ["Volume: 0.40 [MUTED]"] * 2
    assert notify._still_muted()
