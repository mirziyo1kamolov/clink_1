"""OpenAI Audio Transcriptions API adapter for Telegram voice notes."""
import asyncio
import re
import aiohttp


class TranscriptionError(Exception):
    pass


async def _telegram_ogg_to_wav(audio: bytes) -> bytes:
    """Convert Telegram OGG/Opus voice bytes to in-memory PCM WAV for transcription."""
    try:
        proc = await asyncio.create_subprocess_exec(
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-i", "pipe:0",
            "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", "-f", "wav", "pipe:1",
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
    except FileNotFoundError as exc:
        raise TranscriptionError("FFmpeg o‘rnatilmagan. Serverda ffmpeg paketini o‘rnating.") from exc
    try:
        wav, err = await asyncio.wait_for(proc.communicate(input=audio), timeout=30)
    except asyncio.TimeoutError as exc:
        proc.kill()
        await proc.communicate()
        raise TranscriptionError("Ovoz faylini tayyorlash vaqti tugadi.") from exc
    if proc.returncode != 0 or not wav:
        raise TranscriptionError("Telegram ovoz faylini WAV formatiga aylantirib bo‘lmadi.")
    if len(wav) > 25 * 1024 * 1024:
        raise TranscriptionError("Tayyor audio API hajm chegarasidan katta. Qisqaroq voice yuboring.")
    return wav


async def transcribe_uzbek_voice(audio: bytes, api_key: str, model: str = "gpt-transcribe") -> str:
    if not api_key:
        raise TranscriptionError("Ovozdan matn qilish uchun OPENAI_API_KEY sozlanmagan.")
    wav_audio = await _telegram_ogg_to_wav(audio)
    form = aiohttp.FormData()
    form.add_field("file", wav_audio, filename="voice.wav", content_type="audio/wav")
    form.add_field("model", model)
    # Uzbek is not accepted as a language code by this endpoint, so omit that field.
    # Match the prompt language to the speech to improve recognition.
    form.add_field(
        "prompt",
        "Bu audio o‘zbek tilida. Faqat bitta bemorning ism-familiyasi aytiladi. "
        "Eshitilgan so‘zlarni o‘zbek lotin yozuvida aynan yozing. Tarjima qilmang, "
        "eshitilmagan so‘zlarni taxmin qilib qo‘shmang.",
    )
    timeout = aiohttp.ClientTimeout(total=120, connect=15)
    try:
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.post(
                "https://api.openai.com/v1/audio/transcriptions",
                data=form,
                headers={"Authorization": f"Bearer {api_key}"},
            ) as response:
                if response.status >= 400:
                    # Keep the useful API error while removing any credential-like strings.
                    try:
                        payload = await response.json(content_type=None)
                        api_error = payload.get("error", {})
                        api_message = api_error.get("message", "") if isinstance(api_error, dict) else ""
                    except (aiohttp.ContentTypeError, ValueError):
                        api_message = ""
                    api_message = str(api_message).replace(api_key, "[redacted]")
                    api_message = re.sub(r"sk-[A-Za-z0-9_-]{12,}", "[redacted]", api_message)
                    api_message = re.sub(r"Bearer\s+\S+", "Bearer [redacted]", api_message, flags=re.IGNORECASE)
                    api_message = api_message[:240].strip()
                    if response.status in (401, 403):
                        detail = "OpenAI API kaliti yaroqsiz yoki ruxsatsiz. OPENAI_API_KEY sozlamasini tekshiring."
                    elif response.status == 429:
                        detail = "OpenAI API limiti yoki balansini tekshiring, keyin qayta urinib ko'ring."
                    elif response.status == 413:
                        detail = "Audio fayl API hajm chegarasidan katta. Qisqaroq ovoz yuboring."
                    elif response.status == 415:
                        detail = "Audio formati qo‘llab-quvvatlanmaydi. Telegram mikrofonidan voice xabar yuboring."
                    elif response.status == 400:
                        detail = "OpenAI so‘rovni qabul qilmadi."
                    else:
                        detail = "OpenAI transkripsiya xizmati vaqtincha xato qaytardi."
                    if api_message:
                        detail += f" API xabari: {api_message}"
                    raise TranscriptionError(detail)
                result = await response.json()
    except aiohttp.ClientError as exc:
        raise TranscriptionError("Transkripsiya servisiga ulanib bo'lmadi. Internet ulanishini tekshiring.") from exc
    text = (result.get("text") or "").strip()
    if not text:
        raise TranscriptionError("Ovozdan matn aniqlanmadi. Bemor ismini aniqroq aytib qayta yuboring.")
    return text
