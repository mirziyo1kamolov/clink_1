import hashlib
import hmac
import html
import json
import time
from pathlib import Path
from urllib.parse import parse_qsl

from fastapi import FastAPI, Header, HTTPException, Request, Depends
from fastapi.responses import FileResponse
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from database import Database
from utils import now_str

app = FastAPI(title="ShifoLink Clinic Mini App", docs_url=None, redoc_url=None)
WEB_DIR = Path(__file__).parent / "web"


class ReferralIn(BaseModel):
    patient_name: str = Field(min_length=3, max_length=80)
    patient_phone: str | None = Field(default=None, max_length=30)
    exam_type_id: int
    note: str | None = Field(default=None, max_length=300)


class StatusIn(BaseModel):
    status: str
    exam_type_id: int | None = None


class PatientEdit(BaseModel):
    patient_name: str = Field(min_length=3, max_length=80)
    patient_phone: str | None = Field(default=None, max_length=30)


class PaymentIn(BaseModel):
    doctor_id: int
    amount: int = Field(gt=0)

class DoctorIn(BaseModel):
    telegram_id: int
    full_name: str = Field(min_length=3, max_length=80)
    phone: str = Field(max_length=30)
    specialty: str = Field(min_length=2, max_length=100)
    workplace: str = Field(min_length=2, max_length=150)

class ExamIn(BaseModel):
    name: str = Field(min_length=2, max_length=60)
    bonus: int = Field(ge=0)

class StaffIn(BaseModel):
    telegram_id: int
    full_name: str = Field(min_length=2, max_length=80)


def _identity(init_data: str, token: str):
    values = dict(parse_qsl(init_data, keep_blank_values=True))
    received = values.pop("hash", "")
    if not received:
        raise HTTPException(401, "Telegram imzosi topilmadi")
    check = "\n".join(f"{k}={v}" for k, v in sorted(values.items()))
    secret = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
    expected = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, received):
        raise HTTPException(401, "Telegram imzosi noto'g'ri")
    try:
        if time.time() - int(values.get("auth_date", "0")) > 86400:
            raise HTTPException(401, "Mini App sessiyasi eskirgan, qayta oching")
        user = json.loads(values["user"])
        return int(user["id"])
    except (ValueError, KeyError, TypeError, json.JSONDecodeError):
        raise HTTPException(401, "Telegram foydalanuvchisi aniqlanmadi")


async def _actor(request: Request, init_data: str = Header(alias="X-Telegram-Init-Data")):
    uid = _identity(init_data, request.app.state.bot_token)
    user = await request.app.state.db.get_user(uid)
    if not user or user["status"] != "approved":
        raise HTTPException(403, "Profil faol emas yoki tasdiqlanmagan")
    return user


def _require(user, *roles):
    if user["role"] not in roles:
        raise HTTPException(403, "Bu amal uchun ruxsat yo'q")


@app.get("/")
async def index():
    return FileResponse(WEB_DIR / "index.html")


@app.get("/api/me")
async def me(request: Request, user=Depends(_actor)):
    return {"id": user["tg_id"], "name": user["full_name"], "role": user["role"], "specialty": user["specialty"], "workplace": user.get("workplace")}


@app.get("/api/exams")
async def exams(request: Request, user=Depends(_actor)):
    return await request.app.state.db.list_exam_types()


@app.get("/api/dashboard")
async def dashboard(request: Request, user=Depends(_actor)):
    db = request.app.state.db
    if user["role"] == "doctor":
        return await db.doctor_dashboard(user["tg_id"])
    _require(user, "superadmin")
    start = now_str()[:10] + " 00:00:00"
    end = now_str()[:10] + " 23:59:59"
    rows = await db.all_stats(start, end)
    return {"doctors": len(rows), "referrals": sum(r["total"] for r in rows), "arrived": sum(r["arrived"] for r in rows), "pending": sum(r["pending"] for r in rows)}


@app.get("/api/referrals")
async def referrals(request: Request, search: str = "", today: bool = False, user=Depends(_actor)):
    db = request.app.state.db
    if today:
        from utils import now
        rows = await db.list_today(now().strftime('%Y-%m-%d'))
    elif search:
        rows = await db.search_referrals(search)
    elif user["role"] == "doctor":
        rows = await db.list_doctor_referrals(user["tg_id"], 50)
    else:
        rows = await db.list_pending()
    if user["role"] == "doctor":
        rows = [r for r in rows if r["doctor_id"] == user["tg_id"]]
    return rows


@app.post("/api/referrals")
async def create_referral(payload: ReferralIn, request: Request, user=Depends(_actor)):
    _require(user, "doctor")
    db = request.app.state.db
    exam = await db.get_exam_type(payload.exam_type_id)
    if not exam or not exam["is_active"]:
        raise HTTPException(400, "Tekshiruv turi topilmadi")
    rid = await db.create_referral(user["tg_id"], payload.patient_name.strip(), payload.patient_phone, exam["id"], exam["name"])
    if not rid:
        raise HTTPException(409, "Shu bemor bo'yicha faol yo'llanma bor")
    for staff in (await db.list_by_role('registrar') + await db.list_by_role('admin') + await db.list_by_role('superadmin')):
        try:
            await request.app.state.bot.send_message(staff['tg_id'], f"Yangi yo'llanma #{rid}: {html.escape(payload.patient_name.strip())} — {html.escape(exam['name'])}")
        except Exception:
            pass
    return {"id": rid}


@app.patch("/api/referrals/{ref_id}")
async def edit_referral(ref_id: int, payload: PatientEdit, request: Request, user=Depends(_actor)):
    _require(user, "doctor")
    ref = await request.app.state.db.get_referral(ref_id)
    if not ref or ref["doctor_id"] != user["tg_id"] or ref["status"] != "pending":
        raise HTTPException(409, "Bu yo'llanmani tahrirlab bo'lmaydi")
    saved=await request.app.state.db.update_patient(ref_id, payload.patient_name.strip(), payload.patient_phone)
    if not saved: raise HTTPException(409,"Shu bemor ism/telefonida boshqa faol yo'llanma mavjud")
    return {"ok": True}


@app.delete("/api/referrals/{ref_id}")
async def cancel_referral(ref_id: int, request: Request, user=Depends(_actor)):
    _require(user, "doctor")
    if not await request.app.state.db.cancel_referral(ref_id, user["tg_id"]):
        raise HTTPException(409, "Faqat kutilayotgan o'z yo'llanmangizni bekor qila olasiz")
    return {"ok": True}


@app.post("/api/referrals/{ref_id}/status")
async def set_referral_status(ref_id: int, payload: StatusIn, request: Request, user=Depends(_actor)):
    _require(user, "registrar", "admin", "superadmin")
    db = request.app.state.db
    if payload.status == "absent":
        ok = await db.set_result(ref_id, "absent", 0, user["tg_id"])
    elif payload.status == "arrived":
        ref = await db.get_referral(ref_id)
        if not ref or not ref["exam_type_id"]:
            if not payload.exam_type_id: raise HTTPException(400, "Bonus turi tanlanishi kerak")
            et = await db.get_exam_type(payload.exam_type_id)
        else:
            et = await db.get_exam_type(payload.exam_type_id or ref["exam_type_id"])
        if not et: raise HTTPException(400, "Tekshiruv turi topilmadi")
        await db.set_exam(ref_id, et["id"], et["name"])
        ok = await db.set_result(ref_id, "arrived", et["bonus"], user["tg_id"])
    else:
        raise HTTPException(400, "Holat noto'g'ri")
    if not ok: raise HTTPException(409, "Yo'llanma oldin belgilangan")
    ref = await db.get_referral(ref_id)
    await request.app.state.bot.send_message(ref["doctor_id"], f"Yo'llanma #{ref_id}: {html.escape(ref['patient_name'])} — {ref['status']}. Bonus: {ref['bonus']} so'm.")
    return {"ok": True}


@app.post("/api/referrals/{ref_id}/undo")
async def undo_referral(ref_id: int, request: Request, user=Depends(_actor)):
    _require(user, "registrar", "admin", "superadmin")
    if not await request.app.state.db.correct_result(ref_id): raise HTTPException(409, "Holatni qaytarib bo'lmadi")
    return {"ok": True}


@app.get("/api/doctors")
async def doctors(request: Request, user=Depends(_actor)):
    _require(user, "superadmin")
    return await request.app.state.db.list_doctors()


@app.post("/api/doctors/{doctor_id}/status/{status}")
async def doctor_status(doctor_id: int, status: str, request: Request, user=Depends(_actor)):
    _require(user, "superadmin")
    if status not in ("approved", "blocked"): raise HTTPException(400, "Holat noto'g'ri")
    doctor = await request.app.state.db.get_user(doctor_id)
    if not doctor or doctor["role"] != "doctor": raise HTTPException(404, "Vrach topilmadi")
    await request.app.state.db.set_status(doctor_id, status)
    await request.app.state.bot.send_message(doctor_id, "Profilingiz faollashtirildi." if status == "approved" else "Profilingiz bloklandi.")
    return {"ok": True}


@app.get("/api/finance")
async def finance(request: Request, user=Depends(_actor)):
    _require(user, "superadmin")
    return await request.app.state.db.unpaid_by_doctor()


@app.post("/api/payments")
async def payment(payload: PaymentIn, request: Request, user=Depends(_actor)):
    _require(user, "superadmin")
    count, amount = await request.app.state.db.pay_doctor(payload.doctor_id, payload.amount, user["tg_id"])
    if amount <= 0: raise HTTPException(400, "To'lanmagan balans yo'q")
    await request.app.state.bot.send_message(payload.doctor_id, f"Sizga {amount:,} so'm bonus to'landi.".replace(',', ' '))
    return {"count": count, "amount": amount}


@app.post("/api/doctors")
async def add_doctor(payload: DoctorIn, request: Request, user=Depends(_actor)):
    _require(user, "superadmin")
    existing = await request.app.state.db.get_user(payload.telegram_id)
    if existing and existing["role"] != "doctor":
        raise HTTPException(409, "Telegram ID boshqa rolga biriktirilgan")
    await request.app.state.db.add_doctor_by_admin(payload.telegram_id, payload.full_name, payload.phone, payload.specialty, payload.workplace)
    return {"ok": True}


@app.post("/api/exams")
async def add_exam(payload: ExamIn, request: Request, user=Depends(_actor)):
    _require(user, "superadmin")
    exam_id = await request.app.state.db.add_exam_type(payload.name.strip(), payload.bonus)
    if exam_id is None: raise HTTPException(409, "Bunday tekshiruv turi mavjud")
    return {"id": exam_id}


@app.patch("/api/exams/{exam_id}")
async def edit_exam(exam_id: int, payload: ExamIn, request: Request, user=Depends(_actor)):
    _require(user, "superadmin")
    db=request.app.state.db
    exam=await db.get_exam_type(exam_id)
    if not exam: raise HTTPException(404,"Tekshiruv topilmadi")
    await db.set_exam_bonus(exam_id,payload.bonus)
    return {"ok":True}


@app.delete("/api/exams/{exam_id}")
async def delete_exam(exam_id: int, request: Request, user=Depends(_actor)):
    _require(user, "superadmin")
    await request.app.state.db.deactivate_exam_type(exam_id)
    return {"ok":True}


@app.post("/api/registrars")
async def add_registrar(payload: StaffIn, request: Request, user=Depends(_actor)):
    _require(user,"superadmin")
    existing=await request.app.state.db.get_user(payload.telegram_id)
    if existing and existing['role']=='admin': raise HTTPException(409,"Bu foydalanuvchi admin")
    await request.app.state.db.upsert_staff(payload.telegram_id,'registrar',payload.full_name)
    return {"ok":True}


@app.get("/api/registrars")
async def registrars(request: Request, user=Depends(_actor)):
    _require(user,"superadmin")
    return await request.app.state.db.list_by_role('registrar')


@app.get("/api/clinic-admins")
async def clinic_admins(request: Request, user=Depends(_actor)):
    _require(user, "superadmin")
    return await request.app.state.db.list_by_role("admin")


@app.post("/api/clinic-admins")
async def add_clinic_admin(payload: StaffIn, request: Request, user=Depends(_actor)):
    _require(user, "superadmin")
    if payload.telegram_id == user["tg_id"]:
        raise HTTPException(409, "Siz allaqachon superadmin hisoblanasiz")
    existing = await request.app.state.db.get_user(payload.telegram_id)
    if existing and existing["role"] != "admin":
        raise HTTPException(409, "Bu Telegram ID boshqa rolga biriktirilgan")
    await request.app.state.db.upsert_staff(payload.telegram_id, "admin", payload.full_name)
    try:
        await request.app.state.bot.send_message(
            payload.telegram_id,
            "Siz cheklangan klinika admini sifatida qo'shildingiz. Siz faqat bemorlar bo'limlaridan foydalana olasiz. /start ni bosing.",
        )
    except Exception:
        pass
    return {"ok": True}


@app.delete("/api/clinic-admins/{telegram_id}")
async def delete_clinic_admin(telegram_id: int, request: Request, user=Depends(_actor)):
    _require(user, "superadmin")
    await request.app.state.db.delete_user(telegram_id, role="admin")
    return {"ok": True}


@app.get("/api/export")
async def export_report(request: Request, period: str='month', user=Depends(_actor)):
    _require(user,"superadmin")
    from utils import period_range, now
    from excel_export import build_report
    from datetime import datetime
    start,end,label=period_range(period)
    rows=await request.app.state.db.export_rows(start,end)
    if not rows: raise HTTPException(404,'Bu davrda ma’lumot yo‘q')
    name=f"hisobot_{period}_{now().strftime('%Y%m%d')}.xlsx"
    return StreamingResponse(iter([build_report(rows)]),media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',headers={'Content-Disposition':f'attachment; filename="{name}"'})
