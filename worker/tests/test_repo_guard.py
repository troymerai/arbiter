"""인증키, 시세, 모델 파일이 커밋에 섞이지 않게 막는다."""

import subprocess

from arbiter.settings import REPO

BANNED = {".parquet", ".gguf", ".safetensors", ".gz", ".zip", ".db", ".dump"}


def _files():
    out = subprocess.run(["git", "ls-files", "-co", "--exclude-standard", "-z"], cwd=REPO, capture_output=True, check=True)
    return [REPO / p for p in out.stdout.decode("utf-8").split("\0") if p and (REPO / p).is_file()]


def test_no_data_or_model_files():
    files = _files()
    assert files
    assert [str(f) for f in files if f.suffix.lower() in BANNED or f.stat().st_size > 3_000_000] == []


def test_no_secret_value_is_in_any_file():
    env = REPO / ".env"
    if not env.exists():
        return
    pairs = [line.split("=", 1) for line in env.read_text(encoding="utf-8").splitlines() if "=" in line]
    secrets = {k.strip(): v.strip().strip("\"'").encode() for k, v in pairs if len(v.strip()) >= 8}
    # 값이 아니라 이름만 보여 준다
    leaked = [(name, str(f.relative_to(REPO))) for f in _files() for name, v in secrets.items() if v in f.read_bytes()]
    assert not leaked


def test_env_example_has_names_only():
    lines = (REPO / ".env.example").read_text(encoding="utf-8").split()
    assert lines and all(line.endswith("=") for line in lines)
