# Naila · Bilingual voice receptionist 🎙️

Naila is a virtual receptionist that guests talk to **by voice, in Spanish or English**. An animated avatar listens, answers and changes outfits while she helps with rooms, rates, hotel services, local tourism and emergency contacts.

Built for **Tecno Hotel La Gran Mansión de la Negra** (Melgar, Tolima, Colombia) during my internship at Tecnoparque SENA, 2025.

<p align="center">
  <img src="media/avatar-casual.jpg" alt="Naila avatar, casual outfit" width="300">
  &nbsp;
  <img src="media/avatar-traditional.jpg" alt="Naila avatar, traditional outfit" width="300">
</p>

## How it works

```mermaid
flowchart TD
    A([🚀 Start]) --> B[🎬 Avatar window<br/>videos + GUI]
    B --> C[👂 Listening<br/>Google Speech Recognition · es-CO / en-US]
    C --> D[🧠 AI<br/>GPT-4o-mini + hotel knowledge]
    D --> E[🗣️ Voice<br/>Edge TTS · gTTS fallback]
    E --> F[🎭 Talking<br/>video + audio + subtitles]
    F --> G{Keep going?}
    G -- Yes --> C
    G -- No --> H([👋 Goodbye and shutdown])
```

1. **Listen:** the microphone is captured with `SpeechRecognition` and transcribed in Spanish (es-CO) or English (en-US).
2. **Think:** the text goes to **GPT-4o-mini**, with the hotel's rooms, rates, policies, partners and local contacts in the system prompt. Answers are kept short for voice.
3. **Speak:** the reply is read aloud with **Edge TTS** neural voices (gTTS as a fallback).
4. **Show:** a **Tkinter + OpenCV** window plays the avatar videos for each state, with subtitles for both the guest and Naila.

## Features

- 🌎 Bilingual: answers in the guest's language.
- 🧍‍♀️ Animated avatar with "listening" and "talking" clips; she changes outfits every 7 interactions.
- 📱 QR codes on request (hotel social media, satisfaction survey, taxi), shown for 15 seconds.
- 💬 Live subtitles of the whole conversation.
- 🗣️ Voice command to shut down ("cerrar programa"), plus an inactivity monitor.
- 🧵 Threads and `asyncio` keep audio, video and the AI calls from blocking each other.
- 📦 Packaged as a Windows executable with `auto-py-to-exe`.

## Run it

```bash
pip install -r requirements.txt
cp .env.example .env          # then add your OpenAI API key
python AsistenteVideo.avi.py
```

The avatar videos (`.avi`) are not in the repository because of their size; place them in the `Animaciones/` folder with the names the code expects (`NAILA_VESTIDO_<OUTFIT>_ESCUCHANDO.avi`, `NAILA_VESTIDO_<OUTFIT>_HABLANDO_<n>.avi`).

## Repository

| Path | Contents |
|---|---|
| `AsistenteVideo.avi.py` | Current version: voice assistant with the avatar window |
| `ConversorMJPEG.py` | Converts the avatar videos to MJPEG `.avi` for smooth playback in OpenCV |
| `legacy/` | Earlier versions (voice only, and the first video player) |
| `Animaciones/` | Logo, QR codes and avatar stills |

## Stack

Python · OpenAI API (GPT-4o-mini) · SpeechRecognition (Google) · Edge TTS · gTTS · Tkinter · OpenCV · Pillow · sounddevice · asyncio
