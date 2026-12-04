import argparse
import asyncio
import getpass
import sys
import warnings

from sqlalchemy import delete, func, select

from app.core.config import Settings
from app.db.session import Database
from app.models import AdminSession, AIProvider
from app.services.provider_keys import AIError, cipher, seal, unseal
from app.services.auth import create_admin
from app.services.auth import AuthError, verify_operator
from app.services.acceptance import choose_sample
from app.services.ai import AIService


async def run(command: str) -> None:
    if command == 'accept-provider' and not (sys.stdin.isatty() and sys.stdout.isatty()):
        raise ValueError('真实验收必须使用交互终端，不支持管道、重定向或批量运行。')
    database = Database(Settings.from_env())
    try:
        if command == 'accept-provider':
            name = input('管理员账号：')
            with warnings.catch_warnings():
                warnings.simplefilter('error', getpass.GetPassWarning)
                async with database.sessions() as db:
                    await verify_operator(db, name, getpass.getpass('管理员密码：'))
            await choose_sample(AIService(database.sessions))
            return
        async with database.sessions() as db:
            if command == 'rotate-provider-keys':
                cipher('NEXT_APP_SECRET_KEY')
                async with db.begin():
                    rows = (await db.scalars(select(AIProvider).where(AIProvider.api_key_ciphertext.is_not(None))
                                             .order_by(AIProvider.id).with_for_update())).all()
                    for row in rows:
                        row.api_key_ciphertext = seal(row.id, unseal(row.id, row.api_key_ciphertext), 'NEXT_APP_SECRET_KEY')
                print(f'已重加密 {len(rows)} 个供应商凭据。切换主密钥后再启动应用。')
                return
            if command == 'cleanup-sessions':
                async with db.begin():
                    result = await db.execute(delete(AdminSession).where(AdminSession.expires_at <= func.now()))
                print(f'已清理过期会话：{result.rowcount}')
                return
            if not sys.stdin.isatty():
                raise ValueError('创建管理员需要交互式终端。')
            name = input('管理员账号：')
            with warnings.catch_warnings():
                warnings.simplefilter('error', getpass.GetPassWarning)
                password = getpass.getpass('密码：')
                if password != getpass.getpass('确认密码：'):
                    raise ValueError('两次输入不一致。')
            await create_admin(db, name, password)
            print('管理员账户已创建。')
    finally:
        await database.engine.dispose()


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('command', choices=['create-admin', 'cleanup-sessions', 'rotate-provider-keys', 'accept-provider'])
    try:
        asyncio.run(run(parser.parse_args().command))
    except (ValueError, getpass.GetPassWarning) as exc:
        sys.exit(str(exc))
    except (AIError, AuthError) as exc:
        sys.exit(f'{exc.code}: {exc.message}')
    except (EOFError, KeyboardInterrupt):
        sys.exit('操作中止；若已发送请求，请先核对供应商账单。')
