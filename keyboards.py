import math

from aiogram.types import (
    InlineKeyboardButton as IB,
    InlineKeyboardMarkup as IM,
    KeyboardButton as KB,
    WebAppInfo,
    ReplyKeyboardMarkup as RM,
)

from utils import STATUS_ICON, money, short
from i18n import tr

# ---------- tugma matnlari ----------
BTN_NEW = "➕ Yangi bemor yo'llash"
BTN_MY_REFS = "📋 Yo'llanmalarim"
BTN_MY_STATS = "📊 Mening statistikam"
BTN_BALANCE = "💰 Mening balansim"

BTN_PENDING = "📋 Kutilayotganlar"
BTN_SEARCH = "🔍 Bemor qidirish"
BTN_TODAY = "📅 Bugun belgilanganlar"

BTN_DOCTORS = "🩺 Vrachlar"
BTN_EXAMS = "💉 Tekshiruvlar"
BTN_REGISTRARS = "👥 Registratorlar"
BTN_STATS = "📊 Statistika"
BTN_FINANCE = "💰 Moliya"
BTN_EXCEL = "📥 Excel hisobot"
BTN_ADMINS = "👤 Klinika adminlari"

BTN_CANCEL = "❌ Bekor qilish"
BTN_SKIP = "⏭ O'tkazib yuborish"

PER_PAGE = 10


def _rm(rows):
    return RM(keyboard=[[KB(text=t) for t in row] for row in rows], resize_keyboard=True)


# ---------- reply klaviaturalar ----------
def _label(key, lang):
    return tr(lang, {'BTN_NEW':'new_referral','BTN_MY_REFS':'my_refs','BTN_MY_STATS':'my_stats','BTN_BALANCE':'balance',
                     'BTN_PENDING':'pending','BTN_SEARCH':'search','BTN_TODAY':'today','BTN_DOCTORS':'doctors',
                     'BTN_EXAMS':'exams','BTN_REGISTRARS':'registrars','BTN_STATS':'stats','BTN_FINANCE':'finance',
                     'BTN_EXCEL':'excel','BTN_ADMINS':'admins','BTN_CANCEL':'cancel','BTN_SKIP':'skip','BTN_LANGUAGE':'language_button'}[key])

def button_texts(key):
    return {tr(lang, {'BTN_NEW':'new_referral','BTN_MY_REFS':'my_refs','BTN_MY_STATS':'my_stats','BTN_BALANCE':'balance',
                     'BTN_PENDING':'pending','BTN_SEARCH':'search','BTN_TODAY':'today','BTN_DOCTORS':'doctors',
                     'BTN_EXAMS':'exams','BTN_REGISTRARS':'registrars','BTN_STATS':'stats','BTN_FINANCE':'finance',
                     'BTN_EXCEL':'excel','BTN_ADMINS':'admins','BTN_CANCEL':'cancel','BTN_SKIP':'skip','BTN_LANGUAGE':'language_button'}[key]) for lang in ('uz','ru','en')}

def doctor_menu(lang='uz'):
    return _rm([[_label('BTN_NEW',lang)], [_label('BTN_MY_REFS',lang), _label('BTN_MY_STATS',lang)], [_label('BTN_BALANCE',lang)]])


def registrar_menu(lang='uz'):
    return _rm([[_label('BTN_PENDING',lang), _label('BTN_SEARCH',lang)], [_label('BTN_TODAY',lang)]])


def admin_menu(lang='uz'):
    """Klinika admini: faqat bemorlar bilan ishlash bo'limlari."""
    return registrar_menu(lang)


def superadmin_menu(lang='uz'):
    return _rm([
        [_label('BTN_PENDING',lang), _label('BTN_SEARCH',lang)], [_label('BTN_TODAY',lang)],
        [_label('BTN_DOCTORS',lang), _label('BTN_EXAMS',lang)],
        [_label('BTN_REGISTRARS',lang), _label('BTN_FINANCE',lang)],
        [_label('BTN_STATS',lang), _label('BTN_EXCEL',lang)], [_label('BTN_ADMINS',lang)],
    ])


def menu_for_role(role: str, webapp_url: str = "", lang: str = 'uz'):
    menu = {"doctor": doctor_menu, "registrar": registrar_menu, "admin": admin_menu,
            "superadmin": superadmin_menu}[role](lang)
    menu.keyboard.append([KB(text=_label('BTN_LANGUAGE', lang))])
    if role != "admin" and webapp_url.startswith("https://"):
        menu.keyboard.append([KB(text=tr(lang,'webapp'), web_app=WebAppInfo(url=webapp_url))])
    return menu


def cancel_kb(lang='uz'):
    return _rm([[_label('BTN_CANCEL',lang)]])


def skip_cancel_kb(lang='uz'):
    return _rm([[_label('BTN_SKIP',lang)], [_label('BTN_CANCEL',lang)]])


def contact_kb(lang='uz'):
    return RM(
        keyboard=[[KB(text=tr(lang,'contact'), request_contact=True)], [KB(text=_label('BTN_CANCEL',lang))]],
        resize_keyboard=True,
    )


# ---------- umumiy inline ----------
def period_kb(prefix: str):
    return IM(inline_keyboard=[[
        IB(text="Bugun", callback_data=f"{prefix}:today"),
        IB(text="Hafta", callback_data=f"{prefix}:week"),
        IB(text="Oy", callback_data=f"{prefix}:month"),
        IB(text="Hammasi", callback_data=f"{prefix}:all"),
    ]])

def voice_transcript_kb(lang='uz'):
    from i18n import tr
    return IM(inline_keyboard=[[
        IB(text=tr(lang,'voice_confirm_button'), callback_data="vname:ok"),
        IB(text=tr(lang,'voice_retry_button'), callback_data="vname:retry"),
    ], [IB(text=tr(lang,'voice_edit_button'), callback_data="vname:edit")]])


def exam_types_kb(types, prefix: str, with_other: bool = False):
    """Har bir tugma: f'{prefix}:{type_id}'."""
    buttons = [IB(text=short(t["name"], 30), callback_data=f"{prefix}:{t['id']}") for t in types]
    rows = [buttons[i:i + 2] for i in range(0, len(buttons), 2)]
    if with_other:
        rows.append([IB(text="✍️ Boshqa (o'zim yozaman)", callback_data=f"{prefix}:other")])
    return IM(inline_keyboard=rows)


# ---------- registratura ----------
def pending_kb(rows, page: int = 0, paginate: bool = True):
    pages = max(1, math.ceil(len(rows) / PER_PAGE))
    page = max(0, min(page, pages - 1))
    chunk = rows[page * PER_PAGE:(page + 1) * PER_PAGE] if paginate else rows[:20]
    kbd = [
        [IB(text=short(f"#{r['id']} {r['patient_name']} · {r['exam_name']}", 58),
            callback_data=f"ref:{r['id']}")]
        for r in chunk
    ]
    if paginate and pages > 1:
        nav = []
        if page > 0:
            nav.append(IB(text="⬅️", callback_data=f"pg:{page - 1}"))
        nav.append(IB(text=f"{page + 1}/{pages}", callback_data="noop"))
        if page < pages - 1:
            nav.append(IB(text="➡️", callback_data=f"pg:{page + 1}"))
        kbd.append(nav)
    return IM(inline_keyboard=kbd)


def ref_card_kb(ref: dict):
    rows = []
    if ref["status"] == "pending":
        rows.append([
            IB(text="✅ Keldi", callback_data=f"ok:{ref['id']}"),
            IB(text="❌ Kelmadi", callback_data=f"no:{ref['id']}"),
        ])
        rows.append([IB(text="🔬 Tekshiruvni o'zgartirish", callback_data=f"ct:{ref['id']}")])
    elif ref["status"] in ("arrived", "absent") and not ref.get("paid_amount", 0):
        rows.append([IB(text="↩️ Xatoni tuzatish", callback_data=f"undo:{ref['id']}")])
    rows.append([IB(text="⬅️ Ro'yxatga", callback_data="bk")])
    return IM(inline_keyboard=rows)

def doctor_ref_kb(ref_id: int):
    return IM(inline_keyboard=[[IB(text="✏️ Tahrirlash", callback_data=f"dedit:{ref_id}"), IB(text="🗑 Bekor qilish", callback_data=f"dcancel:{ref_id}")]])


# ---------- admin: vrachlar ----------
def doctor_approve_kb(doctor_id: int):
    return IM(inline_keyboard=[[
        IB(text="✅ Tasdiqlash", callback_data=f"dset:{doctor_id}:approved"),
        IB(text="⛔ Rad etish", callback_data=f"dset:{doctor_id}:blocked"),
    ]])


def doctors_kb(doctors):
    icon = {"pending": "🆕", "approved": "✅", "blocked": "⛔"}
    rows = []
    for doctor in doctors[:60]:
        row = [IB(text=short(f"{icon[doctor['status']]} {doctor['full_name']}", 42), callback_data=f"doc:{doctor['tg_id']}")]
        if doctor['status'] == 'approved':
            row.append(IB(text="⛔ Bloklash", callback_data=f"dset:{doctor['tg_id']}:blocked"))
        elif doctor['status'] == 'blocked':
            row.append(IB(text="✅ Qayta ochish", callback_data=f"dset:{doctor['tg_id']}:approved"))
        rows.append(row)
    return IM(inline_keyboard=rows)


def doctor_card_kb(doctor: dict):
    rows = []
    did = doctor["tg_id"]
    rows.append([IB(text="✏️ Mutaxassislik / ish joyini tahrirlash", callback_data=f"docedit:{did}")])
    if doctor["status"] == "pending":
        rows.append([
            IB(text="✅ Tasdiqlash", callback_data=f"dset:{did}:approved"),
            IB(text="⛔ Rad etish", callback_data=f"dset:{did}:blocked"),
        ])
    elif doctor["status"] == "approved":
        rows.append([IB(text="⛔ Bloklash", callback_data=f"dset:{did}:blocked")])
    else:
        rows.append([IB(text="✅ Qayta ochish", callback_data=f"dset:{did}:approved")])
    rows.append([IB(text="⬅️ Vrachlar ro'yxati", callback_data="docs")])
    return IM(inline_keyboard=rows)

def doctor_add_kb():
    return IM(inline_keyboard=[[IB(text="➕ Telegram ID orqali vrach qo'shish", callback_data="docadd")]])

def admins_kb(admins):
    rows = [[IB(text=short(f"🗑 {a['full_name']} ({a['tg_id']})", 58), callback_data=f"admremove:{a['tg_id']}")]
            for a in admins]
    rows.append([IB(text="➕ Klinika admini qo'shish", callback_data="admadd")])
    return IM(inline_keyboard=rows)


# ---------- admin: tekshiruv turlari ----------
def exam_admin_kb(types):
    rows = [[IB(text=short(f"{t['name']} — {money(t['bonus'])}", 58), callback_data=f"et:{t['id']}")]
            for t in types]
    rows.append([IB(text="➕ Yangi tur qo'shish", callback_data="etadd")])
    return IM(inline_keyboard=rows)


def exam_card_kb(type_id: int):
    return IM(inline_keyboard=[
        [IB(text="✏️ Bonusni o'zgartirish", callback_data=f"etb:{type_id}")],
        [IB(text="🗑 O'chirish", callback_data=f"etd:{type_id}")],
        [IB(text="⬅️ Orqaga", callback_data="etl")],
    ])


# ---------- admin: registratorlar ----------
def registrars_kb(users):
    rows = [[IB(text=short(f"🗑 {u['full_name']} ({u['tg_id']})", 58), callback_data=f"rgd:{u['tg_id']}")]
            for u in users]
    rows.append([IB(text="➕ Registrator qo'shish", callback_data="rgadd")])
    return IM(inline_keyboard=rows)


def clinic_admins_kb(users, lang='uz'):
    from i18n import tr
    rows = [[IB(text=short(f"🗑 {u['full_name']} · {u['tg_id']}", 58), callback_data=f"cadminrm:{u['tg_id']}")]
            for u in users[:60]]
    rows.append([IB(text=tr(lang,'add_superadmin'), callback_data="superadminadd")])
    return IM(inline_keyboard=rows)


# ---------- admin: moliya ----------
def fin_list_kb(rows):
    return IM(inline_keyboard=[
        [IB(text=short(f"{r['full_name']} — {r['cnt']} ta · {money(r['total'])}", 58),
            callback_data=f"fin:{r['tg_id']}")]
        for r in rows[:60]
    ])


def fin_card_kb(doctor_id: int):
    return IM(inline_keyboard=[
        [IB(text="💸 Qisman / to'liq to'lov", callback_data=f"finpay:{doctor_id}")],
        [IB(text="⬅️ Orqaga", callback_data="finl")],
    ])


def fin_confirm_kb(doctor_id: int):
    return IM(inline_keyboard=[[
        IB(text="✅ Ha, to'landi", callback_data=f"finok:{doctor_id}"),
        IB(text="↩️ Yo'q", callback_data=f"fin:{doctor_id}"),
    ]])
