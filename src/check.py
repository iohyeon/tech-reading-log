"""커밋할 파일과 커밋 작성자에 비밀값이나 개인정보가 있는지 검사한다. 값은 출력하지 않는다."""
import subprocess
import sys
from pathlib import Path

from safety import ALLOWED_EMAIL, find_sensitive

ROOT = Path(__file__).resolve().parent.parent
BLOCKED_NAMES = (".env", ".pem", ".key", ".p12", ".pfx", "id_rsa", "credentials.json")


def git(*args):
    return subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, check=True).stdout


def main():
    problems = []
    staged = "--staged" in sys.argv
    if staged:
        names = git("diff", "--cached", "--name-only", "--diff-filter=ACMR", "-z")
    else:
        names = git("ls-files", "-z", "--cached", "--others", "--exclude-standard")
    for name in filter(None, names.decode().split("\0")):
        if Path(name).name.startswith(".env") or name.endswith(BLOCKED_NAMES):
            problems.append(f"{name}: 올리면 안 되는 파일 이름")
        if staged:
            text = git("show", f":{name}").decode("utf-8", "replace")
        elif (ROOT / name).is_file():
            text = (ROOT / name).read_text("utf-8", "replace")
        else:
            continue
        if "\0" in text:
            problems.append(f"{name}: 글자가 아닌 파일(사진에는 위치 정보가 남을 수 있음)")
        for kind, pos in find_sensitive(text):
            problems.append(f"{name}:{text.count(chr(10), 0, pos) + 1}: {kind}")
    if staged:
        emails = [git("var", v).decode().split("<")[1].split(">")[0] for v in ("GIT_AUTHOR_IDENT", "GIT_COMMITTER_IDENT")]
    else:
        has_head = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "-q", "--verify", "HEAD"], capture_output=True).returncode == 0
        emails = git("log", "--format=%ae%n%ce").decode().split() if has_head else []
    if any(not ALLOWED_EMAIL.search(e) for e in emails):
        problems.append("커밋 작성자: GitHub 비공개용 이메일이 아님")
    if "--history" in sys.argv:
        # 올렸다가 지운 값과 커밋 메시지까지 본다
        for commit in git("rev-list", "--all").decode().split():
            text = git("show", "--format=%B", "--text", commit).decode("utf-8", "replace")
            problems += [f"커밋 {commit[:8]}: {kind}" for kind in sorted({k for k, _ in find_sensitive(text)})]
    if problems:
        print("\n".join(problems))
        sys.exit("보안 검사 실패")
    print("보안 검사 통과")


if __name__ == "__main__":
    main()
