import asyncio
import logging

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import BotCommand
import uvicorn

from config import load_config
from database import Database
from handlers import admin, doctor, registrar, start
from webapp import app as web_app


async def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    config = load_config()

    db = Database(config.database_url)
    await db.connect()
    for superadmin_id in config.superadmin_ids:
        await db.upsert_staff(superadmin_id, "superadmin", "Superadmin")

    bot = Bot(config.bot_token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    dp = Dispatcher(storage=MemoryStorage())
    dp["db"] = db
    dp["config"] = config
    web_app.state.db = db
    web_app.state.bot = bot
    web_app.state.bot_token = config.bot_token

    # Tartib muhim: start (bekor qilish/ro'yxatdan o'tish) birinchi turadi
    dp.include_routers(start.router, doctor.router, registrar.router, admin.router)

    await bot.set_my_commands([
        BotCommand(command="start", description="Boshlash / menyu"),
        BotCommand(command="language", description="Tilni almashtirish / Change language"),
        BotCommand(command="id", description="Mening Telegram ID im"),
    ])

    try:
        await bot.delete_webhook(drop_pending_updates=True)
        server = uvicorn.Server(uvicorn.Config(web_app, host=config.api_host, port=config.api_port, log_level="info"))
        await asyncio.gather(dp.start_polling(bot), server.serve())
    finally:
        await db.close()
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())
