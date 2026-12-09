from io import BytesIO
import logging

from aiogram import Bot, F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

import keyboards as kb
from config import Config
from database import Database
from filters import RoleFilter
from states import NewReferral, EditReferral
from utils import STATUS_ICON, esc, money, period_range, safe_edit, safe_send, stats_text
from transcription import TranscriptionError, transcribe_uzbek_voice
from i18n import tr

router = Router()
logger = logging.getLogger(__name__)
router.message.filter(RoleFilter("doctor"))
router.callback_query.filter(RoleFilter("doctor"))


# ---------- yangi yo'llanma ----------
@router.message(F.text.in_(kb.button_texts('BTN_NEW')))
async def new_referral(message: Message, state: FSMContext, db: Database):
    lang = await db.get_language(message.from_user.id)
    await state.clear()
    await state.set_state(NewReferral.patient_name)
    await message.answer(
        tr(lang,'patient_name_prompt'), reply_markup=kb.cancel_kb(lang),
    )


@router.message(NewReferral.patient_name, F.text)
async def got_name(message: Message, state: FSMContext, db: Database):
    name = message.text.strip()
    if len(name) < 3:
        await message.answer(tr(await db.get_language(message.from_user.id),'short_name'))
        return
    await state.update_data(patient_name=name[:80])
    await state.set_state(NewReferral.patient_phone)
    await message.answer(
        tr(await db.get_language(message.from_user.id),'patient_phone_prompt'),
        reply_markup=kb.skip_cancel_kb(await db.get_language(message.from_user.id)),
    )


@router.message(NewReferral.patient_name, F.voice)
async def voice_patient_name(message: Message, state: FSMContext, bot: Bot, config: Config, db: Database):
    lang = await db.get_language(message.from_user.id)
    voice = message.voice
    if voice.duration > 120:
        await message.answer(tr(lang,'voice_too_long'))
        return
    if voice.file_size and voice.file_size > 20 * 1024 * 1024:
        await message.answer(tr(lang,'voice_too_large'))
        return
    if not config.openai_api_key:
        await message.answer(tr(lang,'voice_no_key'))
        return
    await message.answer(tr(lang,'voice_progress'))
    phase = "Telegram file lookup"
    try:
        telegram_file = await bot.get_file(voice.file_id)
        audio = BytesIO()
        phase = "Telegram audio download"
        await bot.download_file(telegram_file.file_path, destination=audio)
        if not audio.getbuffer().nbytes:
            raise TranscriptionError("Telegram voice download returned an empty file")
        phase = "OpenAI transcription request"
        transcript = await transcribe_uzbek_voice(audio.getvalue(), config.openai_api_key, config.transcription_model)
    except TranscriptionError as exc:
        logger.warning("Voice transcription failed at %s: %s", phase, str(exc))
        if phase == "OpenAI transcription request":
            await message.answer(esc(str(exc)))
        else:
            await message.answer(tr(lang,'voice_failed'))
        return
    except Exception:
        logger.exception("Voice processing failed at %s", phase)
        await message.answer(tr(lang,'voice_failed'))
        return
    transcript = transcript.strip()
    if len(transcript) < 3 or len(transcript) > 80:
        await message.answer(tr(lang,'voice_bad_text',text=esc(transcript)))
        return
    await state.update_data(patient_name=transcript, voice_transcript=transcript)
    await state.set_state(NewReferral.confirm_voice_name)
    await message.answer(
        tr(lang,'voice_detected',text=esc(transcript)),
        reply_markup=kb.voice_transcript_kb(lang),
    )


@router.callback_query(NewReferral.confirm_voice_name, F.data == "vname:ok")
async def voice_name_confirm(cb: CallbackQuery, state: FSMContext, db: Database):
    lang = await db.get_language(cb.from_user.id)
    data = await state.get_data()
    if not data.get("voice_transcript"):
        await cb.answer(tr(lang,'voice_missing'), show_alert=True)
        return
    await state.set_state(NewReferral.patient_phone)
    await cb.message.edit_text(tr(lang,'voice_ok'))
    await cb.message.answer(
        "📞 Bemorning telefon raqami (ixtiyoriy). Bilmasangiz o'tkazib yuboring:",
        reply_markup=kb.skip_cancel_kb(),
    )
    await cb.answer()


@router.callback_query(NewReferral.confirm_voice_name, F.data == "vname:retry")
async def voice_name_retry(cb: CallbackQuery, state: FSMContext, db: Database):
    lang = await db.get_language(cb.from_user.id)
    await state.update_data(patient_name=None, voice_transcript=None)
    await state.set_state(NewReferral.patient_name)
    await cb.message.edit_text(tr(lang,'voice_retry'))
    await cb.answer()


@router.callback_query(NewReferral.confirm_voice_name, F.data == "vname:edit")
async def voice_name_edit_start(cb: CallbackQuery, state: FSMContext, db: Database):
    lang = await db.get_language(cb.from_user.id)
    await state.set_state(NewReferral.edit_voice_name)
    await cb.message.edit_text(tr(lang,'voice_edit_prompt'))
    await cb.answer()


@router.message(NewReferral.edit_voice_name, F.text)
async def voice_name_edit_save(message: Message, state: FSMContext, db: Database):
    lang = await db.get_language(message.from_user.id)
    name = message.text.strip()
    if len(name) < 3 or len(name) > 80:
        await message.answer(tr(lang,'bad_name'))
        return
    await state.update_data(patient_name=name, voice_transcript=name)
    await state.set_state(NewReferral.patient_phone)
    await message.answer(
        tr(lang,'patient_phone_prompt'),
        reply_markup=kb.skip_cancel_kb(lang),
    )


@router.message(NewReferral.patient_phone, F.text)
async def got_phone(message: Message, state: FSMContext, db: Database):
    text = message.text.strip()
    phone = None if text in kb.button_texts('BTN_SKIP') else text[:30]
    await state.update_data(patient_phone=phone)
    await state.set_state(NewReferral.exam)
    types = await db.list_exam_types()
    await message.answer(
        tr(await db.get_language(message.from_user.id),'choose_exam'),
        reply_markup=kb.exam_types_kb(types, "exam", with_other=True),
    )


@router.callback_query(NewReferral.exam, F.data.startswith("exam:"))
async def pick_exam(cb: CallbackQuery, state: FSMContext, db: Database, bot: Bot, config: Config):
    value = cb.data.split(":")[1]
    if value == "other":
        await state.set_state(NewReferral.custom_exam)
        await cb.message.edit_text("✍️ Qanday tekshiruv kerakligini yozing (masalan: <i>Bel qismi MRT</i>):")
        await cb.answer()
        return
    et = await db.get_exam_type(int(value))
    if not et or not et["is_active"]:
        await cb.answer("Bu tekshiruv turi topilmadi", show_alert=True)
        return
    await cb.message.edit_text(f"🔬 Tekshiruv: <b>{esc(et['name'])}</b>")
    await _finish(bot, db, config, state, cb.from_user.id, et["id"], et["name"])
    await cb.answer()


@router.message(NewReferral.custom_exam, F.text)
async def custom_exam(message: Message, state: FSMContext, db: Database, bot: Bot, config: Config):
    text = message.text.strip()
    if len(text) < 2:
        await message.answer("Iltimos, tekshiruv nomini yozing.")
        return
    await _finish(bot, db, config, state, message.from_user.id, None, text[:100])


async def _finish(bot: Bot, db: Database, config: Config, state: FSMContext,
                  doctor_id: int, exam_type_id, exam_name: str):
    data = await state.get_data()
    await state.clear()
    lang = await db.get_language(doctor_id)
    if not data.get("patient_name"):
        await bot.send_message(doctor_id, tr(lang,'start_prompt'), reply_markup=kb.doctor_menu(lang))
        return

    ref_id = await db.create_referral(
        doctor_id, data["patient_name"], data.get("patient_phone"), exam_type_id, exam_name,
        data.get("voice_transcript"),
    )
    if ref_id is None:
        await bot.send_message(doctor_id, "⚠️ Shu ism yoki telefon bilan faol yo'llanma bor. Dublikat yaratilmadi; registraturadan mavjud yo'llanmani tekshiring.", reply_markup=kb.doctor_menu(lang))
        return
    await bot.send_message(
        doctor_id,
        tr(lang,'new_ref_saved',id=ref_id,patient=esc(data['patient_name']),exam=esc(exam_name)),
        reply_markup=kb.doctor_menu(lang),
    )

    if config.notify_staff:
        doctor = await db.get_user(doctor_id)
        text = (
            f"🆕 <b>Yangi yo'llanma #{ref_id}</b>\n"
            f"🩺 {esc(doctor['full_name'])}\n"
            f"Mutaxassislik: {esc(doctor['specialty'] or '—')} · Ish joyi: {esc(doctor.get('workplace') or '—')}\n"
            f"👤 {esc(data['patient_name'])}\n"
            f"🔬 {esc(exam_name)}"
        )
        if data.get("voice_transcript"):
            text += f"\n\n🎙 <b>Vrach yuborgan ovozli xabarning matni:</b>\n{esc(data['voice_transcript'])}"
        staff = await db.list_by_role("registrar") + await db.list_by_role("admin")
        for s in staff:
            await safe_send(bot, s["tg_id"], text)


# ---------- mening yo'llanmalarim ----------
@router.message(F.text.in_(kb.button_texts('BTN_MY_REFS')))
async def my_refs(message: Message, state: FSMContext, db: Database):
    await state.clear()
    rows = await db.list_doctor_referrals(message.from_user.id, 15)
    if not rows:
        await message.answer("Hali yo'llanma yubormagansiz.")
        return
    lines = ["📋 <b>Oxirgi yo'llanmalar</b>\n"]
    for r in rows:
        lines.append(
            f"{STATUS_ICON[r['status']]} #{r['id']} <b>{esc(r['patient_name'])}</b> — "
            f"{esc(r['exam_name'])} <i>({r['created_at'][:10]})</i>"
        )
    # Faol yo'llanmalarni o'z egasigina tahrirlashi yoki bekor qilishi mumkin.
    for r in rows:
        if r["status"] == "pending":
            await message.answer(f"#{r['id']} · {esc(r['patient_name'])} — amallar:", reply_markup=kb.doctor_ref_kb(r["id"]))
    await message.answer("\n".join(lines))

@router.callback_query(F.data.startswith("dedit:"))
async def edit_ref_start(cb: CallbackQuery, state: FSMContext, db: Database):
    ref = await db.get_referral(int(cb.data.split(":")[1]))
    if not ref or ref["doctor_id"] != cb.from_user.id or ref["status"] != "pending":
        await cb.answer("Tahrirlash mumkin emas", show_alert=True); return
    await state.set_state(EditReferral.name); await state.update_data(ref_id=ref["id"])
    await cb.message.answer("Bemorning to'g'ri ism-familiyasini yuboring:", reply_markup=kb.cancel_kb()); await cb.answer()

@router.message(EditReferral.name, F.text)
async def edit_ref_name(message: Message, state: FSMContext):
    name = message.text.strip()
    if len(name) < 3: await message.answer("Ism juda qisqa."); return
    await state.update_data(patient_name=name[:80]); await state.set_state(EditReferral.phone)
    await message.answer("Telefonni yuboring yoki '-' deb yozib o'chiring:", reply_markup=kb.cancel_kb())

@router.message(EditReferral.phone, F.text)
async def edit_ref_phone(message: Message, state: FSMContext, db: Database):
    data = await state.get_data(); phone = None if message.text.strip() == "-" else message.text.strip()[:30]
    saved = await db.update_patient(data["ref_id"], data["patient_name"], phone); await state.clear()
    if not saved:
        await message.answer("⚠️ Bu ism yoki telefon bilan boshqa faol yo'llanma bor. Ma'lumot o'zgartirilmadi.", reply_markup=kb.doctor_menu())
        return
    await message.answer("✅ Yo'llanma yangilandi.", reply_markup=kb.doctor_menu())

@router.callback_query(F.data.startswith("dcancel:"))
async def cancel_ref(cb: CallbackQuery, db: Database):
    ok = await db.cancel_referral(int(cb.data.split(":")[1]), cb.from_user.id)
    await cb.answer("Yo'llanma bekor qilindi" if ok else "Bu yo'llanmani bekor qilib bo'lmaydi", show_alert=not ok)


# ---------- statistika ----------
@router.message(F.text.in_(kb.button_texts('BTN_MY_STATS')))
async def my_stats(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("📊 Qaysi davr uchun statistika kerak?", reply_markup=kb.period_kb("dstat"))


@router.callback_query(F.data.startswith("dstat:"))
async def my_stats_cb(cb: CallbackQuery, db: Database):
    period = cb.data.split(":")[1]
    start, end, label = period_range(period)
    s = await db.doctor_stats(cb.from_user.id, start, end)
    await safe_edit(cb.message, stats_text("Mening statistikam", label, s), kb.period_kb("dstat"))
    await cb.answer()


# ---------- balans ----------
@router.message(F.text.in_(kb.button_texts('BTN_BALANCE')))
async def my_balance(message: Message, state: FSMContext, db: Database):
    await state.clear()
    b = await db.doctor_balance(message.from_user.id)
    await message.answer(
        "💰 <b>Mening balansim</b>\n\n"
        f"Olinishi kerak: <b>{money(b['unpaid'])}</b> ({b['unpaid_count']} ta bemor)\n"
        f"Allaqachon to'langan: {money(b['paid_sum'])}"
    )
