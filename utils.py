import html
import logging
import re
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from aiogram.exceptions import TelegramBadRequest

TZ = ZoneInfo("Asia/Tashkent")
FMT = "%Y-%m-%d %H:%M:%S"

STATUS_LABEL = {
    "pending": "⏳ Kutilmoqda",
    "arrived": "✅ Keldi",
    "absent": "❌ Kelmadi",
    "cancelled": "↩️ Bekor qilindi",
}
STATUS_ICON = {"pending": "⏳", "arrived": "✅", "absent": "❌", "cancelled": "↩️"}


def now() -> datetime:
    return datetime.now(TZ)


def now_str() -> str:
    return now().strftime(FMT)


def esc(value) -> str:
    if value is None or value == "":
        return "—"
    return html.escape(str(value))


def money(n) -> str:
    return f"{int(n or 0):,}".replace(",", " ") + " so'm"


def parse_amount(text: str):
    digits = re.sub(r"\D", "", text or "")
    return int(digits) if digits else None


def short(text: str, n: int = 60) -> str:
    text = str(text)
    return text if len(text) <= n else text[: n - 1] + "…"


def period_range(period: str):
    """(start, end, label) — end ixtiyoriy emas (exclusive)."""
    today = now().replace(hour=0, minute=0, second=0, microsecond=0)
    if period == "today":
        start, label = today, "Bugun"
    elif period == "week":
        start, label = today - timedelta(days=today.weekday()), "Shu hafta"
    elif period == "month":
        start, label = today.replace(day=1), "Shu oy"
    else:
        start, label = datetime(2000, 1, 1, tzinfo=TZ), "Butun davr"
    end = today + timedelta(days=1)
    return start.strftime(FMT), end.strftime(FMT), label


async def safe_send(bot, chat_id, text, **kwargs) -> bool:
    try:
        await bot.send_message(chat_id, text, **kwargs)
        return True
    except Exception as e:  # bloklagan, topilmadi va h.k.
        logging.warning("Xabar yuborilmadi (%s): %s", chat_id, e)
        return False


async def safe_edit(message, text, reply_markup=None):
    try:
        await message.edit_text(text, reply_markup=reply_markup)
    except TelegramBadRequest as e:
        if "not modified" not in str(e):
            raise


def referral_card(r: dict) -> str:
    lines = [
        f"📄 <b>Yo'llanma #{r['id']}</b>",
        "",
        f"👤 Bemor: <b>{esc(r['patient_name'])}</b>",
        f"📞 Telefon: {esc(r.get('patient_phone'))}",
        f"🔬 Tekshiruv: <b>{esc(r['exam_name'])}</b>",
        f"🩺 Vrach: {esc(r.get('doctor_name'))} · Mutaxassislik: {esc(r.get('doctor_specialty') or '—')} · Ish joyi: {esc(r.get('doctor_workplace') or '—')}",
        f"🕒 Yuborilgan: {esc(r['created_at'])}",
        f"Holat: {STATUS_LABEL[r['status']]}",
    ]
    if r["status"] == "arrived":
        lines.append(f"💰 Bonus: {money(r['bonus'])}")
    return "\n".join(lines)


def stats_text(title: str, label: str, s: dict) -> str:
    return (
        f"📊 <b>{esc(title)}</b> — {label}\n\n"
        f"📨 Yuborilgan: <b>{s['total']}</b>\n"
        f"✅ Keldi: <b>{s['arrived']}</b>\n"
        f"❌ Kelmadi: <b>{s['absent']}</b>\n"
        f"↩️ Bekor qilindi: <b>{s['cancelled']}</b>\n"
        f"⏳ Kutilmoqda: <b>{s['pending']}</b>\n"
        f"💰 Hisoblangan bonus: <b>{money(s['bonus'])}</b>"
    )
