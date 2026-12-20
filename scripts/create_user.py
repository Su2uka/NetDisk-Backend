"""Create an ordinary user directly on the host without an email delivery service."""

import argparse
import asyncio
from getpass import getpass

from pydantic import ValidationError

from core.database import AsyncSessionLocal, engine, init_models
from exceptions import EmailAlreadyRegisteredError
from schemas.user import AccountCredentials
from services.auth_service import auth_service


async def provision(credentials: AccountCredentials) -> None:
    try:
        await init_models()
        async with AsyncSessionLocal.begin() as session:
            await auth_service.create_account(session, credentials)
    finally:
        await engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description="在当前数据库创建普通账号")
    parser.add_argument("email", help="登录邮箱")
    args = parser.parse_args()
    password = getpass("密码（6 到 50 个字符）")
    if password != getpass("确认密码"):
        parser.error("两次密码不一致")
    try:
        credentials = AccountCredentials(email=args.email, password=password)
    except ValidationError:
        parser.error("请检查邮箱格式及密码长度")
    try:
        asyncio.run(provision(credentials))
    except EmailAlreadyRegisteredError:
        parser.error("该邮箱已注册，未修改原账号")
    print(f"已创建普通账号 {credentials.email}")


if __name__ == "__main__":
    main()
