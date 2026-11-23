"""The presentation demo must show a verified bug and a rejected false claim."""

from scripts.demo_pipeline import run_demo


async def test_demo_verifies_the_real_bug_and_rejects_the_false_claim(tmp_path):
    summary = await run_demo(tmp_path)
    assert summary["seeded"]["verified"] == ["cart.total_reflects_quantity"]
    assert summary["clean"]["verified"] == []
    assert summary["clean"]["unresolved"] == ["not_reproduced"]
    report = (tmp_path / "seeded-report.md").read_text()
    assert "[HIGH] Cart total ignores quantity" in report
    assert "demo-password" not in report
