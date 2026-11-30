# -*- coding: utf-8 -*-
"""通道适配层（骨架核心 · B2 定版施工）。

四种发动机各配一个统一插头，四接口 = 加载 / 推理 / 保活 / 释放；
驻留池只对 adapter 说话，不对具体引擎说话（B2 定版）。
迁移期原则「搬家不装修」：adapter 包装**现有引擎单例**，不重写推理。
"""
from __future__ import annotations

import threading
import time
from pathlib import Path

# ★ #1610：动态根目录（本文件在 src/core/chain_engine/ 下 → parents[3] = 哈文根），
# 不再硬编码安装盘符（用户可能装在任意路径）
_ROOT = Path(__file__).resolve().parents[3]
_SRC = _ROOT / "src"


class ChannelError(Exception):
    pass


class BaseAdapter:
    """统一四接口。channel 名即 registry 里的 channel 字段。"""
    channel = "base"

    def load(self, model_id: str):
        """加载并返回底层引擎句柄（实现方保证单例复用）。"""
        raise NotImplementedError

    def infer(self, handle, payload: dict) -> dict:
        raise NotImplementedError

    def keepalive(self, handle, seconds: int):
        """保活钩子（本地引擎常驻无需动作；云通道可预热线程）。"""

    def release(self, handle):
        """释放（底座/进程内引擎常驻不真释放，仅记账）。"""


# ══ internal：底座内部件（dhash/YOLOX/CLIP/SFace，进程内单例）═══
class InternalAdapter(BaseAdapter):
    channel = "internal"

    def load(self, model_id: str):
        import sys
        if str(_ROOT) not in sys.path:
            sys.path.insert(0, str(_ROOT))
        if str(_SRC) not in sys.path:
            sys.path.insert(0, str(_SRC))
        from src.vision.engines.yolox_engine import YoloxEngine
        from src.vision.engines.clip_engine import ClipEngine
        from src.vision.engines.face_engine import FaceEngine
        base = model_id.rsplit(".", 1)[-1]
        if base == "yolox":
            return _SingletonSlot("chain.yolox", YoloxEngine)
        if base == "clip":
            return _SingletonSlot("chain.clip", ClipEngine)
        if base == "mnv4":
            # 快速分类（2026-11-26）：MobileNetV4 Conv Small，timm 通道，毫秒级 Top-K
            from src.vision.engines.mnv4_engine import Mnv4Engine
            return _SingletonSlot("chain.mnv4", Mnv4Engine)
        if base == "locate":
            # 目标定位（2026-11-26 #1555）：LocateAnything-3B 独立服务 http 通道
            from src.vision.engines.locate_engine import LocateHttpEngine
            return _SingletonSlot("chain.locate", LocateHttpEngine)
        if base == "sface":
            if not FaceEngine.models_ready():
                raise ChannelError("SFace 模型未安装（设置页可下载）；人脸支线缺失不瘫主链")
            return _SingletonSlot("chain.face", FaceEngine)
        if base == "dhash":
            return _NoopSlot("chain.dhash")
        raise ChannelError(f"未知底座部件: {model_id}")

    def infer(self, handle, payload: dict) -> dict:
        return handle.infer(payload)


# ══ llama_cpp：视觉目录条目（★ #1589 按链选模型，不再偷换全局理解槽）═══════
def resolve_vision_gguf(model_id: str) -> dict:
    """组合环声明的视觉模型 → 盘上的 GGUF/mmproj（三步，查无如实报错不代选）：
      ① 视觉目录条目 id（如 qwen3-vl-8b-q4km）→ 目录 dir_name
      ② 直接写目录名（用户自装的 <data/models/vision/名字>）
      ③ 都没有 → ChannelError（B10：缺模型如实报错，不偷换）
    目录里主模型=非 mmproj 的最大 GGUF；mmproj=带 mmproj 的 GGUF。"""
    import sys
    if str(_ROOT) not in sys.path:
        sys.path.insert(0, str(_ROOT))
    if str(_SRC) not in sys.path:
        sys.path.insert(0, str(_SRC))
    mid = model_id.split(":", 1)[1] if model_id.startswith("llama_cpp:") else model_id
    label = mid
    dir_name = mid
    try:
        from src.vision import catalog as vc
        ent = vc.get(mid)
        if ent:
            dir_name, label = ent["dir_name"], ent.get("label", mid)
    except Exception:
        pass
    from pathlib import Path
    from src.vision import config as vcfg
    d = Path(vcfg.MODELS_DIR) / dir_name
    ggufs = sorted(d.glob("*.gguf")) if d.is_dir() else []
    mains = [g for g in ggufs if "mmproj" not in g.name.lower()]
    mms = [g for g in ggufs if "mmproj" in g.name.lower()]
    if not mains or not mms:
        raise ChannelError(
            f"视觉模型「{label}」未安装或不完整（缺主模型或视觉投影文件：{d}），"
            f"请到 设置→视觉引擎 下载（B10：缺模型如实报错，不偷换）")
    return {"gguf": str(max(mains, key=lambda p: p.stat().st_size)),
            "mmproj": str(max(mms, key=lambda p: p.stat().st_size)),
            "dir_name": dir_name, "label": label}


class LlamaCppAdapter(BaseAdapter):
    channel = "llama_cpp"

    def load(self, model_id: str):
        import sys
        if str(_ROOT) not in sys.path:
            sys.path.insert(0, str(_ROOT))
        if str(_SRC) not in sys.path:
            sys.path.insert(0, str(_SRC))
        from src.vision.engines.vlm_engine import build_understand_engine_for
        # ★ #1589（2026-11-27 P0）：按链里选的模型解析盘上 GGUF——旧实现无视 model_id，
        #   一律 build_understand_engine()→全局理解槽→被自导线/钉选偷换成另一份模型
        #   （物流单记 8B、实跑 4B）。同款 GGUF 已注册 Ollama 时由工厂切 Ollama 通道
        #   （#1584 单载裁决，同一份模型非代选）。
        res = resolve_vision_gguf(model_id)
        gguf, mmproj = res["gguf"], res["mmproj"]
        return _SingletonSlot(f"chain.vlm:{res['dir_name']}",
                              lambda: build_understand_engine_for(gguf, mmproj))

    def infer(self, handle, payload: dict) -> dict:
        return handle.infer(payload)


# ══ ollama：本地 REST ══════════════════════════════════════════
class OllamaAdapter(BaseAdapter):
    channel = "ollama"

    def load(self, model_id: str):
        name = model_id.split(":", 1)[1] if ":" in model_id else model_id
        try:
            import urllib.request, json as _json
            with urllib.request.urlopen("http://localhost:11434/api/tags", timeout=1.5) as r:
                names = [m.get("name") for m in _json.loads(r.read()).get("models", [])]
            if not any(n == name or (n or "").startswith(name + ":") for n in names):
                raise ChannelError(f"Ollama 未安装模型 {name}（B10：缺模型如实报错，不偷换）")
        except ChannelError:
            raise
        except Exception as e:
            raise ChannelError(f"Ollama 不可达: {e}")
        return _OllamaSlot(name)

    def infer(self, handle, payload: dict) -> dict:
        return handle.infer(payload)


# ══ cloud：外脑 HTTP ═══════════════════════════════════════════
class CloudAdapter(BaseAdapter):
    channel = "cloud"

    def load(self, model_id: str):
        from ..security_guard import get_permission_mode  # noqa: F401  确认可导入
        return _CloudSlot(model_id)

    def infer(self, handle, payload: dict) -> dict:
        return handle.infer(payload)


# ══ 句柄实现（包装现有引擎，保证单例）══════════════════════════
class _SingletonSlot:
    """惰性单例槽：首个调用者创建，其后全部复用（显存单例共享）。"""
    def __init__(self, key: str, factory):
        self._key, self._factory = key, factory
        self._lock = threading.Lock()
        self._obj = None
        self._prompt_ok = None    # ★ #1568 引擎 infer 是否接受 prompt 参数（惰性探测，缓存）

    def _get(self):
        with self._lock:
            if self._obj is None:
                self._obj = self._factory()
            return self._obj

    def _accepts_prompt(self, obj) -> bool:
        """★ #1568：探测引擎 infer 签名是否带 prompt（VLM 理解引擎有；YOLOX/CLIP 无）。
        探测失败按 False 处理（维持原行为，绝不因新特性弄坏底座环）。"""
        if self._prompt_ok is None:
            try:
                import inspect
                self._prompt_ok = "prompt" in inspect.signature(obj.infer).parameters
            except Exception:
                self._prompt_ok = False
        return self._prompt_ok

    def infer(self, payload: dict) -> dict:
        obj = self._get()
        t0 = time.perf_counter()
        if hasattr(obj, "infer"):
            if getattr(obj, "accepts_payload", False):
                # 定位等需要 prompt/target 的引擎：传完整 payload
                r = obj.infer(payload)
            else:
                img = payload.get("image_path", "")
                prompt = str(payload.get("prompt", "") or "")
                # ★ #1568：prompt 非空且引擎吃得下 → 透传（组合环提示词进 VLM 理解引擎）；
                #   底座检测/索引引擎照旧只吃图（prompt 对它们本来就没意义）
                if prompt and self._accepts_prompt(obj):
                    r = obj.infer(img, prompt=prompt)
                else:
                    r = obj.infer(img)
        else:                                   # callable factory 分支
            r = obj().infer(payload.get("image_path", ""))
        return {"ok": True, "result": r, "elapsed_ms": round((time.perf_counter() - t0) * 1000, 1)}

    def raw(self):
        return self._get()

    def runtime(self) -> str:
        """★ #1589 B1：底层引擎实际运行时（如 ollama / llama_cpp / api），给物流单记账。"""
        try:
            obj = self._get()
            fn = getattr(obj, "runtime", None)
            return str(fn()) if fn else obj.__class__.__name__.lower()
        except Exception:
            return self._key.split(":")[0].replace("chain.", "")


class _NoopSlot:
    """零开销程序部件（dhash 等纯函数在编排器里直调）。"""
    def __init__(self, key):
        self._key = key

    def infer(self, payload: dict) -> dict:
        return {"ok": True, "result": {}, "elapsed_ms": 0.0}

    def raw(self):
        return None

    def runtime(self) -> str:
        return "internal"


class _OllamaSlot:
    def __init__(self, name: str):
        self.name = name

    def infer(self, payload: dict) -> dict:
        import urllib.request, json as _json, time as _t
        body = _json.dumps({
            "model": self.name,
            "messages": [{"role": "user",
                          "content": payload.get("prompt", ""),
                          **({"images": [payload["image_b64"]]} if payload.get("image_b64") else {})}],
            "stream": False,
        }).encode("utf-8")
        req = urllib.request.Request("http://localhost:11434/api/chat", data=body,
                                     headers={"Content-Type": "application/json"})
        t0 = _t.perf_counter()
        with urllib.request.urlopen(req, timeout=payload.get("timeout_s", 120)) as r:
            data = _json.loads(r.read().decode("utf-8"))
        return {"ok": True, "result": data.get("message", {}).get("content", ""),
                "elapsed_ms": round((_t.perf_counter() - t0) * 1000, 1)}

    def raw(self):
        return self.name

    def runtime(self) -> str:
        return "ollama"


class _CloudSlot:
    def __init__(self, model_id: str):
        self.model_id = model_id

    def infer(self, payload: dict) -> dict:
        # 迁移期：云推理统一走现有外脑通道（multi_models current / camp vision），
        # 通道适配在此只做记账与超时包装；直连改造随账单链迁移做。
        import sys
        if str(_ROOT) not in sys.path:
            sys.path.insert(0, str(_ROOT))
        if str(_SRC) not in sys.path:
            sys.path.insert(0, str(_SRC))
        from core import model_manager as mm
        t0 = time.perf_counter()
        text = mm.chat_cloud(payload.get("prompt", "")) if hasattr(mm, "chat_cloud") else ""
        return {"ok": bool(text), "result": text,
                "elapsed_ms": round((time.perf_counter() - t0) * 1000, 1)}

    def raw(self):
        return self.model_id

    def runtime(self) -> str:
        return "cloud"


# ══ vertical：万能模板通道（★ #1571 件4）══════════════════════════
# 用户自装的一切垂直模型（动态适配器插座上的统一身份证）都能进组合——
# 本适配器零特判：不认识任何具体模型，只按 model.engine 分支调垂直层
# 现成的统一执行函数（tool_executor=MusicGen/SD/Bark 类生产件；ollama=对话类）。
# 装了什么类别（canvas_type）就登记什么能力位，能力位原词进配方无白名单。
class VerticalAdapter(BaseAdapter):
    channel = "vertical"

    def load(self, model_id: str):
        import sys
        if str(_ROOT) not in sys.path:
            sys.path.insert(0, str(_ROOT))
        from src.core import vertical_api as va
        vert_id = model_id.split(":", 1)[1] if ":" in model_id else model_id
        m = next((x for x in (getattr(va, "_BUILTIN_MODELS", []) or [])
                  if x.get("id") == vert_id), None) \
            or va._dynamic_models.get(vert_id)
        if not m:
            raise ChannelError(f"垂直模型未登记: {vert_id}（去垂直大脑页确认它已装好）")
        return _VerticalSlot(m)

    def infer(self, handle, payload: dict) -> dict:
        return handle.infer(payload)


class _VerticalSlot:
    """垂直模型统一执行槽：params 从 payload 组装（prompt=上游接力文本/配方提示词）。"""
    _SUPPORTED = ("tool_executor", "ollama")

    def __init__(self, model: dict):
        self._m = model

    def infer(self, payload: dict) -> dict:
        t0 = time.perf_counter()
        engine = self._m.get("engine", "tool_executor")
        params = {"prompt": str(payload.get("prompt", "") or "")}
        # 上游环若给了文本，也放进 text 键（表单型垂直模型常用 text 字段）
        up = payload.get("step_output")
        if up and not params["prompt"]:
            params["prompt"] = _stringify_upstream(up)
        if params["prompt"]:
            params.setdefault("text", params["prompt"])
        try:
            if engine == "tool_executor":
                from src.core.vertical_api import _execute_via_tool_executor
                r = _execute_via_tool_executor(self._m, params)
            elif engine == "ollama":
                from src.core.vertical_api import _execute_via_ollama
                r = _execute_via_ollama(self._m, params)
            else:
                return {"ok": False, "elapsed_ms": 0.0,
                        "result": f"垂直模型 {self._m.get('id')} 引擎类型 {engine} 暂不支持入组合"
                                  "（目前支持 tool_executor 生成件与 ollama 对话件）"}
            ok = bool(r.get("success", True)) and not r.get("error")
            return {"ok": ok, "result": r.get("data", r),
                    "elapsed_ms": round((time.perf_counter() - t0) * 1000, 1),
                    "error": r.get("error") if not ok else ""}
        except Exception as e:
            return {"ok": False, "result": f"垂直模型执行失败: {e}",
                    "elapsed_ms": round((time.perf_counter() - t0) * 1000, 1)}

    def raw(self):
        return self._m.get("id")


def _stringify_upstream(up) -> str:
    """上游环输出 → 本环可吃的文本（str 直用；dict 取常见文本字段；兜底 JSON 截断）。"""
    if isinstance(up, str):
        return up
    if isinstance(up, dict):
        for k in ("text", "description", "result", "content", "answer"):
            v = up.get(k)
            if isinstance(v, str) and v.strip():
                return v
        try:
            import json as _j
            return _j.dumps(up, ensure_ascii=False)[:4000]
        except Exception:
            return str(up)[:4000]
    return str(up)[:4000]


# ══ 适配器注册表 ═══════════════════════════════════════════════
ADAPTERS: dict[str, BaseAdapter] = {
    "internal": InternalAdapter(),
    "llama_cpp": LlamaCppAdapter(),
    "ollama": OllamaAdapter(),
    "cloud": CloudAdapter(),
    "vertical": VerticalAdapter(),   # ★ #1571 件4 万能模板通道
}


def get_adapter(channel: str) -> BaseAdapter:
    a = ADAPTERS.get(channel)
    if a is None:
        raise ChannelError(f"未登记的引擎通道: {channel}（B2：四种发动机各一插头）")
    return a
