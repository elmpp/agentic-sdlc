import subprocess

from valxel_sdlc import sandbox


def test_a_clone_keeps_the_egress_proxy(monkeypatch, tmp_path):
    # vx-eval TNOTE-FEAT-3: coder sessions reach GitHub only through the egress proxy; the clone
    # replaced git's environment without it, so github.com never resolved.
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy:3128")
    monkeypatch.setenv("NO_PROXY", "localhost")
    seen = []

    def fake_run(cmd, **kw):
        seen.append(kw.get("env") or {})
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr(sandbox.subprocess, "run", fake_run)
    sandbox.clone("o/r", "b", "tok", tmp_path)
    git_envs = [e for e in seen if "GIT_ASKPASS" in e]
    assert git_envs and all(e.get("HTTPS_PROXY") == "http://proxy:3128" and e.get("NO_PROXY") == "localhost"
                            for e in git_envs)
