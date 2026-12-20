"""Generate local Compose and API credentials without touching an existing .env."""

import os
from pathlib import Path
from secrets import token_urlsafe

ROOT = Path(__file__).resolve().parents[1]
GENERATED = {"MYSQL_ROOT_PASSWORD", "MYSQL_PASSWORD", "SECRET_KEY", "MINIO_SECRET_KEY"}


def initialize(root: Path) -> Path:
    template = (root / ".env.example").read_text(encoding="utf-8").splitlines()
    credentials = {key: token_urlsafe(36) for key in GENERATED}
    lines = []
    for line in template:
        key, separator, value = line.partition("=")
        if key in credentials and separator and not value:
            line += credentials.pop(key)
        lines.append(line)
    if credentials:
        raise ValueError("模板缺少待生成的配置项 " + ", ".join(sorted(credentials)))

    target = root / ".env"
    descriptor = os.open(target, os.O_EXCL | os.O_CREAT | os.O_WRONLY, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as destination:
        destination.write("\n".join(lines) + "\n")
    return target


if __name__ == "__main__":
    try:
        print(f"已生成 {initialize(ROOT)}，注册新账号前请配置 Resend。")
    except FileExistsError:
        raise SystemExit(".env 已存在，未做修改。")
