"""Public capture skill routing uses the default fast recon flow."""

from pathlib import Path


def test_ui_capture_skill_uses_fast_recon_as_external_cwd_default() -> None:
    root = Path(__file__).resolve().parents[1]
    skill = (root / "skills" / "ui-capture" / "SKILL.md").read_text(encoding="utf-8")
    deterministic = skill.index("## Deterministic default")
    manual = skill.index("## Manual and comparison work")
    assert deterministic < manual
    assert (
        'uv run --project "$UI_CLONE_ROOT" --no-dev --frozen python -m ui_clone.fast recon'
        in skill
    )
    assert '"$URL" "$COMPONENT" "$SESSION"' in skill
    assert "never `uv run --directory`" in skill
    assert "$HOME/.config/ui-clone-skills/root" in skill
    assert '"$PLUGIN_ROOT/scripts/..."' in skill
    assert "Standalone success is terminal" in skill
    assert skill.index("**Standalone success is terminal.**") < manual
    assert "Do not run\nthe manual capture commands" in skill
    assert "open another agent-browser session" in skill
    assert "Do not append `| tail`, `| tee`, or\nanother pipeline" in skill
    assert "turn a failed capture into exit 0" in skill
    assert "CAPTURE_STATUS=$?" in skill
    assert 'exit "$CAPTURE_STATUS"' in skill
