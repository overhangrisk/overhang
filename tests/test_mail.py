import json

from overhang import mail


def test_card_email_has_unsubscribe_and_levels(tmp_path):
    card = {"card": {"symbol": "WET", "name": "HumidiFi", "overall": "HIGH", "lead": "Foundation tokens unlock.",
                     "signals": [{"key": "unlocks", "name": "Unlocks", "level": "HIGH", "text": "62% of float."},
                                 {"key": "loans", "name": "Loans", "level": "UNKNOWN", "text": "<b>x</b>"}]}}
    (tmp_path / "WET.json").write_text(json.dumps(card))
    subject, html = mail.card_email("wet", tmp_path)
    assert subject == "WET: issuer risk HIGH"
    assert "{{{RESEND_UNSUBSCRIBE_URL}}}" in html
    assert "overhangrisk.com/wet" in html and "Not measured" in html
    assert "<b>x</b>" not in html  # texto escapado


def test_new_emails_uses_hashes_only():
    synced = {mail._hash("a@x.com")}
    assert mail.new_emails(["a@x.com", "b@y.com"], synced) == ["b@y.com"]
    assert all(len(h) == 64 for h in synced)
