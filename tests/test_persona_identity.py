from ccp.services.autoreply import persona_with_identity

PERSONA = "<!-- persona:begin -->\n你现在不是助手，而是「赛博女友」。\n"


def test_identity_prefix_uses_role_name():
    out = persona_with_identity(PERSONA, "小粉")
    assert out.startswith("你的名字是「小粉」")
    assert out.endswith(PERSONA)
    assert "「小梦」" not in out.split(PERSONA)[0]


def test_missing_role_name_keeps_persona_verbatim():
    assert persona_with_identity(PERSONA, "") == PERSONA
    assert persona_with_identity(PERSONA, "   ") == PERSONA


def test_identity_does_not_touch_persona_body():
    out = persona_with_identity(PERSONA, "小梦")
    assert out[len(out) - len(PERSONA):] == PERSONA
