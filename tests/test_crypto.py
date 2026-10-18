"""crypto.py: token encryption at rest."""

import pytest

from kobo_dash import crypto


def test_round_trip_and_binding():
    ring = crypto.Keyring(crypto.new_key_spec("a1"))
    ctx = crypto.context(1, "https://kf.kobotoolbox.org", "bob_dash")
    kid, blob = ring.encrypt("tok", ctx)
    assert "tok" not in blob and kid == "a1"
    assert ring.decrypt(kid, blob, ctx) == "tok"
    for other in (
        crypto.context(2, "https://kf.kobotoolbox.org", "bob_dash"),
        crypto.context(1, "https://eu.kobotoolbox.org", "bob_dash"),
    ):
        with pytest.raises(crypto.CannotDecrypt):
            ring.decrypt(kid, blob, other)
    with pytest.raises(crypto.CannotDecrypt):
        ring.decrypt(kid, blob[:-2] + "AA", ctx)


def test_rotation():
    old = crypto.new_key_spec("old")
    kid, blob = crypto.Keyring(old).encrypt("tok", "c")
    rotated = crypto.Keyring(f"{crypto.new_key_spec('new')},{old}")
    assert rotated.current == "new"
    assert rotated.decrypt(kid, blob, "c") == "tok"
    with pytest.raises(crypto.CannotDecrypt):
        crypto.Keyring(crypto.new_key_spec("new")).decrypt(kid, blob, "c")


@pytest.mark.parametrize("spec", ["", "nokid", "k1:short", "bad kid!:" + "A" * 43])
def test_bad_specs(spec):
    with pytest.raises(ValueError):
        crypto.Keyring(spec)
