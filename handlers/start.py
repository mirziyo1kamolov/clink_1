from aiogram import Bot, F, Router
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import Message, ReplyKeyboardRemove

import keyboards as kb
from config import Config
from database import Database
from states import DoctorReg
from utils import esc, safe_send
from i18n import tr, language_keyboard

router = Router()


async def show_menu(message: Message, db: Database, config: Config, text: str | None = None):
    lang = await db.get_language(message.from_user.id)
    user = await db.get_user(message.from_user.id)
    if not user or (user["role"] == "doctor" and user["status"] != "approved"):
        await message.answer(tr(lang,'start_prompt'), reply_markup=ReplyKeyboardRemove())
        return
    await message.answer(text or tr(lang,'home'), reply_markup=kb.menu_for_role(user["role"], config.webapp_url, lang))


@router.message(Command("id"))
async def cmd_id(message: Message):
    await message.answer(f"Sizning Telegram ID: <code>{message.from_user.id}</code>")


# Bekor qilish — istalgan holatda ishlaydi
@router.message(F.text.in_(kb.button_texts('BTN_CANCEL')))
async def cancel(message: Message, state: FSMContext, db: Database, config: Config):
    await state.clear()
    await show_menu(message, db, config, tr(await db.get_language(message.from_user.id),'cancelled'))


@router.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext, db: Database, config: Config):
    await state.clear()
    uid = message.from_user.id
    user = await db.get_user(uid)

    # .env dagi adminlar avtomatik admin bo'ladi
    if uid in config.superadmin_ids and (not user or user["role"] != "superadmin"):
        await db.upsert_staff(uid, "superadmin", message.from_user.full_name, message.from_user.username)
        user = await db.get_user(uid)

    await message.answer(tr(await db.get_language(uid), 'language_prompt'), reply_markup=language_keyboard())

@router.message(Command('language'))
async def cmd_language(message: Message, state: FSMContext, db: Database):
    await state.clear()
    await message.answer(tr(await db.get_language(message.from_user.id),'language_prompt'), reply_markup=language_keyboard())

@router.message(F.text.in_(kb.button_texts('BTN_LANGUAGE')))
async def language_button(message: Message, db: Database):
    await message.answer(tr(await db.get_language(message.from_user.id),'language_prompt'), reply_markup=language_keyboard())

@router.callback_query(F.data.startswith('lang:'))
async def choose_language(cb, state: FSMContext, db: Database, config: Config):
    lang = cb.data.split(':',1)[1]
    if lang not in ('uz','ru','en'):
        await cb.answer('Unknown language', show_alert=True); return
    await db.set_language(cb.from_user.id, lang)
    await state.clear()
    await cb.answer()
    await cb.message.edit_reply_markup(reply_markup=None)
    await continue_start(cb.message, state, db, config, lang, cb.from_user.id)

async def continue_start(message: Message, state: FSMContext, db: Database, config: Config, lang: str, uid: int | None = None):
    uid = uid or message.from_user.id
    user = await db.get_user(uid)
    if user is None:
        await state.set_state(DoctorReg.full_name)
        await message.answer(tr(lang,'welcome_new'), reply_markup=ReplyKeyboardRemove())
        return

    if user["role"] == "doctor":
        if user["status"] == "pending":
            await message.answer(tr(lang,'pending_doctor'))
            return
        if user["status"] == "blocked":
            await message.answer(tr(lang,'blocked_doctor'))
            return

    await message.answer(
        tr(lang,'welcome',name=esc(user['full_name'])),
        reply_markup=kb.menu_for_role(user["role"], config.webapp_url, lang),
    )


# ---------- vrach ro'yxatdan o'tishi ----------
@router.message(DoctorReg.full_name, F.text)
async def reg_name(message: Message, state: FSMContext, db: Database):
    name = message.text.strip()
    if len(name.split()) < 2 or len(name) < 5:
        await message.answer(tr(await db.get_language(message.from_user.id),'bad_name'))
        return
    await state.update_data(full_name=name[:80])
    await state.set_state(DoctorReg.phone)
    await message.answer(
        tr(await db.get_language(message.from_user.id),'phone_prompt'),
        reply_markup=kb.contact_kb(await db.get_language(message.from_user.id)),
    )


@router.message(DoctorReg.phone)
async def reg_phone(message: Message, state: FSMContext, db: Database):
    if message.contact:
        phone = message.contact.phone_number
    elif message.text:
        phone = message.text.strip()
        if sum(ch.isdigit() for ch in phone) < 9:
            await message.answer(tr(await db.get_language(message.from_user.id),'bad_phone'))
            return
    else:
        return
    await state.update_data(phone=phone[:30])
    await state.set_state(DoctorReg.specialty)
    await message.answer(
        tr(await db.get_language(message.from_user.id),'specialty_prompt'),
        reply_markup=kb.cancel_kb(await db.get_language(message.from_user.id)),
    )


@router.message(DoctorReg.specialty, F.text)
async def reg_specialty(message: Message, state: FSMContext, db: Database):
    specialty = message.text.strip()
    if len(specialty) < 2:
        await message.answer(tr(await db.get_language(message.from_user.id),'specialty_prompt'))
        return
    await state.update_data(specialty=specialty[:100])
    await state.set_state(DoctorReg.workplace)
    lang = await db.get_language(message.from_user.id)
    await message.answer(tr(lang,'workplace_prompt'), reply_markup=kb.cancel_kb(lang))


@router.message(DoctorReg.workplace, F.text)
async def reg_workplace(message: Message, state: FSMContext, db: Database, bot: Bot):
    data = await state.get_data()
    workplace = message.text.strip()
    if len(workplace) < 2:
        await message.answer(tr(await db.get_language(message.from_user.id),'workplace_prompt'))
        return
    await state.clear()
    uid = message.from_user.id
    spec = data['specialty']
    workplace = workplace[:150]
    await db.create_doctor(uid, data["full_name"], data["phone"], spec, workplace, message.from_user.username)

    await message.answer(
        tr(await db.get_language(uid),'application_sent'),
        reply_markup=ReplyKeyboardRemove(),
    )
    uname = f"@{message.from_user.username}" if message.from_user.username else "—"
    text = (
        "🆕 <b>Yangi vrach so'rovi</b>\n\n"
        f"👤 {esc(data['full_name'])}\n🩺 Mutaxassisligi: {esc(spec)}\n"
        f"🏥 Ish joyi: {esc(workplace)}\n"
        f"📞 {esc(data['phone'])}\n🔗 {esc(uname)}"
    )
    for adm in await db.list_by_role("admin"):
        await safe_send(bot, adm["tg_id"], text, reply_markup=kb.doctor_approve_kb(uid))
