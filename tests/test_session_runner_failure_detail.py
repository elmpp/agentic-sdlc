import subprocess

from valxel_sdlc.session_runner import _failed


def test_a_failed_git_step_says_which_step_and_why_without_the_token():
    exc = subprocess.CalledProcessError(128, ["git", "-C", "/tmp/x/work/r", "checkout", "-b", "b"],
                                        stderr=b"fatal: https://x-access-token:ghs_SECRET@github.com/o/r: denied")
    out = _failed(exc)
    assert out["ok"] is False and out["detail"]["exit"] == 128
    assert "fatal:" in out["error"] and "git -C" in out["error"]
    assert "ghs_SECRET" not in out["error"] and "/tmp/x" not in out["error"]
