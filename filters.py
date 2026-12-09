from aiogram.filters import BaseFilter
from aiogram.types import TelegramObject

from database import Database


class RoleFilter(BaseFilter):
    """Foydalanuvchi roli mos kelsa (vrach bo'lsa — tasdiqlangan bo'lsa) o'tkazadi."""

    def __init__(self, *roles: str):
        self.roles = roles

    async def __call__(self, event: TelegramObject, db: Database) -> bool:
        tg_user = getattr(event, "from_user", None)
        if tg_user is None:
            return False
        user = await db.get_user(tg_user.id)
        if not user or user["role"] not in self.roles:
            return False
        return user["status"] == "approved"
