"""PostgreSQL persistence layer for the clinic bot and Mini App."""
import re
import asyncpg

from utils import now_str

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
 tg_id BIGINT PRIMARY KEY, role TEXT NOT NULL CHECK(role IN ('doctor','registrar','admin','superadmin')),
 full_name TEXT NOT NULL, phone TEXT, specialty TEXT, workplace TEXT, username TEXT,
 status TEXT NOT NULL DEFAULT 'approved' CHECK(status IN ('pending','approved','blocked')),
 created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS exam_types (
 id BIGSERIAL PRIMARY KEY, name TEXT NOT NULL UNIQUE, bonus BIGINT NOT NULL DEFAULT 0,
 is_active INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS referrals (
 id BIGSERIAL PRIMARY KEY, doctor_id BIGINT NOT NULL REFERENCES users(tg_id),
 patient_name TEXT NOT NULL, patient_phone TEXT, exam_type_id BIGINT REFERENCES exam_types(id),
 exam_name TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','arrived','absent','cancelled')),
 bonus BIGINT NOT NULL DEFAULT 0, created_at TEXT NOT NULL, processed_at TEXT,
 processed_by BIGINT, paid INTEGER NOT NULL DEFAULT 0, paid_at TEXT,
 paid_amount BIGINT NOT NULL DEFAULT 0, voice_transcript TEXT
);
CREATE TABLE IF NOT EXISTS payments (
 id BIGSERIAL PRIMARY KEY, doctor_id BIGINT NOT NULL REFERENCES users(tg_id),
 amount BIGINT NOT NULL CHECK(amount > 0), created_at TEXT NOT NULL, created_by BIGINT NOT NULL
);
CREATE TABLE IF NOT EXISTS user_settings (
 tg_id BIGINT PRIMARY KEY, language TEXT NOT NULL DEFAULT 'uz' CHECK(language IN ('uz','ru','en'))
);
CREATE INDEX IF NOT EXISTS idx_ref_doctor ON referrals(doctor_id, created_at);
CREATE INDEX IF NOT EXISTS idx_ref_status ON referrals(status);
CREATE INDEX IF NOT EXISTS idx_ref_patient_name ON referrals(lower(patient_name));
"""

SEED_EXAMS = [('MRT', 50000), ('KT', 40000), ('UZI', 10000), ('Rentgen', 5000), ('EKG', 5000)]
REF_JOIN = "SELECT r.*, u.full_name AS doctor_name, u.specialty AS doctor_specialty, u.workplace AS doctor_workplace FROM referrals r JOIN users u ON u.tg_id=r.doctor_id "


def _pg(sql: str) -> str:
    i = 0
    def sub(_):
        nonlocal i
        i += 1
        return f"${i}"
    return re.sub(r"\?", sub, sql)


class Database:
    def __init__(self, dsn: str):
        self.dsn = dsn
        self.pool: asyncpg.Pool | None = None

    async def connect(self):
        if not self.dsn:
            raise RuntimeError('DATABASE_URL .env faylida ko\'rsatilmagan')
        self.pool = await asyncpg.create_pool(self.dsn, min_size=1, max_size=10, command_timeout=30)
        async with self.pool.acquire() as c:
            await c.execute(SCHEMA)
            await c.execute("ALTER TABLE users DROP CONSTRAINT IF EXISTS users_role_check")
            await c.execute("ALTER TABLE users ADD CONSTRAINT users_role_check CHECK(role IN ('doctor','registrar','admin','superadmin'))")
            await c.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS workplace TEXT")
            await c.execute("ALTER TABLE referrals DROP CONSTRAINT IF EXISTS referrals_status_check")
            await c.execute("ALTER TABLE referrals ADD CONSTRAINT referrals_status_check CHECK(status IN ('pending','arrived','absent','cancelled'))")
            await c.execute("ALTER TABLE referrals ADD COLUMN IF NOT EXISTS paid_amount BIGINT NOT NULL DEFAULT 0")
            await c.execute("ALTER TABLE referrals ADD COLUMN IF NOT EXISTS voice_transcript TEXT")
            await c.execute("UPDATE referrals SET paid_amount=bonus WHERE paid=1 AND paid_amount=0")
            count = await c.fetchval("SELECT COUNT(*) FROM exam_types")
            if not count:
                await c.executemany("INSERT INTO exam_types(name,bonus) VALUES($1,$2) ON CONFLICT(name) DO NOTHING", SEED_EXAMS)

    async def close(self):
        if self.pool:
            await self.pool.close()

    async def _exec(self, sql, params=()):
        async with self.pool.acquire() as c:
            status = await c.execute(_pg(sql), *params)
        m = re.search(r"(\d+)$", status)
        return type('ExecResult', (), {'rowcount': int(m.group(1)) if m else 0})()

    async def _one(self, sql, params=()):
        async with self.pool.acquire() as c:
            row = await c.fetchrow(_pg(sql), *params)
        return dict(row) if row else None

    async def _all(self, sql, params=()):
        async with self.pool.acquire() as c:
            rows = await c.fetch(_pg(sql), *params)
        return [dict(r) for r in rows]

    async def get_user(self, tg_id):
        return await self._one("SELECT * FROM users WHERE tg_id=?", (tg_id,))

    async def get_language(self, tg_id):
        row = await self._one("SELECT language FROM user_settings WHERE tg_id=?", (tg_id,))
        return row['language'] if row else 'uz'

    async def set_language(self, tg_id, language):
        if language not in ('uz', 'ru', 'en'):
            raise ValueError('Unsupported language')
        await self._exec("INSERT INTO user_settings(tg_id,language) VALUES(?,?) ON CONFLICT(tg_id) DO UPDATE SET language=EXCLUDED.language", (tg_id, language))

    async def create_doctor(self, tg_id, full_name, phone, specialty, workplace, username):
        await self._exec("INSERT INTO users(tg_id,role,full_name,phone,specialty,workplace,username,status,created_at) VALUES(?,'doctor',?,?,?,?,?,'pending',?) ON CONFLICT(tg_id) DO NOTHING", (tg_id, full_name, phone, specialty, workplace, username, now_str()))

    async def add_doctor_by_admin(self, tg_id, full_name, phone, specialty, workplace):
        await self._exec("INSERT INTO users(tg_id,role,full_name,phone,specialty,workplace,status,created_at) VALUES(?,'doctor',?,?,?,?,'approved',?) ON CONFLICT(tg_id) DO UPDATE SET role='doctor',full_name=EXCLUDED.full_name,phone=EXCLUDED.phone,specialty=EXCLUDED.specialty,workplace=EXCLUDED.workplace,status=CASE WHEN users.status='blocked' THEN 'blocked' ELSE 'approved' END", (tg_id,full_name,phone,specialty,workplace,now_str()))

    async def update_doctor_profile(self, tg_id, specialty, workplace):
        await self._exec("UPDATE users SET specialty=?, workplace=? WHERE tg_id=? AND role='doctor'", (specialty, workplace, tg_id))

    async def upsert_staff(self, tg_id, role, full_name, username=None):
        await self._exec("INSERT INTO users(tg_id,role,full_name,username,status,created_at) VALUES(?,?,?,?,'approved',?) ON CONFLICT(tg_id) DO UPDATE SET role=EXCLUDED.role,status='approved',full_name=EXCLUDED.full_name,username=EXCLUDED.username", (tg_id, role, full_name, username, now_str()))

    async def set_status(self, tg_id, status):
        await self._exec("UPDATE users SET status=? WHERE tg_id=?", (status, tg_id))

    async def list_by_role(self, role):
        return await self._all("SELECT * FROM users WHERE role=? AND status='approved' ORDER BY full_name", (role,))

    async def list_doctors(self):
        return await self._all("SELECT * FROM users WHERE role='doctor' ORDER BY CASE status WHEN 'pending' THEN 0 WHEN 'approved' THEN 1 ELSE 2 END, full_name")

    async def delete_user(self, tg_id, role='registrar'):
        await self._exec("DELETE FROM users WHERE tg_id=? AND role=?", (tg_id,role))

    async def list_exam_types(self, active_only=True):
        return await self._all("SELECT * FROM exam_types" + (" WHERE is_active=1" if active_only else "") + " ORDER BY name")

    async def get_exam_type(self, type_id):
        return await self._one("SELECT * FROM exam_types WHERE id=?", (type_id,))

    async def add_exam_type(self, name, bonus):
        row = await self._one("SELECT id,is_active FROM exam_types WHERE lower(name)=lower(?)", (name,))
        if row:
            if row['is_active']: return None
            await self._exec("UPDATE exam_types SET is_active=1,bonus=? WHERE id=?", (bonus,row['id']))
            return row['id']
        row = await self._one("INSERT INTO exam_types(name,bonus) VALUES(?,?) RETURNING id", (name,bonus))
        return row['id']

    async def set_exam_bonus(self, type_id, bonus):
        await self._exec("UPDATE exam_types SET bonus=? WHERE id=?", (bonus,type_id))

    async def deactivate_exam_type(self, type_id):
        await self._exec("UPDATE exam_types SET is_active=0 WHERE id=?", (type_id,))

    async def create_referral(self, doctor_id, patient_name, patient_phone, exam_type_id, exam_name, voice_transcript=None):
        async with self.pool.acquire() as c:
            async with c.transaction():
                await c.execute("SELECT pg_advisory_xact_lock(8203107)")
                duplicate = await c.fetchrow("SELECT id FROM referrals WHERE status IN ('pending','arrived') AND ((NULLIF($1,'') IS NOT NULL AND patient_phone=$1) OR lower(trim(patient_name))=lower(trim($2))) ORDER BY id DESC LIMIT 1", patient_phone or '', patient_name)
                if duplicate: return None
                row = await c.fetchrow("INSERT INTO referrals(doctor_id,patient_name,patient_phone,exam_type_id,exam_name,created_at,voice_transcript) VALUES($1,$2,$3,$4,$5,$6,$7) RETURNING id", doctor_id,patient_name,patient_phone,exam_type_id,exam_name,now_str(),voice_transcript)
                return row['id']

    async def get_referral(self, ref_id):
        return await self._one(REF_JOIN+"WHERE r.id=?", (ref_id,))

    async def list_pending(self):
        return await self._all(REF_JOIN+"WHERE r.status='pending' ORDER BY r.id")

    async def list_today(self, day):
        from datetime import datetime, timedelta
        start=datetime.strptime(day,'%Y-%m-%d')
        end=(start+timedelta(days=1)).strftime('%Y-%m-%d')
        return await self._all(REF_JOIN+"WHERE (r.created_at >= ? AND r.created_at < ?) OR (r.processed_at >= ? AND r.processed_at < ?) ORDER BY r.id DESC", (day+' 00:00:00',end+' 00:00:00',day+' 00:00:00',end+' 00:00:00'))

    async def search_referrals(self, query):
        like=f"%{query}%"
        return await self._all(REF_JOIN+"WHERE r.patient_name ILIKE ? OR r.patient_phone ILIKE ? OR CAST(r.id AS TEXT)=? ORDER BY r.id DESC LIMIT 50", (like,like,query))

    async def update_patient(self, ref_id, name, phone):
        async with self.pool.acquire() as c:
            async with c.transaction():
                await c.execute("SELECT pg_advisory_xact_lock(8203107)")
                duplicate=await c.fetchrow("SELECT id FROM referrals WHERE id<>$1 AND status IN ('pending','arrived') AND ((NULLIF($2,'') IS NOT NULL AND patient_phone=$2) OR lower(trim(patient_name))=lower(trim($3))) LIMIT 1",ref_id,phone or '',name)
                if duplicate:return False
                status=await c.execute("UPDATE referrals SET patient_name=$1,patient_phone=$2 WHERE id=$3 AND status='pending'",name,phone,ref_id)
                return status.endswith(' 1')

    async def cancel_referral(self, ref_id, doctor_id):
        r=await self._exec("UPDATE referrals SET status='cancelled',processed_at=?,processed_by=? WHERE id=? AND doctor_id=? AND status='pending'",(now_str(),doctor_id,ref_id,doctor_id)); return r.rowcount>0

    async def correct_result(self, ref_id):
        r=await self._exec("UPDATE referrals SET status='pending',bonus=0,processed_at=NULL,processed_by=NULL WHERE id=? AND paid_amount=0 AND status IN ('arrived','absent')",(ref_id,)); return r.rowcount>0

    async def list_doctor_referrals(self, doctor_id, limit=15):
        return await self._all("SELECT * FROM referrals WHERE doctor_id=? ORDER BY id DESC LIMIT ?",(doctor_id,limit))

    async def set_exam(self, ref_id, exam_type_id, exam_name):
        await self._exec("UPDATE referrals SET exam_type_id=?,exam_name=? WHERE id=?",(exam_type_id,exam_name,ref_id))

    async def set_result(self, ref_id, status, bonus, processed_by):
        r=await self._exec("UPDATE referrals SET status=?,bonus=?,processed_at=?,processed_by=? WHERE id=? AND status='pending'",(status,bonus,now_str(),processed_by,ref_id)); return r.rowcount>0

    async def doctor_stats(self, doctor_id, start, end):
        rows=await self._all("SELECT status,COUNT(*) AS c,COALESCE(SUM(bonus),0) AS b FROM referrals WHERE doctor_id=? AND created_at>=? AND created_at<? GROUP BY status",(doctor_id,start,end))
        res={'pending':0,'arrived':0,'absent':0,'cancelled':0,'bonus':0}
        for r in rows:
            res[r['status']]=r['c']
            if r['status']=='arrived':res['bonus']=r['b']
        res['total']=res['pending']+res['arrived']+res['absent']+res['cancelled'];return res

    async def all_stats(self,start,end):
        return await self._all("SELECT u.tg_id,u.full_name,u.specialty,u.workplace,COUNT(r.id) AS total,COUNT(*) FILTER(WHERE r.status='arrived') AS arrived,COUNT(*) FILTER(WHERE r.status='absent') AS absent,COUNT(*) FILTER(WHERE r.status='pending') AS pending,COUNT(*) FILTER(WHERE r.status='cancelled') AS cancelled,COALESCE(SUM(r.bonus),0) AS bonus FROM users u JOIN referrals r ON r.doctor_id=u.tg_id AND r.created_at>=? AND r.created_at<? WHERE u.role='doctor' GROUP BY u.tg_id ORDER BY arrived DESC,total DESC",(start,end))

    async def doctor_balance(self,doctor_id):
        return await self._one("SELECT COALESCE(SUM(bonus-paid_amount),0) AS unpaid,COALESCE(SUM(paid_amount),0) AS paid_sum,COUNT(*) FILTER(WHERE paid=0) AS unpaid_count FROM referrals WHERE doctor_id=? AND status='arrived'",(doctor_id,))

    async def unpaid_by_doctor(self):
        return await self._all("SELECT u.tg_id,u.full_name,COUNT(r.id) AS cnt,SUM(r.bonus-r.paid_amount) AS total FROM referrals r JOIN users u ON u.tg_id=r.doctor_id WHERE r.status='arrived' AND r.bonus>r.paid_amount AND r.bonus>0 GROUP BY u.tg_id ORDER BY total DESC")

    async def unpaid_referrals(self,doctor_id):
        return await self._all("SELECT * FROM referrals WHERE doctor_id=? AND status='arrived' AND bonus>paid_amount ORDER BY id DESC",(doctor_id,))

    async def pay_doctor(self,doctor_id,amount,paid_by):
        async with self.pool.acquire() as c:
            async with c.transaction():
                rows=await c.fetch("SELECT id,bonus-paid_amount AS due FROM referrals WHERE doctor_id=$1 AND status='arrived' AND bonus>paid_amount ORDER BY id FOR UPDATE",doctor_id)
                amount=min(amount,sum(r['due'] for r in rows))
                if amount<=0:return 0,0
                remaining,touched=amount,0
                for r in rows:
                    part=min(remaining,r['due'])
                    if part:
                        await c.execute("UPDATE referrals SET paid_amount=paid_amount+$1,paid=CASE WHEN paid_amount+$1>=bonus THEN 1 ELSE 0 END,paid_at=CASE WHEN paid_amount+$1>=bonus THEN $2 ELSE paid_at END WHERE id=$3",part,now_str(),r['id'])
                        remaining-=part;touched+=1
                    if not remaining:break
                await c.execute("INSERT INTO payments(doctor_id,amount,created_at,created_by) VALUES($1,$2,$3,$4)",doctor_id,amount,now_str(),paid_by)
                return touched,amount

    async def export_rows(self,start,end):
        return await self._all("SELECT r.id,r.created_at,u.full_name AS doctor,u.specialty,u.workplace,r.patient_name,r.patient_phone,r.exam_name,r.status,r.bonus,r.paid_amount,(r.bonus-r.paid_amount) AS balance,r.paid,r.paid_at,r.voice_transcript FROM referrals r JOIN users u ON u.tg_id=r.doctor_id WHERE r.created_at>=? AND r.created_at<? ORDER BY r.id",(start,end))

    async def doctor_dashboard(self, doctor_id):
        return await self._one("SELECT COUNT(*) AS total,COUNT(*) FILTER(WHERE status='pending') AS pending,COUNT(*) FILTER(WHERE status='arrived') AS arrived,COUNT(*) FILTER(WHERE status='absent') AS absent,COALESCE(SUM(bonus-paid_amount) FILTER(WHERE status='arrived'),0) AS balance FROM referrals WHERE doctor_id=?",(doctor_id,))
