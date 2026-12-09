import math
from datetime import datetime

from aiogram import Bot, F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

import keyboards as kb
from database import Database
from filters import RoleFilter
from states import RegistrarSearch
from utils import esc, money, referral_card, safe_edit, safe_send
from utils import now

router = Router()
router.message.filter(RoleFilter("registrar", "admin", "superadmin"))
router.callback_query.filter(RoleFilter("registrar", "admin", "superadmin"))


async def render_list(db: Database, page: int = 0):
    rows = await db.list_pending()
    if not rows:
        return "✅ Kutilayotgan yo'llanmalar yo'q.", None
    text = f"📋 <b>Kutilayotgan yo'llanmalar: {len(rows)} ta</b>\nBemorni tanlang:"
    return text, kb.pending_kb(rows, page)


@router.message(F.text.in_(kb.button_texts('BTN_PENDING')))
async def pending(message: Message, state: FSMContext, db: Database):
    await state.clear()
    text, markup = await render_list(db)
    await message.answer(text, reply_markup=markup)


@router.callback_query(F.data == "noop")
async def noop(cb: CallbackQuery):
    await cb.answer()


@router.callback_query(F.data.startswith("pg:"))
async def page(cb: CallbackQuery, db: Database):
    text, markup = await render_list(db, int(cb.data.split(":")[1]))
    await safe_edit(cb.message, text, markup)
    await cb.answer()


@router.callback_query(F.data == "bk")
async def back(cb: CallbackQuery, db: Database):
    text, markup = await render_list(db)
    await safe_edit(cb.message, text, markup)
    await cb.answer()


# ---------- qidirish ----------
@router.message(F.text.in_(kb.button_texts('BTN_SEARCH')))
async def search(message: Message, state: FSMContext):
    await state.set_state(RegistrarSearch.query)
    await message.answer("🔍 Bemorning ism yoki familiyasini yozing:", reply_markup=kb.cancel_kb())


@router.message(RegistrarSearch.query, F.text)
async def search_query(message: Message, state: FSMContext, db: Database):
    q = message.text.strip()
    rows = await db.search_referrals(q)
    if not rows:
        await message.answer("😕 Kutilayotganlar orasida bunday bemor topilmadi. Boshqacha yozib ko'ring.")
        return
    await state.clear()
    await message.answer(
            f"🔍 Topildi: <b>{len(rows)} ta</b>",
        reply_markup=kb.pending_kb(rows, paginate=False),
    )

@router.message(F.text.in_(kb.button_texts('BTN_TODAY')))
async def today(message: Message, state: FSMContext, db: Database):
    await state.clear()
    rows = await db.list_today(now().strftime("%Y-%m-%d"))
    if not rows:
        await message.answer("📅 Bugun hali yo'llanma kiritilmagan."); return
    await message.answer(f"📅 Bugun belgilanganlar: {len(rows)} ta", reply_markup=kb.pending_kb(rows, paginate=False))


# ---------- karta ----------
@router.callback_query(F.data.startswith("ref:"))
async def card(cb: CallbackQuery, db: Database):
    ref = await db.get_referral(int(cb.data.split(":")[1]))
    if not ref:
        await cb.answer("Topilmadi", show_alert=True)
        return
    await safe_edit(cb.message, referral_card(ref), kb.ref_card_kb(ref))
    await cb.answer()


# ---------- natijani belgilash ----------
async def _finalize(cb: CallbackQuery, bot: Bot, db: Database, ref_id: int, status: str, type_id=None):
    ref = await db.get_referral(ref_id)
    if not ref or ref["status"] != "pending":
        await cb.answer("Bu yo'llanma allaqachon belgilangan", show_alert=True)
        text, markup = await render_list(db)
        await safe_edit(cb.message, text, markup)
        return

    bonus = 0
    if status == "arrived":
        if type_id is not None:
            et = await db.get_exam_type(type_id)
            await db.set_exam(ref_id, et["id"], et["name"])
            ref["exam_name"] = et["name"]
        else:
            et = await db.get_exam_type(ref["exam_type_id"])
        bonus = et["bonus"]

    if not await db.set_result(ref_id, status, bonus, cb.from_user.id):
        await cb.answer("Bu yo'llanma allaqachon belgilangan", show_alert=True)
        return

    if status == "arrived":
        msg = (
            f"✅ Siz yo'llagan bemor <b>{esc(ref['patient_name'])}</b> "
            f"(<i>{esc(ref['exam_name'])}</i>) tekshiruvdan o'tdi.\n"
            f"💰 Hisoblangan bonus: <b>{money(bonus)}</b>"
        )
    else:
        msg = (
            f"❌ Siz yo'llagan bemor <b>{esc(ref['patient_name'])}</b> "
            f"(<i>{esc(ref['exam_name'])}</i>) klinikaga kelmadi."
        )
    await safe_send(bot, ref["doctor_id"], msg)

    text, markup = await render_list(db)
    await safe_edit(cb.message, text, markup)
    await cb.answer("✅ Belgilandi")


@router.callback_query(F.data.startswith("ok:"))
async def arrived(cb: CallbackQuery, bot: Bot, db: Database):
    ref_id = int(cb.data.split(":")[1])
    ref = await db.get_referral(ref_id)
    if not ref or ref["status"] != "pending":
        await cb.answer("Bu yo'llanma allaqachon belgilangan", show_alert=True)
        return
    if ref["exam_type_id"] is None:
        # vrach o'zi yozgan tekshiruv — bonus uchun haqiqiy turni tanlash kerak
        types = await db.list_exam_types()
        await safe_edit(
            cb.message,
            "🔬 Vrach tekshiruvni o'zi yozgan. Bonus hisoblash uchun <b>haqiqiy turni</b> tanlang:",
            kb.exam_types_kb(types, f"okt:{ref_id}"),
        )
        await cb.answer()
        return
    await _finalize(cb, bot, db, ref_id, "arrived")


@router.callback_query(F.data.startswith("okt:"))
async def arrived_with_type(cb: CallbackQuery, bot: Bot, db: Database):
    _, ref_id, type_id = cb.data.split(":")
    await _finalize(cb, bot, db, int(ref_id), "arrived", int(type_id))


@router.callback_query(F.data.startswith("no:"))
async def absent(cb: CallbackQuery, bot: Bot, db: Database):
    await _finalize(cb, bot, db, int(cb.data.split(":")[1]), "absent")


# ---------- tekshiruv turini o'zgartirish ----------
@router.callback_query(F.data.startswith("ct:"))
async def change_type(cb: CallbackQuery, db: Database):
    ref_id = int(cb.data.split(":")[1])
    types = await db.list_exam_types()
    await safe_edit(cb.message, "🔬 Haqiqiy tekshiruv turini tanlang:", kb.exam_types_kb(types, f"st:{ref_id}"))
    await cb.answer()


@router.callback_query(F.data.startswith("st:"))
async def set_type(cb: CallbackQuery, db: Database):
    _, ref_id, type_id = cb.data.split(":")
    et = await db.get_exam_type(int(type_id))
    await db.set_exam(int(ref_id), et["id"], et["name"])
    ref = await db.get_referral(int(ref_id))
    await safe_edit(cb.message, referral_card(ref), kb.ref_card_kb(ref))
    await cb.answer("Yangilandi")

@router.callback_query(F.data.startswith("undo:"))
async def undo_result(cb: CallbackQuery, bot: Bot, db: Database):
    rid = int(cb.data.split(":")[1])
    ok = await db.correct_result(rid)
    if ok:
        await cb.answer("Holat kutilmoqda holatiga qaytarildi")
        ref = await db.get_referral(rid)
        await safe_send(bot, ref["doctor_id"], f"ℹ️ #{rid} yo'llanma holati registratura tomonidan qaytarildi va qayta ko'rib chiqiladi.")
        await safe_edit(cb.message, referral_card(ref), kb.ref_card_kb(ref))
    else:
        await cb.answer("To'langan bonusli yozuvni qaytarib bo'lmaydi", show_alert=True)
