from aiogram import Bot, F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import BufferedInputFile, CallbackQuery, Message

import keyboards as kb
from database import Database
from config import Config
from excel_export import build_report
from filters import RoleFilter
from states import AddExam, AddRegistrar, AddSuperadmin, EditBonus, AddDoctor, EditDoctorProfile, PartialPayment
from utils import (STATUS_LABEL, esc, money, now, now_str, parse_amount, period_range,
                   referral_card, safe_edit, safe_send)
from i18n import tr

router = Router()
router.message.filter(RoleFilter("superadmin"))
router.callback_query.filter(RoleFilter("superadmin"))


# =====================  VRACHLAR  =====================
async def _doctors_view(db: Database):
    docs = await db.list_doctors()
    if not docs:
        return "Hali vrachlar ro'yxatdan o'tmagan.", None
    return f"🩺 <b>Vrachlar: {len(docs)} ta</b>\n🆕 yangi · ✅ faol · ⛔ bloklangan", kb.doctors_kb(docs)


@router.message(F.text.in_(kb.button_texts('BTN_DOCTORS')))
async def doctors(message: Message, state: FSMContext, db: Database):
    await state.clear()
    text, markup = await _doctors_view(db)
    await message.answer(text, reply_markup=markup)
    await message.answer("Vrachni qo'lda qo'shish:", reply_markup=kb.doctor_add_kb())

@router.callback_query(F.data == "docadd")
async def doctor_add(cb: CallbackQuery, state: FSMContext):
    await state.set_state(AddDoctor.data)
    await cb.message.answer(
        "Vrach ma'lumotlarini vergul bilan, mutaxassislik va ish joyini alohida yuboring:\n"
        "<code>123456789, Ali Valiyev, +998901234567, Nevrolog, 3-son poliklinika</code>",
        reply_markup=kb.cancel_kb(),
    )
    await cb.answer()

@router.message(AddDoctor.data, F.text)
async def doctor_add_save(message: Message, state: FSMContext, db: Database, bot: Bot):
    parts = [p.strip() for p in message.text.split(",")]
    if len(parts) != 5 or not parts[0].isdigit():
        await message.answer("Format: <code>ID, F.I.Sh., telefon, mutaxassislik, ish joyi</code>")
        return
    did = int(parts[0]); existing = await db.get_user(did)
    if existing and existing["role"] != "doctor":
        await message.answer("Bu Telegram ID boshqa rolga biriktirilgan.")
        return
    if existing and existing["status"] == "blocked":
        await message.answer("Bu vrach bloklangan. Uni vrachlar ro'yxatidagi 'Qayta ochish' tugmasi bilan faollashtiring.")
        return
    await state.clear()
    await db.add_doctor_by_admin(did, parts[1][:80], parts[2][:30], parts[3][:100], parts[4][:150])
    await message.answer(f"✅ {parts[1]} faol vrach sifatida qo'shildi.", reply_markup=kb.superadmin_menu())
    await safe_send(bot, did, f"✅ Klinikada hamkor vrach sifatida profilingiz ochildi.\nMutaxassislik: {esc(parts[3])}\nIsh joyi: {esc(parts[4])}\n/start ni bosing.", reply_markup=kb.doctor_menu())


@router.callback_query(F.data == "docs")
async def doctors_cb(cb: CallbackQuery, db: Database):
    text, markup = await _doctors_view(db)
    await safe_edit(cb.message, text, markup)
    await cb.answer()


async def _doctor_card(db: Database, doctor_id: int):
    d = await db.get_user(doctor_id)
    if not d:
        return None, None
    start, end, label = period_range("month")
    s = await db.doctor_stats(doctor_id, start, end)
    b = await db.doctor_balance(doctor_id)
    status = {"pending": "🆕 Tasdiqlanmagan", "approved": "✅ Faol", "blocked": "⛔ Bloklangan"}[d["status"]]
    uname = f"@{d['username']}" if d["username"] else "—"
    text = (
        f"🩺 <b>{esc(d['full_name'])}</b>\n"
        f"Mutaxassislik: {esc(d['specialty'] or '—')}\n"
        f"Ish joyi: {esc(d.get('workplace') or '—')}\n"
        f"📞 {esc(d['phone'])}\n🔗 {esc(uname)}\n"
        f"Holat: {status}\n"
        f"Ro'yxatdan o'tgan: {esc(d['created_at'][:10])}\n\n"
        f"📅 {label}: yuborgan {s['total']}, keldi {s['arrived']}, kelmadi {s['absent']}\n"
        f"💰 To'lanmagan bonus: <b>{money(b['unpaid'])}</b>"
    )
    return text, kb.doctor_card_kb(d)


@router.callback_query(F.data.startswith("doc:"))
async def doctor_card(cb: CallbackQuery, db: Database):
    text, markup = await _doctor_card(db, int(cb.data.split(":")[1]))
    if not text:
        await cb.answer("Topilmadi", show_alert=True)
        return
    await safe_edit(cb.message, text, markup)
    await cb.answer()


@router.callback_query(F.data.startswith("docedit:"))
async def doctor_edit_start(cb: CallbackQuery, state: FSMContext, db: Database):
    did = int(cb.data.split(":")[1])
    d = await db.get_user(did)
    if not d or d["role"] != "doctor":
        await cb.answer("Vrach topilmadi", show_alert=True)
        return
    await state.update_data(doctor_id=did)
    await state.set_state(EditDoctorProfile.specialty)
    await cb.message.answer("Vrachning mutaxassisligini yuboring:", reply_markup=kb.cancel_kb())
    await cb.answer()


@router.message(EditDoctorProfile.specialty, F.text)
async def doctor_edit_specialty(message: Message, state: FSMContext):
    specialty = message.text.strip()
    if not 2 <= len(specialty) <= 100:
        await message.answer("Mutaxassislik 2–100 belgi orasida bo'lsin.")
        return
    await state.update_data(specialty=specialty)
    await state.set_state(EditDoctorProfile.workplace)
    await message.answer("Endi ish joyini alohida yuboring:")


@router.message(EditDoctorProfile.workplace, F.text)
async def doctor_edit_workplace(message: Message, state: FSMContext, db: Database):
    workplace = message.text.strip()
    if not 2 <= len(workplace) <= 150:
        await message.answer("Ish joyi 2–150 belgi orasida bo'lsin.")
        return
    data = await state.get_data()
    did = data["doctor_id"]
    await db.update_doctor_profile(did, data["specialty"], workplace)
    await state.clear()
    text, markup = await _doctor_card(db, did)
    await message.answer("✅ Mutaxassislik va ish joyi alohida saqlandi.")
    await message.answer(text, reply_markup=markup)


@router.callback_query(F.data.startswith("dset:"))
async def doctor_set_status(cb: CallbackQuery, bot: Bot, db: Database):
    _, did, status = cb.data.split(":")
    did = int(did)
    if status not in ("approved", "blocked"):
        await cb.answer("Holat noto'g'ri", show_alert=True)
        return
    d = await db.get_user(did)
    if not d or d["role"] != "doctor":
        await cb.answer("Topilmadi", show_alert=True)
        return
    await db.set_status(did, status)
    if status == "approved":
        doctor_lang = await db.get_language(did)
        await safe_send(bot, did, "✅ Profilingiz tasdiqlandi! Endi bemor yo'llashingiz mumkin.",
                        reply_markup=kb.doctor_menu(doctor_lang))
    else:
        await safe_send(bot, did, "⛔ Profilingiz bloklandi. Savollar bo'lsa klinika administratoriga murojaat qiling.")
    text, markup = await _doctor_card(db, did)
    await safe_edit(cb.message, text, markup)
    await cb.answer("Bajarildi")


# =====================  TEKSHIRUV TURLARI  =====================
async def _exams_view(db: Database):
    types = await db.list_exam_types()
    return "💉 <b>Tekshiruv turlari va vrachga bonus</b>\nO'zgartirish uchun tanlang:", kb.exam_admin_kb(types)


@router.message(F.text.in_(kb.button_texts('BTN_EXAMS')))
async def exams(message: Message, state: FSMContext, db: Database):
    await state.clear()
    text, markup = await _exams_view(db)
    await message.answer(text, reply_markup=markup)


@router.callback_query(F.data == "etl")
async def exams_cb(cb: CallbackQuery, db: Database):
    text, markup = await _exams_view(db)
    await safe_edit(cb.message, text, markup)
    await cb.answer()


@router.callback_query(F.data.startswith("et:"))
async def exam_card(cb: CallbackQuery, db: Database):
    et = await db.get_exam_type(int(cb.data.split(":")[1]))
    if not et:
        await cb.answer("Topilmadi", show_alert=True)
        return
    await safe_edit(cb.message, f"💉 <b>{esc(et['name'])}</b>\nBonus: <b>{money(et['bonus'])}</b>",
                    kb.exam_card_kb(et["id"]))
    await cb.answer()


@router.callback_query(F.data.startswith("etd:"))
async def exam_delete(cb: CallbackQuery, db: Database):
    await db.deactivate_exam_type(int(cb.data.split(":")[1]))
    text, markup = await _exams_view(db)
    await safe_edit(cb.message, text, markup)
    await cb.answer("O'chirildi")


@router.callback_query(F.data == "etadd")
async def exam_add(cb: CallbackQuery, state: FSMContext):
    await state.set_state(AddExam.name)
    await cb.message.answer("✍️ Yangi tekshiruv nomini yozing (masalan: <i>MRT bosh miya</i>):",
                            reply_markup=kb.cancel_kb())
    await cb.answer()


@router.message(AddExam.name, F.text)
async def exam_add_name(message: Message, state: FSMContext):
    name = message.text.strip()
    if len(name) < 2:
        await message.answer("Nom juda qisqa.")
        return
    await state.update_data(name=name[:60])
    await state.set_state(AddExam.bonus)
    await message.answer("💰 Vrachga bonus summasi (so'mda, faqat raqam). Bonus yo'q bo'lsa 0 yozing:")


@router.message(AddExam.bonus, F.text)
async def exam_add_bonus(message: Message, state: FSMContext, db: Database):
    amount = parse_amount(message.text)
    if amount is None:
        await message.answer("Faqat raqam yozing. Masalan: <code>50000</code>")
        return
    data = await state.get_data()
    await state.clear()
    new_id = await db.add_exam_type(data["name"], amount)
    if new_id is None:
        await message.answer("⚠️ Bunday nomli tur allaqachon bor.", reply_markup=kb.superadmin_menu())
    else:
        await message.answer(f"✅ Qo'shildi: <b>{esc(data['name'])}</b> — {money(amount)}",
                             reply_markup=kb.superadmin_menu())
    text, markup = await _exams_view(db)
    await message.answer(text, reply_markup=markup)


@router.callback_query(F.data.startswith("etb:"))
async def exam_edit_bonus(cb: CallbackQuery, state: FSMContext):
    await state.set_state(EditBonus.amount)
    await state.update_data(type_id=int(cb.data.split(":")[1]))
    await cb.message.answer("💰 Yangi bonus summasini yozing (faqat raqam):", reply_markup=kb.cancel_kb())
    await cb.answer()


@router.message(EditBonus.amount, F.text)
async def exam_edit_bonus_value(message: Message, state: FSMContext, db: Database):
    amount = parse_amount(message.text)
    if amount is None:
        await message.answer("Faqat raqam yozing. Masalan: <code>50000</code>")
        return
    data = await state.get_data()
    await state.clear()
    await db.set_exam_bonus(data["type_id"], amount)
    await message.answer(
        f"✅ Bonus yangilandi: {money(amount)}\n<i>Eslatma: yangi stavka faqat keyingi kelgan bemorlarga amal qiladi.</i>",
        reply_markup=kb.superadmin_menu(),
    )
    text, markup = await _exams_view(db)
    await message.answer(text, reply_markup=markup)


# =====================  REGISTRATORLAR  =====================
async def _registrars_view(db: Database):
    users = await db.list_by_role("registrar")
    head = f"👥 <b>Registratorlar: {len(users)} ta</b>\nO'chirish uchun nomini bosing."
    return head, kb.registrars_kb(users)


@router.message(F.text.in_(kb.button_texts('BTN_REGISTRARS')))
async def registrars(message: Message, state: FSMContext, db: Database):
    await state.clear()
    text, markup = await _registrars_view(db)
    await message.answer(text, reply_markup=markup)


@router.callback_query(F.data == "rgadd")
async def registrar_add(cb: CallbackQuery, state: FSMContext):
    await state.set_state(AddRegistrar.data)
    await cb.message.answer(
        "Registratorning <b>Telegram ID</b> sini va ismini yozing:\n"
        "<code>123456789 Dilnoza</code>\n\n"
        "ID ni bilish uchun registrator botga <b>/id</b> yozsin.",
        reply_markup=kb.cancel_kb(),
    )
    await cb.answer()


@router.message(AddRegistrar.data, F.text)
async def registrar_add_data(message: Message, state: FSMContext, db: Database, bot: Bot):
    parts = message.text.strip().split(maxsplit=1)
    if not parts[0].isdigit():
        await message.answer("ID faqat raqamlardan iborat bo'lishi kerak. Masalan: <code>123456789 Dilnoza</code>")
        return
    tg_id = int(parts[0])
    name = parts[1][:60] if len(parts) > 1 else f"Registrator {tg_id}"
    existing = await db.get_user(tg_id)
    if existing and existing["role"] == "admin":
        await message.answer("Bu foydalanuvchi admin.")
        return
    await state.clear()
    await db.upsert_staff(tg_id, "registrar", name)
    await message.answer(f"✅ Registrator qo'shildi: <b>{esc(name)}</b>", reply_markup=kb.superadmin_menu())
    await safe_send(bot, tg_id, "✅ Siz registrator etib tayinlandingiz. /start ni bosing.")
    text, markup = await _registrars_view(db)
    await message.answer(text, reply_markup=markup)


@router.callback_query(F.data.startswith("rgd:"))
async def registrar_delete(cb: CallbackQuery, db: Database):
    await db.delete_user(int(cb.data.split(":")[1]))
    text, markup = await _registrars_view(db)
    await safe_edit(cb.message, text, markup)
    await cb.answer("O'chirildi")


# =====================  CHEKLANGAN KLINIKA ADMINLARI  =====================
async def _clinic_admins_view(db: Database, lang='uz'):
    admins = await db.list_by_role("admin")
    text = (
        f"{tr(lang,'clinic_admins_title',count=len(admins))}\n"
        f"{tr(lang,'clinic_admins_info')}\n"
        f"{tr(lang,'clinic_admins_remove')}\n"
        f"{tr(lang,'clinic_admins_add_hint')}"
    )
    return text, kb.clinic_admins_kb(admins, lang)


@router.message(F.text.in_(kb.button_texts('BTN_ADMINS')))
async def clinic_admins(message: Message, state: FSMContext, db: Database):
    await state.clear()
    text, markup = await _clinic_admins_view(db, await db.get_language(message.from_user.id))
    await message.answer(text, reply_markup=markup)


@router.callback_query(F.data == "cadmins")
async def clinic_admins_list(cb: CallbackQuery, db: Database):
    text, markup = await _clinic_admins_view(db, await db.get_language(cb.from_user.id))
    await safe_edit(cb.message, text, markup)
    await cb.answer()


@router.callback_query(F.data == "superadminadd")
async def superadmin_add_start(cb: CallbackQuery, state: FSMContext, db: Database):
    lang = await db.get_language(cb.from_user.id)
    await state.set_state(AddSuperadmin.data)
    await cb.message.answer(tr(lang,'superadmin_add_prompt'), reply_markup=kb.cancel_kb(lang))
    await cb.answer()


@router.message(AddSuperadmin.data, F.text)
async def superadmin_add_save(message: Message, state: FSMContext, db: Database, bot: Bot, config: Config):
    lang = await db.get_language(message.from_user.id)
    parts = message.text.strip().split(maxsplit=1)
    if not parts or not parts[0].isdigit():
        await message.answer(tr(lang,'superadmin_add_prompt'))
        return
    tg_id = int(parts[0])
    existing = await db.get_user(tg_id)
    if existing and existing['role'] == 'superadmin':
        await message.answer(tr(lang,'superadmin_exists'))
        return
    if existing and existing['role'] != 'admin':
        await message.answer(tr(lang,'superadmin_role_conflict'))
        return
    default_name = existing['full_name'] if existing else f"Superadmin {tg_id}"
    name = (parts[1] if len(parts) > 1 else default_name)[:80]
    await db.upsert_staff(tg_id, "superadmin", name)
    await state.clear()
    await message.answer(tr(lang,'superadmin_added',name=esc(name)), reply_markup=kb.superadmin_menu(lang))
    await safe_send(
        bot, tg_id,
        "✅ Siz ShifoLink tizimiga superadmin sifatida qo‘shildingiz. Barcha boshqaruv bo‘limlari ochiq. /start ni bosing.",
        reply_markup=kb.menu_for_role("superadmin", config.webapp_url, await db.get_language(tg_id)),
    )
    text, markup = await _clinic_admins_view(db, lang)
    await message.answer(text, reply_markup=markup)


@router.callback_query(F.data.startswith("cadminrm:"))
async def clinic_admin_remove(cb: CallbackQuery, bot: Bot, db: Database):
    tg_id = int(cb.data.split(":")[1])
    await db.delete_user(tg_id, role="admin")
    await safe_send(bot, tg_id, "ℹ️ Klinikadagi admin ruxsatingiz olib tashlandi.")
    text, markup = await _clinic_admins_view(db, await db.get_language(cb.from_user.id))
    await safe_edit(cb.message, text, markup)
    await cb.answer("Klinika admini olib tashlandi")


# =====================  STATISTIKA  =====================
@router.message(F.text.in_(kb.button_texts('BTN_STATS')))
async def stats(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("📊 Qaysi davr uchun statistika kerak?", reply_markup=kb.period_kb("astat"))


@router.callback_query(F.data.startswith("astat:"))
async def stats_cb(cb: CallbackQuery, db: Database):
    start, end, label = period_range(cb.data.split(":")[1])
    rows = await db.all_stats(start, end)
    if not rows:
        await safe_edit(cb.message, f"📊 <b>{label}</b>\n\nBu davrda yo'llanma yo'q.", kb.period_kb("astat"))
        await cb.answer()
        return
    total = sum(r["total"] for r in rows)
    arrived = sum(r["arrived"] for r in rows)
    absent = sum(r["absent"] for r in rows)
    pending = sum(r["pending"] for r in rows)
    cancelled = sum(r["cancelled"] for r in rows)
    bonus = sum(r["bonus"] for r in rows)
    lines = [
        f"📊 <b>Klinika statistikasi — {label}</b>\n",
        f"📨 Jami: <b>{total}</b>   ✅ {arrived}   ❌ {absent}   ⏳ {pending}   ↩️ {cancelled}",
        f"💰 Jami bonus: <b>{money(bonus)}</b>\n",
        "<b>Vrachlar bo'yicha</b> (keldi / jami):",
    ]
    for i, r in enumerate(rows[:40], 1):
        lines.append(f"{i}. {esc(r['full_name'])} — <b>{r['arrived']}/{r['total']}</b> · {money(r['bonus'])}")
    await safe_edit(cb.message, "\n".join(lines), kb.period_kb("astat"))
    await cb.answer()


# =====================  MOLIYA  =====================
async def _finance_view(db: Database):
    rows = await db.unpaid_by_doctor()
    if not rows:
        return "✅ To'lanmagan bonuslar yo'q.", None
    total = sum(r["total"] for r in rows)
    text = f"💰 <b>To'lanmagan bonuslar</b>\nJami: <b>{money(total)}</b>\nVrachni tanlang:"
    return text, kb.fin_list_kb(rows)


@router.message(F.text.in_(kb.button_texts('BTN_FINANCE')))
async def finance(message: Message, state: FSMContext, db: Database):
    await state.clear()
    text, markup = await _finance_view(db)
    await message.answer(text, reply_markup=markup)


@router.callback_query(F.data == "finl")
async def finance_cb(cb: CallbackQuery, db: Database):
    text, markup = await _finance_view(db)
    await safe_edit(cb.message, text, markup)
    await cb.answer()


@router.callback_query(F.data.startswith("fin:"))
async def finance_card(cb: CallbackQuery, db: Database):
    did = int(cb.data.split(":")[1])
    d = await db.get_user(did)
    items = await db.unpaid_referrals(did)
    if not d or not items:
        await cb.answer("To'lanmagan bonus yo'q", show_alert=True)
        text, markup = await _finance_view(db)
        await safe_edit(cb.message, text, markup)
        return
    total = sum(i["bonus"]-i["paid_amount"] for i in items)
    lines = [f"💰 <b>{esc(d['full_name'])}</b>", f"To'lanishi kerak: <b>{money(total)}</b> ({len(items)} ta bemor)\n"]
    for i in items[:20]:
        lines.append(f"• #{i['id']} {esc(i['patient_name'])} — {esc(i['exam_name'])} — qoldiq {money(i['bonus']-i['paid_amount'])}")
    if len(items) > 20:
        lines.append(f"… va yana {len(items) - 20} ta")
    await safe_edit(cb.message, "\n".join(lines), kb.fin_card_kb(did))
    await cb.answer()


@router.callback_query(F.data.startswith("finpay:"))
async def finance_pay_confirm(cb: CallbackQuery, state: FSMContext, db: Database):
    did = int(cb.data.split(":")[1])
    d = await db.get_user(did)
    items = await db.unpaid_referrals(did)
    total = sum(i["bonus"]-i["paid_amount"] for i in items)
    await state.set_state(PartialPayment.amount)
    await state.update_data(doctor_id=did)
    await cb.message.answer(f"{esc(d['full_name'])} uchun qolgan balans: <b>{money(total)}</b>. To'langan summani yozing (so'm):", reply_markup=kb.cancel_kb())
    await cb.answer()

@router.message(PartialPayment.amount, F.text)
async def finance_pay_amount(message: Message, state: FSMContext, bot: Bot, db: Database):
    amount = parse_amount(message.text)
    data = await state.get_data(); did = data.get("doctor_id")
    if amount is None or amount <= 0:
        await message.answer("Musbat summani raqam bilan kiriting."); return
    await state.clear()
    count, total = await db.pay_doctor(did, amount, message.from_user.id)
    if count:
        await safe_send(bot, did, f"💰 Sizga {money(total)} bonus to'landi. To'lovlar tarixi balansingizda aks etadi.")
    await message.answer(f"✅ {money(total)} to'lov qayd etildi.", reply_markup=kb.superadmin_menu())


@router.callback_query(F.data.startswith("finok:"))
async def finance_pay(cb: CallbackQuery, bot: Bot, db: Database):
    did = int(cb.data.split(":")[1])
    balance = await db.doctor_balance(did)
    count, total = await db.pay_doctor(did, balance["unpaid"], cb.from_user.id)
    if count:
        await safe_send(bot, did, f"💰 Sizga <b>{count} ta</b> bemor uchun <b>{money(total)}</b> bonus to'landi. Rahmat!")
    await cb.answer(f"✅ {money(total)} to'langan deb belgilandi", show_alert=True)
    text, markup = await _finance_view(db)
    await safe_edit(cb.message, text, markup)


# =====================  EXCEL  =====================
@router.message(F.text.in_(kb.button_texts('BTN_EXCEL')))
async def excel(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("📥 Qaysi davr uchun Excel hisobot kerak?", reply_markup=kb.period_kb("xl"))


@router.callback_query(F.data.startswith("xl:"))
async def excel_cb(cb: CallbackQuery, db: Database):
    period = cb.data.split(":")[1]
    start, end, label = period_range(period)
    rows = await db.export_rows(start, end)
    if not rows:
        await cb.answer("Bu davrda ma'lumot yo'q", show_alert=True)
        return
    data = build_report(rows)
    fname = f"hisobot_{period}_{now().strftime('%Y%m%d_%H%M')}.xlsx"
    await cb.message.answer_document(BufferedInputFile(data, filename=fname), caption=f"📥 Hisobot — {label}")
    await cb.answer()
