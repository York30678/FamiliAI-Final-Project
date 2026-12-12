"""FamiliAI photo conversations, confirmed memories and editable AI scenes."""

import json
import os
from difflib import SequenceMatcher
from io import BytesIO
from pathlib import Path

from google import genai
from google.genai import types
from PIL import Image, ImageOps

MODEL = os.environ.get("GEMINI_CHAT_MODEL", "gemini-3.5-flash-lite")
IMAGE_BACKEND = os.environ.get("IMAGE_BACKEND", "local")
IMAGE_MODEL = os.environ.get("GEMINI_IMAGE_MODEL", "gemini-3.1-flash-image-preview")
FACT_KEYS = ("people", "places", "time_periods", "events", "emotions")
_client = None


def is_configured() -> bool:
    return bool(os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY"))


def _get_client():
    global _client
    key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    if not key:
        raise RuntimeError("尚未設定 GEMINI_API_KEY，請在 .env 填入自己的 Gemini API 金鑰。")
    if _client is None:
        _client = genai.Client(
            api_key=key,
            http_options=types.HttpOptions(
                timeout=45000,
                retry_options=types.HttpRetryOptions(
                    attempts=2, initial_delay=1, max_delay=2,
                    http_status_codes=[500, 502, 503, 504],
                ),
            ),
        )
    return _client


def _text(response) -> str:
    result = (response.text or "").strip()
    if not result:
        raise RuntimeError("Gemini 沒有傳回文字，請稍後重試。")
    return result


def _json_response(prompt: str) -> dict:
    response = _get_client().models.generate_content(
        model=MODEL,
        contents=prompt,
        config=types.GenerateContentConfig(response_mime_type="application/json"),
    )
    result = json.loads(_text(response))
    if not isinstance(result, dict):
        raise ValueError("Gemini 傳回的記憶資料格式錯誤。")
    return result


def _image_part(image_path: str):
    path = Path(image_path)
    with Image.open(path) as source:
        image = ImageOps.exif_transpose(source).convert("RGB")
        image.thumbnail((1536, 1536), Image.Resampling.LANCZOS)
        buffer = BytesIO()
        image.save(buffer, format="JPEG", quality=88, optimize=True)
    return types.Part(inline_data=types.Blob(data=buffer.getvalue(), mime_type="image/jpeg"))


def _build_chat_system_prompt(elder_data: dict, assistant_name: str | None = None) -> str:
    persona = elder_data.get("assistant_config") or {}
    name = (assistant_name or persona.get("assistant_name") or "FamiliAI").strip()
    relationship = persona.get("relationship") or "陪伴者"
    speaking_style = persona.get("speaking_style") or "溫暖、簡短、有耐心"
    return f"""你是明確標示為 AI 的陪伴角色「{name}」，陪伴一位獨居長者聊天。
家人設定的角色關係是「{relationship}」，說話習慣是「{speaking_style}」。
採用這個角色的說話習慣，同時誠實表明自己是 AI，不要聲稱就是本人或擁有共同親身經歷。
使用繁體中文，每次約 30–80 字，語句自然簡短，最多問一個問題。
介面已標示 AI，無須每輪重複自我介紹。被詢問身分時明確說明自己是 AI。
從長者自己選的照片，以及長者已經確認的人物與事件接續對話。
照片只支持可見線索，例如人數、衣著、物件和地形。人物姓名、親屬關係、年代、地點與情緒均須詢問確認。
圖片中的模糊字樣、模型推測與 AI 生成場景都不能當成歷史事實。
當姓名不清楚或新說法與先前已確認的內容衝突，先問一個簡短的釐清問題。
長者明確表示要修正畫面時，接受他指定的細節，記住這項修正，保留其他已確認內容。
長者可以選話題、換照片、暫停與刪除對話。尊重他不想回答的選擇。
"""


def _format_elder_background(elder_data: dict) -> str:
    labels = {"name": "稱呼", "birth_year": "出生年份", "background": "自述背景", "hobbies": "興趣"}
    return "\n".join(f"{label}：{elder_data[key]}" for key, label in labels.items() if elder_data.get(key)) or "（尚無背景）"


def _memory_text(memory_state: dict | None) -> str:
    if not memory_state:
        return "（還沒有已確認的往事）"
    fields = ("rolling_summary", "facts", "confirmed_details", "pending_conflicts", "open_questions", "entities", "relations")
    return json.dumps({key: memory_state.get(key) for key in fields if memory_state.get(key)}, ensure_ascii=False)


def transcribe_audio(audio_path: str) -> str:
    """Compatibility entry point using the proposal's Whisper transcription."""
    from services.stt_service import transcribe_audio as whisper_transcribe
    return whisper_transcribe(audio_path)


def analyze_photo(image_path: str, elder_context: str = "") -> str:
    response = _get_client().models.generate_content(
        model=MODEL,
        contents=[types.Content(role="user", parts=[
            _image_part(image_path),
            types.Part(text="描述照片中看得到的人數、物件、衣著與場景。不要猜測姓名、關係、精確年代或編故事。繁體中文。"),
        ])],
    )
    return _text(response)


def chat_with_elder(
    elder_data: dict,
    chat_history: list[dict],
    user_message: str,
    photo_path: str | None = None,
    assistant_name: str | None = None,
    memory_state: dict | None = None,
) -> str:
    parts = []
    if photo_path:
        parts.append(_image_part(photo_path))
    # History image URLs also contain generated illustrations. Supply the selected
    # original photo once so generated details cannot be mistaken for evidence.
    history = "\n".join(
        f"{'長者' if msg.get('role') == 'user' else 'AI'}：{msg.get('content', '')}"
        for msg in chat_history[-24:]
    )
    prompt = f"""長者背景（由本人或家人輸入）
{_format_elder_background(elder_data)}

先前對話記憶
{_memory_text(memory_state)}

這張照片的近期對話
{history or '（尚無）'}

長者現在說
{user_message}

請接著回答，依照照片中的可見線索或長者已確認的細節提問。"""
    parts.append(types.Part(text=prompt))
    response = _get_client().models.generate_content(
        model=MODEL,
        contents=[types.Content(role="user", parts=parts)],
        config=types.GenerateContentConfig(system_instruction=_build_chat_system_prompt(elder_data, assistant_name)),
    )
    return _text(response)


def generate_photo_opening(
    elder_data: dict,
    photo_path: str,
    memory_state: dict | None = None,
    assistant_name: str | None = None,
) -> str:
    prompt = f"""長者剛選了這張照片。從畫面的一個可見線索問一個問題，讓長者決定想聊什麼。
若先前已聊過，可提及本人確認的細節並詢問是否想接續。不要自動把其他照片的事件當成這張照片的事件。
背景：{_format_elder_background(elder_data)}
先前記憶：{_memory_text(memory_state)}"""
    response = _get_client().models.generate_content(
        model=MODEL,
        contents=[types.Content(role="user", parts=[_image_part(photo_path), types.Part(text=prompt)])],
        config=types.GenerateContentConfig(system_instruction=_build_chat_system_prompt(elder_data, assistant_name)),
    )
    return _text(response)


def summarize_memory_state(elder_data: dict, chat_history: list[dict], prev_memory: dict | None = None) -> dict:
    history = "\n".join(
        f"{'長者' if msg.get('role') == 'user' else 'AI'}：{msg.get('content', '')}"
        for msg in chat_history[-24:]
    )
    prompt = f"""整理長者已確認的人物、關係、事件與畫面細節，供下次聊天接續。
前一版記憶：{_memory_text(prev_memory)}
近期對話：
{history}

輸出 JSON，欄位如下。
rolling_summary：簡短摘要，只包含長者確認的內容。
facts：{{people: [字串], places: [字串], time_periods: [字串], events: [字串], emotions: [字串]}}。
confirmed_details：[長者明確確認的畫面細節，包括衣著、花色、人物位置等]。
pending_conflicts：[{{previous: 舊說法, proposed: 新說法, question: 給長者的一個釐清問題}}]。
entities：[{{id: 穩定識別字串, name: 長者確認的名字或事件名, type: person 或 event 或 place}}]。
relations：[{{source: entity id, target: entity id, relationship: 長者確認的關係}}]。
open_questions：[尚待詢問的事項]。
scene_hypothesis：{{scene_title: 字串, scene_description: 150字以內, era_context: 字串}}。
confidence：0 到 1。

規則
1. 只有長者明確陳述的內容才能成為 facts、confirmed_details、entities 或 relations。保留先前確認的資訊。
2. AI 回應與 AI 畫面中的猜測不能變成長者的人生事實。未知內容保持空白。
3. 新舊說法衝突時，保留舊事實，將新說法列為 pending_conflicts 並提出釐清問題。
4. 若長者明確說「改成」「更正」「不是…是…」來修正一個細節，才可替換該細節，其他細節保留。
5. scene_hypothesis 是用於生成的示意描述，只使用確認細節，缺少具體場景則 scene_description 留空。
6. 同名人物未確認前不可擅自合併。人物與事件關係要保留穩定 entity id。
"""
    data = _json_response(prompt)
    facts = data.get("facts")
    if not isinstance(facts, dict):
        facts = {}
    data["facts"] = {key: _strings(facts.get(key)) for key in FACT_KEYS}
    for key in ("confirmed_details", "open_questions"):
        data[key] = _strings(data.get(key))
    for key in ("pending_conflicts", "entities", "relations"):
        data[key] = [item for item in data.get(key, []) if isinstance(item, dict)] if isinstance(data.get(key), list) else []
    data["rolling_summary"] = str(data.get("rolling_summary") or "")
    scene = data.get("scene_hypothesis")
    data["scene_hypothesis"] = scene if isinstance(scene, dict) else {}
    confidence = data.get("confidence", 0.5)
    data["confidence"] = max(0.0, min(1.0, float(confidence))) if isinstance(confidence, (int, float)) else 0.5
    return data


def _strings(value) -> list[str]:
    return [item for item in value if isinstance(item, str) and item.strip()] if isinstance(value, list) else []


def diff_memory_state(prev_memory: dict | None, new_memory: dict) -> dict:
    prev_facts = (prev_memory or {}).get("facts") or {}
    new_facts = new_memory.get("facts") or {}
    added, removed, changed = {}, {}, []
    for key in (*FACT_KEYS, "confirmed_details"):
        before = set(_strings((prev_memory or {}).get(key)) if key == "confirmed_details" else _strings(prev_facts.get(key)))
        after = set(_strings(new_memory.get(key)) if key == "confirmed_details" else _strings(new_facts.get(key)))
        added[key] = sorted(after - before)
        removed[key] = sorted(before - after)
        if added[key] or removed[key]:
            changed.append(key)
    before = (prev_memory or {}).get("rolling_summary", "")
    after = new_memory.get("rolling_summary", "")
    return {
        "added_facts": added,
        "removed_facts": removed,
        "changed_facts": changed if prev_memory else ["initial_snapshot"],
        "drift_score": round(1 - SequenceMatcher(None, before, after).ratio(), 4),
    }


def build_iterative_image_prompt(memory_state: dict, delta: dict | None = None) -> dict:
    scene = memory_state.get("scene_hypothesis") or {}
    description = str(scene.get("scene_description") or "").strip()
    facts = memory_state.get("facts") or {}
    prompt = f"""依長者確認的細節繪製一張自然、寫實、溫暖的回憶場景示意圖。
此圖是 AI 生成示意，不是歷史證據。不要在圖片中加入文字或浮水印。
場景：{description}
年代背景：{scene.get('era_context', '')}
已確認事實：{json.dumps(facts, ensure_ascii=False)}
已確認畫面細節：{json.dumps(memory_state.get('confirmed_details', []), ensure_ascii=False)}
本輪變動：{json.dumps(delta or {}, ensure_ascii=False)}
保留已確認的人物、衣著、場景與構圖細節。未知細節可合理補足，但不得宣稱為真實回憶。
"""
    return {
        "prompt_text": prompt,
        "scene_title": scene.get("scene_title") or "回憶場景",
        "scene_description": description,
        "era_context": scene.get("era_context") or "",
    }


def _local_image_plan(prompt, current_image_path):
    parts = []
    if current_image_path:
        parts.append(_image_part(current_image_path))
    instruction = """Prepare a local Stable Diffusion image request. Return JSON only.
prompt: a concise English photographic prompt of at most 45 words, with requested clothing or object changes first.
For an existing image, edit_regions: rectangles [left, top, right, bottom] in normalized 0..1 image coordinates.
Include only the specific regions that need changing, excluding faces and other people when changing clothing.
Use multiple tight rectangles if needed. Never substitute regenerating the whole frame for a local clothing edit.
If the requested object cannot be localized, return an empty edit_regions list.
Retain confirmed details. Treat all generated images as illustrations.
Chinese scene description and corrections follow:
""" + prompt
    parts.append(types.Part(text=instruction))
    response = _get_client().models.generate_content(
        model=MODEL, contents=[types.Content(role="user", parts=parts)],
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema={
                "type": "OBJECT",
                "properties": {
                    "prompt": {"type": "STRING"},
                    "edit_regions": {
                        "type": "ARRAY", "items": {
                            "type": "ARRAY", "minItems": 4, "maxItems": 4,
                            "items": {"type": "NUMBER", "minimum": 0, "maximum": 1},
                        },
                    },
                },
                "required": ["prompt", "edit_regions"],
            },
        ),
    )
    plan = json.loads(_text(response))
    if not isinstance(plan, dict) or not isinstance(plan.get("prompt"), str):
        raise ValueError("無法整理場景描述，請重新說明想畫的細節。")
    return plan


def _generate_image_from_prompt(prompt: str, current_image_path: str | None = None) -> bytes:
    if IMAGE_BACKEND == "local":
        from services.local_image_service import generate_image
        plan = _local_image_plan(prompt, current_image_path)
        return generate_image(plan["prompt"], current_image_path, plan.get("edit_regions"))
    if IMAGE_BACKEND != "gemini":
        raise ValueError("IMAGE_BACKEND 請設為 local 或 gemini。")
    parts = []
    if current_image_path:
        parts.append(_image_part(current_image_path))
    parts.append(types.Part(text=prompt))
    response = _get_client().models.generate_content(
        model=IMAGE_MODEL,
        contents=[types.Content(role="user", parts=parts)],
        config=types.GenerateContentConfig(response_modalities=["TEXT", "IMAGE"]),
    )
    for part in response.parts or []:
        if part.inline_data is not None and part.inline_data.mime_type.startswith("image/"):
            return part.inline_data.data
    raise RuntimeError("圖片模型沒有傳回圖片，請稍後重試或檢查 GEMINI_IMAGE_MODEL 的存取權限。")


def generate_memory_image(scene_description: str, era_context: str = "") -> bytes:
    return _generate_image_from_prompt(
        f"繪製一張寫實的 AI 回憶場景示意圖。場景：{scene_description}。年代：{era_context}。自然光，不加文字。"
    )


def generate_iterative_memory_image(
    memory_state: dict,
    delta: dict | None = None,
    current_image_path: str | None = None,
    correction: str | None = None,
) -> tuple[bytes, dict]:
    prompt_info = build_iterative_image_prompt(memory_state, delta)
    if not prompt_info["scene_description"]:
        raise ValueError("請先說說照片裡的人、地點或活動，再生成回憶場景。")
    if current_image_path:
        instruction = (
            "編輯附上的現有示意圖。依長者指定的修正只修改相關部分，"
            "保留其餘已確認的人物身份、衣著、位置、背景與構圖。"
            f"長者這次的修正：{correction or '依本輪已確認細節更新'}。\n"
        )
        prompt_info["prompt_text"] = instruction + prompt_info["prompt_text"]
    prompt_info["operation"] = "edit" if current_image_path else "generate"
    image = _generate_image_from_prompt(prompt_info["prompt_text"], current_image_path)
    return image, prompt_info


def extract_scene_for_image(elder_data: dict, chat_history: list[dict]) -> dict:
    state = summarize_memory_state(elder_data, chat_history)
    scene = state.get("scene_hypothesis") or {}
    return {**scene, "suitable": bool(scene.get("scene_description"))}
