"""Install the bundled synthetic demo on the first local launch."""

import getpass
import sys
from pathlib import Path

from aqp.accounts import create_user, validate_password
from aqp.backup import restore, staging
from aqp.store import audit, connection, migrate


def main() -> None:
    target = Path("data/demo")
    if (target / "aqp.sqlite3").is_file():
        return
    if target.exists():
        raise SystemExit(f"演示目录已存在且缺少数据库，请检查 {target}")
    print("首次使用演示系统，请为本机 admin 设置 12～128 位密码（输入时不会显示字符，输完按回车）。", flush=True)
    read = getpass.getpass if sys.stdin.isatty() else input
    password = read("设置密码: ")
    validate_password(password)
    if password != read("再次输入: "):
        raise ValueError("两次密码不一致")

    archive = Path(__file__).resolve().parents[2] / "demo" / "aqp-demo.zip"
    target.parent.mkdir(exist_ok=True)
    with staging(target.parent) as temp:
        prepared = temp / "demo"
        restore(archive, prepared)
        path = prepared / "aqp.sqlite3"
        migrate(path)
        with connection(path) as db:
            admin = create_user(db, "admin", password, ["platform_admin"])
            db.execute(
                "UPDATE users SET school_full=1,school_view=1 WHERE id=?", (admin,)
            )
            audit(db, admin, "bootstrap", str(admin))
        prepared.rename(target)
    print("模拟档案已就绪，请使用 admin 和刚设置的密码登录。")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, EOFError, OSError) as error:
        sys.exit(str(error))
