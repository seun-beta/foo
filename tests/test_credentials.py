from foo_coworkers.credentials import redact

KEY = "-----BEGIN RSA PRIVATE KEY-----\nMIIEowIBAAKCAQEA\nabc\n-----END RSA PRIVATE KEY-----"


def test_redact_replaces_each_credential_and_keeps_the_rest() -> None:
    text = "vpn reset, my password: Hunter2xyz99 and token ghp_" + "a" * 24 + " still fail"
    assert redact(text, "[x]") == "vpn reset, my [x] and token [x] still fail"


def test_redact_removes_a_whole_private_key_block() -> None:
    assert redact(f"key:\n{KEY}\nthanks", "[x]") == "key:\n[x]\nthanks"


def test_redact_leaves_plain_text_alone() -> None:
    assert redact("the password reset page is at /reset", "[x]") == "the password reset page is at /reset"
