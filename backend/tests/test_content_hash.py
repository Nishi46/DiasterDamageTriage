import unicodedata

from app.domain.content_hash import content_hash, normalize_text

# sha256(b"Tree down" + sha256_hex(b"photo-bytes")), computed independently.
GOLDEN_TEXT_AND_PHOTO = "b099a4b33a8f8795d2f533fdb95bd39cdaf3dfc4d04a5ac95973c198e366fde1"
GOLDEN_TEXT_ONLY = "642898bb2ef88ae41bd89fd238506ad4a19cb5d915bd910ea60bc9411c51dc21"
GOLDEN_EMPTY = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"


def test_golden_vector_text_and_photo() -> None:
    assert content_hash("Tree down", b"photo-bytes", None) == GOLDEN_TEXT_AND_PHOTO


def test_golden_vector_text_only() -> None:
    assert content_hash("Tree down", None, None) == GOLDEN_TEXT_ONLY


def test_whitespace_is_trimmed_and_collapsed() -> None:
    assert content_hash("  Tree\n\ndown ", None, None) == content_hash("Tree down", None, None)


def test_nfc_and_nfd_forms_hash_the_same() -> None:
    nfc = unicodedata.normalize("NFC", "Café flooded")
    nfd = unicodedata.normalize("NFD", "Café flooded")
    assert nfc != nfd
    assert content_hash(nfc, None, None) == content_hash(nfd, None, None)


def test_text_only_photo_only_and_both_all_differ() -> None:
    text_only = content_hash("Tree down", None, None)
    photo_only = content_hash(None, b"photo-bytes", None)
    both = content_hash("Tree down", b"photo-bytes", None)
    assert len({text_only, photo_only, both}) == 3


def test_nothing_at_all_still_hashes() -> None:
    assert content_hash(None, None, None) == GOLDEN_EMPTY
    assert content_hash("   ", None, None) == GOLDEN_EMPTY


def test_audio_changes_the_hash() -> None:
    assert content_hash("Tree down", None, b"audio") != content_hash("Tree down", None, None)


def test_normalize_text() -> None:
    assert normalize_text(None) == ""
    assert normalize_text("\t a \u00a0 b\n") == "a b"
