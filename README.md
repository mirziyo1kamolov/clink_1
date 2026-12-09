# ShifoLink — klinika hamkor vrachlar boti

Aiogram 3, PostgreSQL va Telegram Mini App asosidagi yo'llanma, registratura va bonus boshqaruvi.

## Ishga tushirish

PostgreSQL’da baza yarating (siz `shifolink` bazasini yaratgan bo'lsangiz, bu qadam bajarilgan):

```sql
CREATE DATABASE shifolink;
```

Python 3.11+ muhitida:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

`.env` faylida `BOT_TOKEN`, superadmin Telegram ID lari va PostgreSQL parolini kiriting. Bir nechta ID uchun vergul ishlating; qavsli ro'yxat ham qabul qilinadi:

```dotenv
BOT_TOKEN=BotFather_token
ADMIN_IDS=[123456789, 987654321]
DATABASE_URL=postgresql://postgres:parol@127.0.0.1:5432/shifolink
WEBAPP_URL=https://sizning-domeningiz.uz
API_HOST=0.0.0.0
API_PORT=8000
NOTIFY_STAFF=1
OPENAI_API_KEY=OpenAI_API_key
TRANSCRIPTION_MODEL=gpt-4o-mini-transcribe
```

Bot va API bir jarayonda ishga tushadi; jadvallar va boshlang'ich tekshiruv turlari birinchi startda yaratiladi:

```bash
python3 main.py
```

Mini App uchun `WEBAPP_URL` ommaga ochiq HTTPS domeniga qarashi va BotFather’da botning Mini App URL’i sifatida ko'rsatilishi kerak. Domeningizda Nginx yoki boshqa TLS reverse proxy’ni `API_PORT` portiga yo'naltiring. URL sozlanmaganida oddiy Telegram bot ishlaydi, Mini App tugmasi ko'rinmaydi.

## Rollar va imkoniyatlar

- **Hamkor vrach:** botda ariza qoldiradi, admin tasdiqlaydi; yangi yo'llanma yuboradi, o'z yo'llanmalarini ko'radi, kutilayotgan yo'llanmani tahrirlaydi/bekor qiladi, statistika va bonus balansini ko'radi.
- **Ovozli yo'llanma:** ism-familiya so'ralganida vrach qisqa Telegram voice yuboradi; OGG ovoz xotirada WAV formatiga aylantirilib `gpt-transcribe` orqali matnga aylantiriladi, vrach natijani tekshirishi/tahrirlashi/tasdiqlashi mumkin, admin/registratorga matnli xabarda boradi. Serverda FFmpeg (`ffmpeg`) o'rnatilgan bo'lishi kerak.
- **Registrator va cheklangan klinika admini:** yangi yo'llanmalar ro'yxati, ism/telefon/ID bo'yicha qidiruv, bugungi yo'llanmalar tarixi; kelgan/kelmagan holatini belgilash va xato belgisini qaytarish. Superadmin cheklangan adminlarni Telegram ID bilan qo'shadi yoki olib tashlaydi.
- **Superadmin** (`SUPERADMIN_IDS`, eski `ADMIN_IDS` ham mos): vrachlarni qo'shish/tasdiqlash/bloklash/qayta faollashtirish; vrach profilida mutaxassislik va ish joyini alohida tahrirlash; registrator va cheklangan klinika adminlarini boshqarish; tekshiruv stavkalari, statistika, Excel va qisman/to'liq to'lov.
- **Mini App:** vrach, registrator/cheklangan admin va superadmin uchun alohida panel; yo'llanma yaratish/tahrirlash, bugungi ro'yxat/qidiruv, status boshqaruvi, superadmin uchun vrachlar, adminlar, moliya, tekshiruv stavkalari va oylik Excel.

Bir xil ism yoki telefon bilan faol yo'llanma mavjud bo'lsa, takroriy yo'llanma rad etiladi. Bonus tasdiqlangan tekshiruv stavkasidan yozuvga biriktiriladi. To'lovlar PostgreSQL transaction ichida qoldiqdan boshlab yo'llanmalarga taqsimlanadi. Telegram Mini App so'rovlarida `initData` HMAC imzosi serverda tekshiriladi; foydalanuvchi roli va faolligi har bir API so'rovida tekshiriladi.

## Asosiy fayllar

- `database.py` — asyncpg/PostgreSQL sxemasi va so'rovlar.
- `webapp.py` — FastAPI API, Telegram Mini App autentifikatsiyasi.
- `web/index.html` — Mini App interfeysi.
- `handlers/` — aiogram bot dialoglari.
- `excel_export.py` — Excel hisobotlar.

Vrach ro'yxatdan o'tganda mutaxassislik va ish joyi alohida so'raladi. Admin orqali qo'shishda ham ikki qiymat alohida kiritiladi. Mavjud vrach profilini ajratib tuzatish uchun **Vrachlar → vrach kartasi → Mutaxassislik / ish joyini tahrirlash** tugmasidan foydalaning. Tasdiqlangan yoki bloklangan vrachlar ro'yxatida tegishli **Bloklash / Qayta ochish** tugmasi ham chiqadi. `workplace` ustuni mavjud PostgreSQL bazasiga botning navbatdagi startida avtomatik qo'shiladi.

## Ishga tushirishdan oldin

PostgreSQL serveri ishlayotganini, `DATABASE_URL` paroli to'g'riligini, bot tokenini va admin Telegram ID’larini tekshiring. Mini App uchun domen HTTPS bo'lishi shart. Avvalgi SQLite bazasidan ma'lumotlar avtomatik ko'chirilmaydi; ushbu versiya PostgreSQL’da yangi sxema ochadi.

Ovozli xabar funksiyasi uchun OpenAI API hisobidan yangi API key yarating va `.env` faylida `OPENAI_API_KEY=...` qatoriga qo'ying. Kalitni chatga, kodga yoki repozitoriyga joylamang; `.env` `.gitignore` bilan himoyalangan. Ovozli xabar transkripsiya qilish uchun OpenAI API’ga yuboriladi va API hisobingizda sarf bo'lishi mumkin. Kalit bo'lmasa, matnli yo'llanma ishlashda davom etadi, ovozli kiritishga sozlama haqida xabar chiqadi.

Kalit chat yoki boshqa ommaviy joyda yuborilgan bo'lsa, uni OpenAI platformasida bekor qiling va yangisini yarating. Bu loyihada oshkor bo'lgan kalit ataylab `.env` ga ko'chirilmagan.
