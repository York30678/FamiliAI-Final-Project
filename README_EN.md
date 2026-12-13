# FamiliAI

**An AI companion prototype for older adults living alone.** Family members can set up a familiar AI character. The older adult chooses a photo, talks about the people and memories in it, and can ask the system to update an AI-generated memory scene.

English version · [繁體中文](README.md)

## Project Status

FamiliAI is a prototype, not a clinically validated product. The table below summarizes the current implementation and the limits of the available tests.

| Feature | Current status |
| --- | --- |
| Choose a photo and start a conversation about visible details | Tested with the current prototype |
| Configure the companion's name, relationship, speaking style, and consent | Interface and API tested |
| Speech input with Whisper | Audio-file upload tested; verify the complete microphone flow in the target browser |
| Save confirmed people, events, and relationships for later conversations | Storage and cross-photo memory regression tests completed |
| Generate and update an AI memory scene | Local Stable Diffusion inpainting tested; edit quality can vary |
| Synthesize a familiar voice | IndexTTS2 produced a WAV on an Apple Silicon Mac; similarity to a real family member needs consent-based evaluation |
| Animate a portrait to match speech | SadTalker produced a playable MP4 on an Apple Silicon Mac; lip-sync quality still needs evaluation |
| Large text, captions, speech speed, pause, and deletion controls | Browser flows tested |
| Older-adult and family trials, voice/lip-sync measurements, and image-editing comparisons | Not yet completed |

The browser's built-in speech feature is available as a fallback. Model output and timing can vary across computers.

## Features

- Configure an AI companion's name, relationship, and speaking style.
- Upload a portrait, voice sample, and photos. Obtain the person's consent before using their portrait or voice.
- Let the older adult choose which photo to discuss.
- Use Gemini to ask about visible clues in the selected photo. Whisper speech recognition runs locally, and text input is also available.
- Save details after the older adult confirms them. Later conversations can use confirmed memories, including memories from other photo conversations.
- Generate an illustrative AI memory scene from confirmed details. The older adult can request changes to that scene.
- Use IndexTTS2 to synthesize a familiar voice and SadTalker to animate an authorized portrait. Captions remain in Traditional Chinese; text sent to the speech model is converted to Simplified Chinese for its tokenizer.
- Delete a photo or conversation and remove its related memories.

## Important: What the Image Feature Does

The first time **Draw Scene** is selected, FamiliAI creates a new illustration from the confirmed conversation details. It does not edit the selected original photo.

After a scene exists, **Update Scene** uses the latest AI scene as its input. Gemini estimates a rectangular edit area, then the local Stable Diffusion 1.5 Inpainting model redraws that area. Pixels outside the mask are preserved; details inside the mask may also change. This feature does not guarantee a precise clothing-color edit or preserve every detail.

## Models and Data Flow

| Task | Current implementation |
| --- | --- |
| Speech recognition | Whisper through faster-whisper, running locally |
| Conversation and photo understanding | Gemini 3.5 Flash Lite API |
| AI memory scene generation and updates | Stable Diffusion 1.5 Inpainting, running locally by default |
| Familiar voice synthesis | IndexTTS2 in a separate local environment |
| Talking portrait | SadTalker in a separate local environment |

Selected photos and confirmed conversation details are sent to Gemini for photo understanding and conversation. When local inpainting is enabled, the current AI scene is also sent to Gemini to estimate the edit area. Image generation itself runs locally. Speech recognition uses the local Whisper model.

## Quick Start

### Requirements

- Git
- [uv](https://docs.astral.sh/uv/getting-started/installation/)
- Python 3.12 for the main application (uv can manage the Python installation)
- A Gemini API key
- FFmpeg for voice and talking-portrait features

### Install and run

Clone the repository with its model submodules:

~~~bash
git clone --recurse-submodules https://github.com/York30678/FamiliAI-Final-Project.git
cd FamiliAI-Final-Project
uv sync --extra speech --extra local-images
cp .env.example .env
~~~

Add your Gemini key to **.env**:

~~~dotenv
GEMINI_API_KEY=your_key_here
~~~

Start the app:

~~~bash
uv run --extra speech --extra local-images app.py
~~~

Open [http://127.0.0.1:5000](http://127.0.0.1:5000). Create an older-adult profile, configure the AI companion, upload a photo, and select it in Photo Chat. The browser needs microphone permission for voice input. Microphone access is available on localhost or over HTTPS.

The first image request downloads the Stable Diffusion inpainting model weights (about 2.7 GB). The local image model uses MPS on supported Apple Silicon Macs and CPU or CUDA on other supported systems. Generation speed depends on hardware.

## Platform Setup

### Apple Silicon macOS

Use a native arm64 terminal:

~~~bash
bash setup_macos.sh
~~~

For familiar voice only, install FFmpeg and run:

~~~bash
bash setup_macos.sh --voice
~~~

For the full local voice and talking-portrait setup:

~~~bash
bash setup_macos.sh --full
~~~

IndexTTS2 and SadTalker use separate Python 3.10 environments. This version supports MPS on Apple Silicon. If MPS is unavailable, the app should report that status rather than claim GPU acceleration. Actual speed depends on the Mac.

### Linux

~~~bash
bash setup_linux.sh
bash run.sh
~~~

For the optional voice and talking-portrait models:

~~~bash
bash setup_linux.sh --full
uv run --extra speech --extra local-images --extra gpu app.py
~~~

NVIDIA CUDA requires a compatible driver and PyTorch build. CPU use is also available.

### Windows

Run these commands in PowerShell:

~~~powershell
.\setup_windows.ps1
.\run.ps1
~~~

For the full voice and talking-portrait setup:

~~~powershell
.\setup_windows.ps1 -Video
~~~

Use **-VideoDevice cpu** to select CPU or **-VideoDevice cuda** for NVIDIA CUDA. The full Windows model workflow has not yet been validated on the target hardware.

Intel Macs and Windows ARM are not supported by the current full local-model dependency setup. The browser interface can connect to a supported backend on another computer. Remote microphone access requires HTTPS or localhost.

## Using the App

1. Create an older-adult profile.
2. Configure the AI companion. Upload a portrait and voice sample only with the person's consent.
3. Upload photos and select one in Photo Chat.
4. Talk or type about the photo. The AI should ask about visible details and use only memories the older adult confirms.
5. Select **Draw Scene** to create an illustrative memory scene.
6. Describe a change in the conversation, then select **Update Scene**. Check the result; precise edits are not guaranteed.
7. Use the text-size, speech-speed, replay, pause, and deletion controls as needed.

The **Read Aloud (Device Voice)** option uses the browser's speech feature. When enabled, server-side IndexTTS2 voice synthesis and SadTalker portrait generation are skipped for that reply.

## Model Configuration

The default image backend is local. Relevant settings are in **.env.example**:

- **GEMINI_API_KEY**: your Gemini API key.
- **GEMINI_CHAT_MODEL**: the Gemini model used for conversation and photo understanding.
- **IMAGE_BACKEND=local**: use local Stable Diffusion inpainting.
- **LOCAL_IMAGE_MODEL**: the local inpainting model.
- **TTS_DEVICE** and **SADTALKER_DEVICE**: select CPU, MPS, CUDA, or automatic device selection where supported.

The Gemini image-generation API is optional. It requires available quota and may return an HTTP 429 error if the account has no image-generation quota. The local inpainting backend does not use that image API quota.

## Verification and Known Limits

The project verification notes report **52 regression tests passed on December 13, 2026**. These tests cover data handling, routes, and failure behavior; model calls are replaced with test doubles in the regression suite, so passing tests do not prove live model quality.

Manual checks recorded in the project include Gemini photo opening and chat, memory updates, Whisper transcription, and local image generation. On an M5 Pro, one 5.36-second synthetic speech sample took about 25.6 seconds to synthesize with IndexTTS2 on MPS. SadTalker took about 50 seconds to generate a playable video from that sample. This is not real-time performance, and the voice and portrait used for these checks were synthetic.

One Linux CPU inpainting example took about 4 minutes 35 seconds at 20 steps. A local MPS image-generation path has been exercised on Mac, but its performance should be measured on the computer used for a demonstration. Image-edit quality also needs case-by-case review.

The following still need evaluation:

- Real-browser microphone input on the target computer.
- Similarity of a synthesized voice to an authorized family voice.
- Lip-sync quality with an authorized portrait and voice.
- Exact clothing edits and preservation of other details in the edit area.
- Usability testing with older adults and family members.

## Run the Regression Tests

~~~bash
uv run --extra speech --extra local-images --group dev pytest -q
~~~

The regression suite uses model doubles for external AI services. Run the app with real model access and authorized test assets to evaluate actual generation quality and timing.

## Local Data and Consent

Profile data, chat history, uploaded files, generated media, and **.env** are stored locally and excluded from Git. The JSON store is designed for a single-process local prototype.

Photos and confirmed conversation details are sent to the Gemini API. With the local image backend, the existing AI scene is also sent to Gemini for edit-area localization. Whisper, IndexTTS2, SadTalker, and Stable Diffusion inference run locally when their local environments are configured.

Use only voice and portrait assets with the person's consent. Clearly identify the companion as AI-generated; do not present it as the real person speaking live.

## Project Structure

- **app.py**: starts the Flask app.
- **routes/**: profile, upload, chat, and scene-generation endpoints.
- **services/**: Gemini, Whisper, local image generation, IndexTTS2, SadTalker, and data storage.
- **static/**: web interface and browser-side interactions.
- **runtime/data/**: local profiles, conversations, and memories.
- **uploads/**: photos, authorized companion assets, and generated media.
- **external/**: pinned Git submodules for the voice and portrait models.

## Upstream Models

- [IndexTTS2](https://github.com/index-tts/index-tts)
- [SadTalker](https://github.com/OpenTalker/SadTalker)
