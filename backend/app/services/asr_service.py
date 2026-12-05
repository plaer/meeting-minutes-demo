"""语音转写：三种实现，一条链路。

- `windows`：Windows 自带 System.Speech 中文识别器，离线、不花钱，走
  `scripts/asr_windows.ps1`；识别有误是正常的，所以结果一定先进「校对」，
  不会直接喂给抽取。
- `openai`：任何兼容 `/audio/transcriptions` 的网关（自备 Key）。
- `dashscope`：阿里云百炼文件转写。先用免费临时存储上传，再提交
  `qwen3-asr-flash-filetrans` 异步任务并轮询结果，适合中文会议。
- `mock`：测试与断网演示用固定文本；不读取音频内容，仅用于验证流程。

统一返回 `AsrResult`：整段文本 + 按短语的置信度。前端据此把低置信度
句子标出来，人只用重听那几句。
"""

from __future__ import annotations

import json
import logging
import math
import subprocess
import time
import uuid
import wave
from dataclasses import dataclass, field
from pathlib import Path

import httpx

from app.core.config import settings
from app.core.errors import AppError, ErrorCode

logger = logging.getLogger("app.asr")

_MOCK_TEXT = (
    "周老师：场地先定在教二楼301，十二月十一日下午两点到四点。\n"
    "林舟：人数上限原来按八十人计划，现在教室只能放六十人。\n"
    "李思远：正式报名已经五十六人，报名表和海报终稿都完成了。\n"
    "周老师：网络还是不稳定，得准备离线演示材料，摄影的人还没定。"
)

_MOCK_SEGMENTS = [
    {"text": "周老师：场地先定在教二楼301，十二月十一日下午两点到四点。", "confidence": 0.92},
    {"text": "林舟：人数上限原来按八十人计划，现在教室只能放六十人。", "confidence": 0.55},
    {"text": "李思远：正式报名已经五十六人，报名表和海报终稿都完成了。", "confidence": 0.88},
    {"text": "周老师：网络还是不稳定，得准备离线演示材料，摄影的人还没定。", "confidence": 0.48},
]


@dataclass
class AsrResult:
    text: str
    segments: list[dict] = field(default_factory=list)
    provider: str = ""
    model: str = ""
    duration_sec: float = 0.0
    warning: str = ""


def transcribe(path: Path, *, original_name: str = "") -> AsrResult:
    """把一份 WAV 转成文字。失败抛 `ASR_FAILED`，调用方保留音频允许重试。"""
    provider = (settings.asr_provider or "windows").lower()
    duration = _wav_duration(path)
    if provider == "mock":
        return AsrResult(
            text=_MOCK_TEXT,
            segments=list(_MOCK_SEGMENTS),
            provider="mock",
            model="mock",
            duration_sec=duration,
            warning="离线演示模式：转写结果为固定样例，不是这段音频的真实识别",
        )
    if provider == "windows":
        return _transcribe_windows(path, duration)
    if provider == "openai":
        return _transcribe_openai(path, original_name, duration)
    if provider == "dashscope":
        return _transcribe_dashscope(path, original_name, duration)
    raise AppError(
        ErrorCode.ASR_FAILED,
        f"未知的语音转写方式：{provider}",
        detail="ASR_PROVIDER 只支持 windows / openai / dashscope / mock",
    )


def _wav_duration(path: Path) -> float:
    try:
        with wave.open(str(path), "rb") as handle:
            frames = handle.getnframes()
            rate = handle.getframerate() or 16000
            return round(frames / rate, 1)
    except Exception:  # noqa: BLE001  时长只是展示信息，读不出来不影响转写
        return 0.0


def validate_wav(path: Path) -> None:
    """只收 16k 单声道 16bit WAV：系统识别器与浏览器录制都按这个格式走。"""
    try:
        with wave.open(str(path), "rb") as handle:
            channels = handle.getnchannels()
            width = handle.getsampwidth()
            rate = handle.getframerate()
            frames = handle.getnframes()
    except Exception as exc:  # noqa: BLE001
        raise AppError(
            ErrorCode.AUDIO_FORMAT,
            "这份文件不是可读取的 WAV 音频",
            detail="当前演示支持 16k 单声道 WAV；浏览器录制会自动转成 WAV",
        ) from exc

    if frames <= 0:
        raise AppError(
            ErrorCode.AUDIO_FORMAT,
            "录音是空音频，没有任何采样帧",
            detail="请确认录音没有在开始前就停止",
        )

    if channels != 1 or width != 2:
        raise AppError(
            ErrorCode.AUDIO_FORMAT,
            "录音需要是单声道 16bit WAV",
            detail=f"当前是 {channels} 声道 / {width * 8}bit",
        )
    if rate != 16000:
        raise AppError(
            ErrorCode.AUDIO_FORMAT,
            f"录音采样率需要是 16000Hz，当前是 {rate}Hz",
            detail="浏览器录制会按 16k 采样；外部音频请先转成 16k 单声道 WAV",
        )


def _transcribe_windows(path: Path, duration: float) -> AsrResult:
    script = settings.asr_script_path
    if not script.exists():
        raise AppError(
            ErrorCode.ASR_FAILED,
            "找不到语音转写脚本",
            detail=f"缺少 {script}",
        )
    try:
        completed = subprocess.run(
            [
                "pwsh",
                "-NoProfile",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                str(script),
                "-Path",
                str(path),
                "-Culture",
                "zh-CN",
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=settings.asr_timeout,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise AppError(
            ErrorCode.ASR_FAILED,
            "转写超时，录音已保留",
            detail=f"超过 {settings.asr_timeout:.0f} 秒仍未完成，可以稍后重试",
        ) from exc

    if completed.returncode != 0:
        raise AppError(
            ErrorCode.ASR_FAILED,
            "转写失败，录音已保留",
            detail=(completed.stderr or completed.stdout or "")[:200],
        )
    payload = _parse_json(completed.stdout)
    text = str(payload.get("text") or "").strip()
    if not text:
        raise AppError(
            ErrorCode.ASR_FAILED,
            "这段录音没有识别出文字",
            detail="可能是静音、音量太小或格式不支持，请重录或改用文字录入",
        )
    return AsrResult(
        text=text,
        segments=payload.get("segments") or [],
        provider="windows",
        model="System.Speech zh-CN",
        duration_sec=duration,
    )


def _transcribe_openai(path: Path, original_name: str, duration: float) -> AsrResult:
    from openai import OpenAI

    # 云端 ASR 与文本模型可能不是同一家：优先用 ASR_BASE_URL / ASR_API_KEY，
    # 没填才回退到 LLM 配置（兼容“同一个网关同时代理 chat 与 audio”的场景）。
    base_url = settings.asr_base_url or settings.llm_base_url
    api_key = settings.asr_api_key or settings.llm_api_key
    if not api_key:
        raise AppError(
            ErrorCode.ASR_FAILED,
            "云端转写未配置 API Key",
            detail="在 backend/.env 填 ASR_API_KEY（或 LLM_API_KEY），或把 ASR_PROVIDER 改回 windows",
        )
    client = OpenAI(
        api_key=api_key,
        base_url=base_url,
        timeout=settings.asr_timeout,
    )
    try:
        with path.open("rb") as handle:
            kwargs: dict = {
                "model": settings.asr_model,
                "file": (original_name or path.name, handle),
                # Groq / OpenAI 的 verbose_json 会带分句与 avg_logprob，前端才能标低置信句
                "response_format": "verbose_json",
            }
            if settings.asr_language:
                kwargs["language"] = settings.asr_language
            reply = client.audio.transcriptions.create(**kwargs)
    except Exception as exc:  # noqa: BLE001  统一转成可重试的业务错误
        raise AppError(
            ErrorCode.ASR_FAILED,
            "云端转写失败，录音已保留",
            detail=str(exc)[:200],
        ) from exc

    text = (getattr(reply, "text", "") or "").strip()
    if not text:
        raise AppError(
            ErrorCode.ASR_FAILED,
            "云端没有返回文字",
            detail="请检查模型名称或音频内容",
        )
    return AsrResult(
        text=text,
        segments=_segments_from_reply(reply, text),
        provider="openai",
        model=settings.asr_model,
        duration_sec=duration,
    )


def _value(item: object, key: str) -> object:
    if isinstance(item, dict):
        return item.get(key)
    return getattr(item, key, None)


def _segments_from_reply(reply: object, fallback_text: str) -> list[dict]:
    """把 verbose_json 的 segments 转成前端要的 {text, confidence}。

    Whisper 的 avg_logprob 是对数概率，取 exp 后大致落在 0–1；再乘
    (1 - no_speech_prob) 惩罚静音/噪声段。拿不到就退回整段 1.0。
    """
    raw = _value(reply, "segments")
    if not isinstance(raw, list):
        return [{"text": fallback_text, "confidence": 1.0}]
    segments: list[dict] = []
    for item in raw:
        text = str(_value(item, "text") or "").strip()
        if not text:
            continue
        avg_logprob = _value(item, "avg_logprob")
        no_speech = _value(item, "no_speech_prob")
        confidence = 1.0
        try:
            if avg_logprob is not None:
                confidence = math.exp(float(avg_logprob))
                if no_speech is not None:
                    confidence *= max(0.0, 1.0 - float(no_speech))
                confidence = max(0.0, min(1.0, confidence))
        except (TypeError, ValueError):
            confidence = 1.0
        segments.append({"text": text, "confidence": round(confidence, 2)})
    return segments or [{"text": fallback_text, "confidence": 1.0}]


def _dashscope_auth() -> dict[str, str]:
    if not settings.dashscope_api_key:
        raise AppError(
            ErrorCode.ASR_FAILED,
            "阿里云转写未配置 API Key",
            detail="在 backend/.env 填 DASHSCOPE_API_KEY，并把 ASR_PROVIDER 设为 dashscope",
        )
    return {"Authorization": f"Bearer {settings.dashscope_api_key}"}


def _dashscope_call_error(stage: str, response: httpx.Response) -> AppError:
    try:
        body = response.json()
        message = str(body.get("message") or body.get("code") or body)[:200]
    except Exception:  # noqa: BLE001
        message = (response.text or "")[:200]
    return AppError(
        ErrorCode.ASR_FAILED,
        f"阿里云{stage}失败，录音已保留",
        detail=f"HTTP {response.status_code}: {message}",
    )


def _upload_to_dashscope(client: httpx.Client, path: Path) -> str:
    """用百炼免费临时存储换一个 oss:// URL；文件必须与后续模型同名。"""
    model = settings.dashscope_asr_model
    response = client.get(
        settings.dashscope_upload_endpoint,
        params={"action": "getPolicy", "model": model},
        headers=_dashscope_auth(),
    )
    if response.status_code != 200:
        raise _dashscope_call_error("文件上传凭证", response)
    policy = (response.json() or {}).get("data") or {}
    upload_dir = str(policy.get("upload_dir") or "").strip("/")
    if not upload_dir or not policy.get("upload_host"):
        raise AppError(
            ErrorCode.ASR_FAILED,
            "阿里云没有返回可用的上传凭证",
            detail="检查 DASHSCOPE_API_KEY / DASHSCOPE_BASE_URL 是否属于同一地域",
        )

    name = f"{uuid.uuid4().hex}{path.suffix or '.wav'}"
    key = f"{upload_dir}/{name}"
    fields = {
        "OSSAccessKeyId": (None, str(policy.get("oss_access_key_id") or "")),
        "Signature": (None, str(policy.get("signature") or "")),
        "policy": (None, str(policy.get("policy") or "")),
        "x-oss-object-acl": (None, str(policy.get("x_oss_object_acl") or "private")),
        "x-oss-forbid-overwrite": (None, str(policy.get("x_oss_forbid_overwrite") or "true")),
        "key": (None, key),
        "success_action_status": (None, "200"),
        "file": (name, path.read_bytes(), "audio/wav"),
    }
    upload = client.post(str(policy["upload_host"]), files=fields)
    if upload.status_code not in (200, 201, 204):
        raise _dashscope_call_error("音频上传", upload)
    return f"oss://{key}"


def _dashscope_result_text(data: dict) -> tuple[str, list[dict]]:
    """解析 qwen3-asr-flash-filetrans / qwen-audio-asr 的结果 JSON。"""
    transcripts = data.get("transcripts")
    texts: list[str] = []
    segments: list[dict] = []
    if isinstance(transcripts, list):
        for item in transcripts:
            if not isinstance(item, dict):
                continue
            text = str(item.get("text") or "").strip()
            if text:
                texts.append(text)
            sentences = item.get("sentences")
            if isinstance(sentences, list):
                for sentence in sentences:
                    if not isinstance(sentence, dict):
                        continue
                    seg_text = str(sentence.get("text") or "").strip()
                    if not seg_text:
                        continue
                    try:
                        confidence = float(sentence.get("confidence", 1.0))
                    except (TypeError, ValueError):
                        confidence = 1.0
                    words = sentence.get("words")
                    if isinstance(words, list) and words:
                        word_conf = []
                        for word in words:
                            if not isinstance(word, dict):
                                continue
                            try:
                                word_conf.append(float(word.get("confidence", 1.0)))
                            except (TypeError, ValueError):
                                pass
                        if word_conf:
                            confidence = sum(word_conf) / len(word_conf)
                    segments.append(
                        {
                            "text": seg_text,
                            "confidence": round(max(0.0, min(1.0, confidence)), 2),
                        }
                    )
    if not texts:
        text = str(data.get("text") or "").strip()
        if text:
            texts.append(text)
    full_text = "\n".join(texts).strip()
    if not segments and full_text:
        segments = [{"text": full_text, "confidence": 1.0}]
    return full_text, segments


def _dashscope_transcription_url(payload: dict) -> str:
    """两种任务结果形状：qwen-audio 在 output.results[]，qwen3 在 output.result。"""
    output = payload.get("output") or {}
    rows: list[object] = []
    results = output.get("results")
    if isinstance(results, list):
        rows.extend(results)
    elif isinstance(results, dict):
        rows.append(results)
    if isinstance(output.get("result"), dict):
        rows.append(output.get("result"))
    for row in rows:
        if not isinstance(row, dict):
            continue
        if row.get("subtask_status") not in (None, "SUCCEEDED"):
            continue
        url = str(row.get("transcription_url") or "").strip()
        if url:
            return url
    return ""


def _transcribe_dashscope(path: Path, original_name: str, duration: float) -> AsrResult:
    model = settings.dashscope_asr_model
    timeout = max(60.0, float(settings.asr_timeout))
    deadline = time.monotonic() + timeout
    auth = _dashscope_auth()
    try:
        with httpx.Client(timeout=timeout) as client:
            oss_url = _upload_to_dashscope(client, path)
            # qwen3-asr-flash-filetrans 用单数 file_url；qwen-audio / paraformer
            # 的文件转写用 file_urls 数组。传错字段会在任务提交后报
            # "A valid file URL is required"。
            if model.startswith("qwen3-asr"):
                file_input = {"file_url": oss_url}
            else:
                file_input = {"file_urls": [oss_url]}

            params: dict = {"channel_id": [0]}
            # qwen3 不开 enable_words 时会把整段合成十几大段；开启后按
            # VAD + 标点切成句子，校对页才能逐句定位。
            if model.startswith("qwen3-asr"):
                params["enable_words"] = True

            submit = client.post(
                f"{settings.dashscope_api_base}/services/audio/asr/transcription",
                headers={
                    **auth,
                    "Content-Type": "application/json",
                    "X-DashScope-Async": "enable",
                    "X-DashScope-OssResourceResolve": "enable",
                },
                json={
                    "model": model,
                    "input": file_input,
                    "parameters": params,
                },
            )
            if submit.status_code != 200:
                raise _dashscope_call_error("转写任务提交", submit)
            task_id = str(((submit.json() or {}).get("output") or {}).get("task_id") or "")
            if not task_id:
                raise AppError(
                    ErrorCode.ASR_FAILED,
                    "阿里云没有返回任务 ID",
                    detail=(submit.text or "")[:200],
                )

            payload: dict = {}
            while time.monotonic() < deadline:
                query = client.get(
                    f"{settings.dashscope_api_base}/tasks/{task_id}", headers=auth
                )
                if query.status_code != 200:
                    raise _dashscope_call_error("转写任务查询", query)
                payload = query.json() or {}
                status = str((payload.get("output") or {}).get("task_status") or "")
                if status == "SUCCEEDED":
                    break
                if status in ("FAILED", "CANCELED"):
                    output = payload.get("output") or {}
                    raise AppError(
                        ErrorCode.ASR_FAILED,
                        "阿里云转写任务失败，录音已保留",
                        detail=str(output.get("message") or output.get("code") or status)[:200],
                    )
                time.sleep(max(1.0, float(settings.dashscope_poll_interval)))
            else:
                raise AppError(
                    ErrorCode.ASR_FAILED,
                    "阿里云转写超时，录音已保留",
                    detail=f"超过 {timeout:.0f} 秒仍未完成，可以稍后重试",
                )

            transcription_url = _dashscope_transcription_url(payload)
            if not transcription_url:
                output = payload.get("output") or {}
                raise AppError(
                    ErrorCode.ASR_FAILED,
                    "阿里云没有返回结果地址",
                    detail=str(output.get("results") or output.get("result") or output)[:200],
                )
            download = client.get(transcription_url)
            if download.status_code != 200:
                raise _dashscope_call_error("转写结果下载", download)
            transcript = download.json() or {}
            text, segments = _dashscope_result_text(transcript)
            if not text:
                raise AppError(
                    ErrorCode.ASR_FAILED,
                    "阿里云没有识别出文字",
                    detail="可能是静音、音量太小或音频格式不支持",
                )
            return AsrResult(
                text=text,
                segments=segments,
                provider="dashscope",
                model=model,
                duration_sec=duration,
            )
    except httpx.HTTPError as exc:
        raise AppError(
            ErrorCode.ASR_FAILED,
            "阿里云转写网络请求失败，录音已保留",
            detail=str(exc)[:200],
        ) from exc


def _parse_json(raw: str) -> dict:
    text = (raw or "").strip()
    left, right = text.find("{"), text.rfind("}")
    if left < 0 or right <= left:
        return {}
    try:
        value = json.loads(text[left : right + 1])
    except json.JSONDecodeError:
        logger.warning("转写脚本输出无法解析：%s", text[:160])
        return {}
    return value if isinstance(value, dict) else {}
