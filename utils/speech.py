import asyncio
import io

from gtts import gTTS

from utils.http import TIMEOUT_SECONDS


async def speak(text: str, language: str) -> bytes:
    """Returns the spoken text as MP3."""
    return await asyncio.to_thread(_speak, text, language)


def _speak(text: str, language: str) -> bytes:
    audio = io.BytesIO()
    gTTS(text=text, lang=language, slow=False, timeout=TIMEOUT_SECONDS).write_to_fp(audio)
    return audio.getvalue()
