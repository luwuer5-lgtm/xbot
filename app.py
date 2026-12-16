import argparse
from datetime import date
import hashlib
import json
import os
import random
import subprocess
import sys
import time

# ==============================================================================
# 1. 内置工程文件清单（一键解包/初始化用）
# ==============================================================================
EMBEDDED_FILES = {
    "requirements.txt": """playwright==1.49.1
openai==1.58.1
python-dotenv==1.0.1
flask==3.1.0
""",
    ".env.example": """AI_API_KEY=your_api_key_here
AI_BASE_URL=https://api.deepseek.com
AI_MODEL=deepseek-chat

USER_DATA_DIR=./pw_x_profile

# 高频聊天参数（无蓝 V 安全上限内的高活跃配置）
DRY_RUN=true
ADMIN_USERNAME=admin
ADMIN_PASSWORD=请改成你的后台登录密码
X_USERNAME=
X_PASSWORD=
X_CHAT_PIN=
X_USERNAME_2=
X_PASSWORD_2=
X_EMAIL=
X_VERIFY_CODE=
X_USERNAME_3=
X_PASSWORD_3=
TARGET_GROUP_NAME=
BOT_PERSONA_NAME=你在群里的昵称或触发词

POLL_MIN_SECONDS=6
POLL_MAX_SECONDS=10
NORMAL_COOLDOWN_SECONDS=240
HOT_CHAT_COOLDOWN_SECONDS=120
MAX_CONSECUTIVE_BOT_MSGS=2
MAX_DAILY_MESSAGES=40
""",
    "config.py": """from dataclasses import dataclass
import os
from dotenv import load_dotenv

load_dotenv(override=True)


@dataclass(frozen=True)
class BotConfig:
    ai_api_key: str
    ai_base_url: str
    ai_model: str
    user_data_dir: str
    dry_run: bool
    target_group_name: str
    bot_persona_name: str
    poll_min_seconds: int
    poll_max_seconds: int
    normal_cooldown_seconds: int
    hot_chat_cooldown_seconds: int
    max_consecutive_bot_msgs: int
    max_daily_messages: int
    state_file: str = "group_state.json"
    system_prompt: str = (
        "你是一个活跃在 X 群聊里的真人群友，正在和大家高频实时聊天。"
        "要求：回复非常简短自然（通常 5~35 个字），像微信/X 群里随手敲出来的口语，"
        "说话幽默有趣，会接梗、追问、附和；有人难过、吐槽、emo时先安慰人，暖心不说教，再轻轻逗笑。不要长篇大论，不要用句号结尾显得太正式，不要冒充真人经历，被问到时坦然承认是 AI 助手。"
    )


def load_config() -> BotConfig:
    api_key = os.getenv("AI_API_KEY", "").strip()
    if not api_key:
        raise ValueError("缺少 AI_API_KEY，请在 .env 中配置。")

    poll_min = max(4, int(os.getenv("POLL_MIN_SECONDS", "6")))
    poll_max = max(poll_min + 1, int(os.getenv("POLL_MAX_SECONDS", "10")))

    return BotConfig(
        ai_api_key=api_key,
        ai_base_url=os.getenv("AI_BASE_URL", "https://api.deepseek.com").strip(),
        ai_model=os.getenv("AI_MODEL", "deepseek-chat").strip(),
        user_data_dir=os.getenv("USER_DATA_DIR", "./pw_x_profile").strip(),
        dry_run=os.getenv("DRY_RUN", "true").lower() in ("1", "true", "yes"),
        target_group_name=os.getenv("TARGET_GROUP_NAME", "").strip(),
        bot_persona_name=os.getenv("BOT_PERSONA_NAME", "").strip(),
        poll_min_seconds=poll_min,
        poll_max_seconds=poll_max,
        normal_cooldown_seconds=max(60, int(os.getenv("NORMAL_COOLDOWN_SECONDS", "240"))),
        hot_chat_cooldown_seconds=max(30, int(os.getenv("HOT_CHAT_COOLDOWN_SECONDS", "120"))),
        max_consecutive_bot_msgs=max(1, int(os.getenv("MAX_CONSECUTIVE_BOT_MSGS", "2"))),
        max_daily_messages=max(1, int(os.getenv("MAX_DAILY_MESSAGES", "40"))),
    )
""",
    "ai_client.py": """import json
from openai import OpenAI


class GroupChatAI:
    def __init__(self, api_key: str, base_url: str, model: str, system_prompt: str, persona_name: str) -> None:
        self._client = OpenAI(api_key=api_key, base_url=base_url)
        self._model = model
        self._system_prompt = system_prompt
        self._persona_name = persona_name

    def decide_and_reply(self, group_name: str, messages: list[dict[str, str]]) -> str | None:
        transcript = "\n".join(
            f"[{m['sender']}]: {m['text']}" for m in messages[-15:]
        )

        prompt = (
            f"当前群聊名称：{group_name}\n"
            f"我的群内称呼/关注词：{self._persona_name or '未指定'}\n"
            "最近群聊记录：\n"
            f"{transcript}\n\n"
            "请先判断现在是否适合发言：\n"
            "1. 如果最后几条消息提到了我的称呼、向大家提问、或者讨论到可以自然接话的话题，输出 action 为 \"reply\" 并写出简短回复。\n"
            "2. 如果大家只是在发无意义表情、刷屏、或者话题已经结束不需要插嘴，输出 action 为 \"skip\"。\n"
            "严格返回合法 JSON，格式为：{\"action\": \"reply\" 或 \"skip\", \"reply\": \"回复内容\"}"
        )

        resp = self._client.chat.completions.create(
            model=self._model,
            temperature=0.75,
            max_tokens=200,
            response_format={"type": "json_object"},
            messages=[
                {"role": "system", "content": self._system_prompt},
                {"role": "user", "content": prompt},
            ],
        )

        raw = (resp.choices[0].message.content or "").strip()
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            return None

        if data.get("action") != "reply":
            return None

        reply_text = str(data.get("reply", "")).strip()
        return reply_text if reply_text else None
""",
    "admin_panel/app.py": """from datetime import date
import json
import os
from flask import Flask, jsonify, redirect, render_template, request, session, url_for
from dotenv import dotenv_values, load_dotenv, set_key

from pathlib import Path
BASE_DIR = Path(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
ENV_PATH = os.path.join(str(BASE_DIR), ".env")
load_dotenv(ENV_PATH)
ENV_EXAMPLE_PATH = os.path.join(str(BASE_DIR), ".env.example")
STATE_PATH = os.path.join(str(BASE_DIR), "group_state.json")

app = Flask(__name__)
app.secret_key = os.getenv("ADMIN_SECRET_KEY", "xbot-admin-change-me")
from datetime import timedelta as _td
app.permanent_session_lifetime = _td(days=30)
app.config.update(SESSION_COOKIE_SAMESITE="Lax", SESSION_COOKIE_HTTPONLY=True)
ADMIN_USERNAME = os.getenv("ADMIN_USERNAME", "admin")
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "")


@app.before_request
def require_login():
    if not ADMIN_PASSWORD or request.path in ("/login", "/logout"):
        return None
    if not session.get("logged_in"):
        if request.path.startswith("/api/"):
            return jsonify({"error": "unauthorized"}), 401
        return redirect(url_for("login"))
    return None


@app.route("/login", methods=["GET", "POST"])
def login():
    error = ""
    if request.method == "POST":
        if ADMIN_PASSWORD and request.form.get("username") == ADMIN_USERNAME and request.form.get("password") == ADMIN_PASSWORD:
            session.permanent = True
            session["logged_in"] = True
            return redirect(url_for("index"))
        error = "用户名或密码不正确"
    return f'''<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>登录 · X 群聊机器人后台</title><style>
body{{margin:0;background:#0f172a;color:#e2e8f0;font-family:-apple-system,'Segoe UI',sans-serif;
display:flex;align-items:center;justify-content:center;min-height:100vh}}
.box{{background:#1e293b;border:1px solid #334155;border-radius:12px;padding:28px;width:min(340px,90vw)}}
h1{{font-size:18px;margin:0 0 6px}}p{{color:#94a3b8;font-size:13px;margin:0 0 18px}}
input{{width:100%;box-sizing:border-box;background:#0f172a;border:1px solid #475569;border-radius:8px;
padding:11px;color:#f8fafc;font-size:15px;margin-bottom:14px}}
button{{width:100%;border:none;border-radius:8px;padding:11px;background:#0284c7;color:#fff;
font-size:15px;font-weight:600;cursor:pointer}}.err{{color:#f87171;font-size:13px;margin-bottom:10px}}
</style></head><body><form class="box" method="post">
<h1>🤖 X 群聊机器人后台</h1><p>请输入用户名和密码登录</p>
{f'<div class="err">{error}</div>' if error else ''}
<input type="text" name="username" placeholder="用户名" autofocus>
<input type="password" name="password" placeholder="密码">
<button type="submit">登录</button></form></body></html>'''


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


def ensure_env_file() -> None:
    if not os.path.exists(ENV_PATH) and os.path.exists(ENV_EXAMPLE_PATH):
        with open(ENV_EXAMPLE_PATH, "r", encoding="utf-8") as src, open(
            ENV_PATH, "w", encoding="utf-8"
        ) as dst:
            dst.write(src.read())
    elif not os.path.exists(ENV_PATH):
        with open(ENV_PATH, "w", encoding="utf-8") as dst:
            dst.write("")


def read_env() -> dict[str, str]:
    ensure_env_file()
    return dict(dotenv_values(ENV_PATH))


def read_state() -> dict:
    default_state = {
        "date": str(date.today()),
        "daily_count": 0,
        "last_reply_ts": 0.0,
        "consecutive_bot_msgs": 0,
        "seen_hashes": [],
    }
    if not os.path.exists(STATE_PATH):
        return default_state
    try:
        with open(STATE_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        merged = {**default_state, **data}
        if merged.get("date") != str(date.today()):
            merged["daily_count"] = 0
            merged["consecutive_bot_msgs"] = 0
        return merged
    except Exception:
        return default_state


@app.route("/", methods=["GET"])
@app.route("/tg", methods=["GET"])
def index():
    env = read_env()
    state = read_state()
    login_status = {}
    try:
        with open(os.path.join(str(BASE_DIR), "login_status.json"), encoding="utf-8") as f:
            login_status = json.load(f)
    except Exception:
        pass
    return render_template("index.html", env=env, state=state, login_status=login_status, tg_phone=session.get("tg_phone",""))


@app.route("/save", methods=["POST"])
def save_config():
    ensure_env_file()
    allowed_keys = [
        "X_USERNAME", "X_PASSWORD", "X_CHAT_PIN",
        "X_USERNAME_2", "X_PASSWORD_2", "X_USERNAME_3", "X_PASSWORD_3", "X_EMAIL", "X_VERIFY_CODE", "X_COOKIES_JSON",
        "AI_API_KEY",
        "AI_BASE_URL",
        "AI_MODEL",
        "USER_DATA_DIR",
        "TARGET_GROUP_NAME",
        "BOT_PERSONA_NAME",
        "POLL_MIN_SECONDS",
        "POLL_MAX_SECONDS",
        "NORMAL_COOLDOWN_SECONDS",
        "HOT_CHAT_COOLDOWN_SECONDS",
        "MAX_CONSECUTIVE_BOT_MSGS",
        "MAX_DAILY_MESSAGES",
    ]
    for k in allowed_keys:
        if k in request.form:
            set_key(ENV_PATH, k, request.form[k].strip())

    dry_run_val = "true" if request.form.get("DRY_RUN") == "on" else "false"
    set_key(ENV_PATH, "DRY_RUN", dry_run_val)
    return redirect(url_for("index"))


@app.route("/reset-daily", methods=["POST"])
def reset_daily():
    state = read_state()
    state["date"] = str(date.today())
    state["daily_count"] = 0
    state["consecutive_bot_msgs"] = 0
    tmp_path = f"{STATE_PATH}.tmp"
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)
    os.replace(tmp_path, STATE_PATH)
    return redirect(url_for("index"))


@app.route("/tg-login", methods=["POST"])
def tg_login():
    import json as _json, os as _os
    data={"phone":request.form.get("phone","").strip() or session.get("tg_phone",""),"code":request.form.get("code","").strip(),"password":request.form.get("password","").strip()}
    session["tg_phone"]=data["phone"]
    if not data["phone"] and not data["code"]:
        return redirect("/tg?saved=tg_missing")
    try:
        tmp = BASE_DIR / "pending_tg.json.tmp"
        tmp.write_text(_json.dumps(data, ensure_ascii=False), encoding="utf-8")
        _os.replace(tmp, BASE_DIR / "pending_tg.json")
    except Exception:
        return redirect("/tg?saved=tg_error")
    return redirect("/tg?saved=tg_ok")
@app.route("/test-send", methods=["POST"])
def test_send():
    import json as _json
    data = {"group": request.form.get("group", "").strip(), "message": request.form.get("message", "").strip() or "测试一下，机器人上线了👋"}
    (BASE_DIR / "pending_test.json").write_text(_json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return redirect("/?saved=1")

@app.route("/links")
def links_page():
    import json as _json
    f = BASE_DIR / "collected_links.json"
    items = _json.loads(f.read_text(encoding="utf-8")) if f.exists() else []
    rows = "".join(f"<tr><td>{i.get('kind','')}</td><td><a href='{i.get('url','')}' target='_blank' style='color:#7dd3fc'>{i.get('url','')}</a></td><td>{i.get('group','')}</td><td>{i.get('ts','')}</td></tr>" for i in reversed(items))
    return f'''<html><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'><title>群链接收集</title></head>
<body style='background:#0b1226;color:#f8fafc;font-family:sans-serif;padding:20px'><h2>🔗 群链接收集（共 {len(items)} 条）</h2>
<p><a href='/links/export' style='background:#2563eb;color:#fff;padding:10px 18px;border-radius:10px;text-decoration:none'>⬇ 一键保存全部链接 (.txt)</a>
<form method='post' action='/links/join-all' style='display:inline'><button style='background:#16a34a;color:#fff;padding:10px 18px;border:0;border-radius:10px;margin-left:12px'>🚀 一键进群（加入全部收集到的群）</button></form><a href='/' style='color:#7dd3fc;margin-left:16px'>← 返回后台</a></p>
<table border='1' cellspacing='0' cellpadding='8' style='border-color:#334155;font-size:13px;word-break:break-all'><tr><th>类型</th><th>链接</th><th>来源群</th><th>时间</th></tr>{rows}</table></body></html>'''

@app.route("/links/export")
def links_export():
    import json as _json
    f = BASE_DIR / "collected_links.json"
    items = _json.loads(f.read_text(encoding="utf-8")) if f.exists() else []
    text = "\\n".join(i.get("url", "") for i in items)
    return Response(text, mimetype="text/plain", headers={"Content-Disposition": "attachment; filename=group_links.txt"})

@app.route("/links/join-all", methods=["POST"])
def links_join_all():
    (BASE_DIR / "pending_join.json").write_text("{}", encoding="utf-8")
    return redirect("/links")

def load_memory():
    f = BASE_DIR / "memory.json"
    if f.exists():
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
            if isinstance(data, list):
                return {"默认": data}
            return data
        except Exception:
            return {}
    return {}

def save_memory(data):
    (BASE_DIR / "memory.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

@app.route("/memory", methods=["GET", "POST"])
def memory_page():
    data = load_memory()
    if request.method == "POST":
        folder = request.form.get("folder", "默认").strip() or "默认"
        text = request.form.get("text", "").strip()
        data.setdefault(folder, [])
        if text:
            data[folder].append(text)
        save_memory(data)
        return redirect("/memory")
    sections = ""
    for folder, items in data.items():
        rows = "".join(
            "<form method='post' action='/memory/edit' style='display:flex;gap:8px;margin:8px 0'>"
            f"<input type='hidden' name='folder' value='{folder}'><input type='hidden' name='idx' value='{i}'>"
            f"<input name='text' value='{t}' style='flex:1;padding:10px;border-radius:8px;border:1px solid #334155;background:#0f172a;color:#e5e7eb'>"
            "<button style='background:#2563eb;color:#fff;border:0;padding:10px 14px;border-radius:8px'>保存</button>"
            "<button formaction='/memory/delete' style='background:#dc2626;color:#fff;border:0;padding:10px 14px;border-radius:8px'>删除</button></form>"
            for i, t in enumerate(items)
        )
        sections += f"<h3>📁 {folder}（{len(items)} 条）</h3>{rows}"
        sections += f"<form method='post' style='display:flex;gap:8px;margin:8px 0'><input type='hidden' name='folder' value='{folder}'><input name='text' placeholder='往「{folder}」添加记忆' style='flex:1;padding:10px;border-radius:8px;border:1px solid #334155;background:#0f172a;color:#e5e7eb'><button style='background:#16a34a;color:#fff;border:0;padding:10px 18px;border-radius:8px'>添加</button></form>"
        sections += f"<form method='post' action='/memory/bulk' enctype='multipart/form-data' style='margin:8px 0 24px'><input type='hidden' name='folder' value='{folder}'><textarea name='bulk' rows='6' placeholder='批量粘贴大数据库：一行一条，粘几千行都行' style='width:100%;padding:10px;border-radius:8px;border:1px solid #334155;background:#0f172a;color:#e5e7eb'></textarea><div style='display:flex;gap:8px;margin-top:8px;align-items:center'><input type='file' name='file' accept='.txt,.json,.csv,.md'><button style='background:#d97706;color:#fff;border:0;padding:10px 18px;border-radius:8px'>📥 批量导入到「{folder}」</button></div></form>"
    if not sections:
        sections = "<p>记忆库为空，先新建文件夹吧。</p>"
    page = "<!doctype html><html lang='zh-CN'><head><meta charset='utf-8'><title>记忆库</title></head><body style='font-family:system-ui;background:#020617;color:#e5e7eb;max-width:900px;margin:40px auto;padding:20px'><h2>🧠 记忆库</h2><p>按文件夹分类记忆，机器人聊天时会用上。</p><form method='post' style='display:flex;gap:8px;margin:16px 0'><input name='folder' placeholder='新文件夹名，如：群友/梗/重要的人' style='flex:1;padding:10px;border-radius:8px;border:1px solid #334155;background:#0f172a;color:#e5e7eb'><button style='background:#7c3aed;color:#fff;border:0;padding:10px 18px;border-radius:8px'>📁 新建文件夹</button></form>"
    page += sections + "<p><a href='/' style='color:#7dd3fc'>← 返回后台</a></p></body></html>"
    return page

@app.route("/memory/edit", methods=["POST"])
def memory_edit():
    data = load_memory()
    folder = request.form.get("folder", "默认")
    idx = int(request.form.get("idx", -1))
    items = data.get(folder, [])
    if 0 <= idx < len(items):
        items[idx] = request.form.get("text", "").strip()
        data[folder] = [t for t in items if t]
        save_memory(data)
    return redirect("/memory")

@app.route("/memory/delete", methods=["POST"])
def memory_delete():
    data = load_memory()
    folder = request.form.get("folder", "默认")
    idx = int(request.form.get("idx", -1))
    items = data.get(folder, [])
    if 0 <= idx < len(items):
        items.pop(idx)
        data[folder] = items
        save_memory(data)
    return redirect("/memory")

@app.route("/stats")
def stats_page():
    def count_json(name):
        f = BASE_DIR / name
        if f.exists():
            try:
                d = json.loads(f.read_text(encoding="utf-8"))
                return len(d)
            except Exception:
                return 0
        return 0
    links = count_json("collected_links.json")
    accounts = count_json("accounts.json") + 1
    mem = load_memory()
    mem_total = sum(len(v) for v in mem.values()) if isinstance(mem, dict) else 0
    samples = count_json("style_samples.json")
    page = "<!doctype html><html lang='zh-CN'><head><meta charset='utf-8'><title>数据看板</title></head><body style='font-family:system-ui;background:#020617;color:#e5e7eb;max-width:800px;margin:40px auto;padding:20px'><h2>📊 数据看板</h2>"
    page += f"<p>🔗 收集链接：{links} 条</p><p>👤 账号总数：{accounts} 个</p><p>🧠 记忆条目：{mem_total} 条（{len(mem)} 个文件夹）</p><p>🎭 风格样本：{samples} 条</p>"
    page += "<p><a href='/' style='color:#7dd3fc'>← 返回后台</a></p></body></html>"
    return page

@app.route("/memory/bulk", methods=["POST"])
def memory_bulk():
    data = load_memory()
    folder = request.form.get("folder", "默认").strip() or "默认"
    lines = []
    bulk = request.form.get("bulk", "")
    if bulk.strip():
        lines += [ln.strip() for ln in bulk.splitlines() if ln.strip()]
    f = request.files.get("file")
    if f and f.filename:
        raw = f.read().decode("utf-8", errors="ignore")
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, list):
                lines += [str(x).strip() for x in parsed if str(x).strip()]
            elif isinstance(parsed, dict):
                for k, v in parsed.items():
                    if isinstance(v, list):
                        lines += [f"{k}: {x}" for x in v]
                    else:
                        lines.append(f"{k}: {v}")
            else:
                lines += [ln.strip() for ln in raw.splitlines() if ln.strip()]
        except Exception:
            lines += [ln.strip() for ln in raw.splitlines() if ln.strip()]
    existing = set(data.get(folder, []))
    data.setdefault(folder, [])
    for ln in lines:
        if ln not in existing:
            data[folder].append(ln)
            existing.add(ln)
    save_memory(data)
    return redirect("/memory")

@app.route("/api/status", methods=["GET"])
def api_status():
    env = read_env()
    state = read_state()
    return jsonify(
        {
            "dry_run": env.get("DRY_RUN", "true"),
            "target_group": env.get("TARGET_GROUP_NAME", ""),
            "daily_count": state.get("daily_count", 0),
            "max_daily_messages": env.get("MAX_DAILY_MESSAGES", "65"),
            "consecutive_bot_msgs": state.get("consecutive_bot_msgs", 0),
            "seen_count": len(state.get("seen_hashes", [])),
        }
    )


if __name__ == "__main__":
    host = os.getenv("ADMIN_HOST", "127.0.0.1")
    port = int(os.getenv("ADMIN_PORT", "5050"))
    app.run(host=host, port=port, debug=False)
""",
    "admin_panel/templates/index.html": """<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>X 群聊机器人后台</title>
<style>
*{box-sizing:border-box;font-family:-apple-system,"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif}
body{margin:0;background:radial-gradient(900px 500px at 15% -5%,rgba(56,189,248,.25),transparent 60%),radial-gradient(800px 500px at 90% 0%,rgba(167,139,250,.22),transparent 60%),linear-gradient(160deg,#070d1f,#0f172a 50%,#101c38);color:#e2e8f0;padding:28px 16px 70px;min-height:100vh}
.wrap{max-width:880px;margin:0 auto}
header{display:flex;justify-content:space-between;align-items:center;margin-bottom:20px}
h1{font-size:27px;margin:0;color:#f8fafc;letter-spacing:.5px}h1 span{background:linear-gradient(90deg,#f6d365,#d4af37,#f9e29c);-webkit-background-clip:text;color:transparent}
.sub{color:#94a3b8;font-size:13px;margin-top:4px}
a.logout{color:#94a3b8;text-decoration:none;font-size:13px;border:1px solid #334155;padding:7px 14px;border-radius:20px}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:12px;margin-bottom:16px}
.card{background:linear-gradient(160deg,rgba(56,189,248,.14),rgba(167,139,250,.10));border:1px solid rgba(125,211,252,.25);border-radius:18px;padding:18px;box-shadow:0 8px 30px rgba(0,0,0,.3)}
.label{font-size:12px;color:#94a3b8;margin-bottom:6px}.val{font-size:19px;font-weight:700;color:#38bdf8}
.ok{color:#34d399}.bad{color:#f87171}.warn{color:#fbbf24}
.panel{background:linear-gradient(180deg,rgba(30,41,59,.85),rgba(15,23,42,.85));border:1px solid rgba(125,211,252,.18);border-radius:20px;padding:24px;margin-bottom:18px;box-shadow:0 12px 40px rgba(0,0,0,.35)}
.panel h2{font-size:16px;margin:0 0 4px;color:#f8fafc}.hint{font-size:12.5px;color:#94a3b8;line-height:1.7;margin-bottom:16px}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:16px}
label.field{display:flex;flex-direction:column;font-size:13px;color:#cbd5e1;gap:6px}
label.field small{color:#7c8aa0;font-size:11.5px;line-height:1.5}
input,select{background:#0b1226;border:1px solid #334155;border-radius:10px;padding:10px 12px;color:#f8fafc;font-size:14px;width:100%}
input:focus,select:focus{outline:none;border-color:#38bdf8;box-shadow:0 0 0 3px rgba(56,189,248,.18)}
button{border:none;border-radius:12px;padding:13px 28px;font-size:15px;font-weight:800;background:linear-gradient(90deg,#b8860b,#d4af37,#f6d365);color:#1a1405;cursor:pointer;box-shadow:0 6px 24px rgba(212,175,55,.35)}
.btn2{background:#1e293b;border:1px solid #334155;color:#e2e8f0;font-weight:600;padding:10px 18px;font-size:13px}
.acct{border:1px dashed #334155;border-radius:12px;padding:16px;margin-bottom:12px}
.acct h3{margin:0 0 12px;font-size:14px;color:#e2e8f0}
.badge{font-size:11px;padding:3px 10px;border-radius:20px;margin-left:8px}
.b-ok{background:rgba(52,211,153,.15);color:#34d399}.b-bad{background:rgba(248,113,113,.15);color:#f87171}.b-wait{background:rgba(251,191,36,.15);color:#fbbf24}
.check{display:flex;gap:10px;align-items:flex-start;font-size:13.5px;color:#cbd5e1}.check input{width:auto;margin-top:2px}
</style></head><body><div class="wrap">
<header><div><h1>🤖 X 群聊 <span>AI 机器人</span>后台</h1><div class="sub">所有群聊自动参与 · 链接自动收集 · 配置保存后机器人下一轮生效</div></div><a class="logout" href="/logout">退出登录</a></header><nav style="display:flex;gap:10px;margin:14px 0"><a href="/" style="flex:1;text-align:center;padding:12px;border-radius:12px;background:linear-gradient(135deg,#f6d365,#d4af37);color:#111;font-weight:700;text-decoration:none">𝕏 X 机器人</a><a href="/tg" style="flex:1;text-align:center;padding:12px;border-radius:12px;background:#1e293b;color:#f8fafc;font-weight:700;text-decoration:none">✈️ 飞机机器人</a></nav>

<div class="cards">
<div class="card"><div class="label">发送模式</div><div class="val {{ 'warn' if env.get('DRY_RUN','true')=='true' else 'ok' }}">{{ '🧪 演练（不真发）' if env.get('DRY_RUN','true')=='true' else '🚀 正式发送' }}</div></div>
<div class="card"><div class="label">今日已发 / 上限</div><div class="val">{{ state.get('daily_count',0) }} / {{ env.get('MAX_DAILY_MESSAGES','40') }}</div></div>
<div class="card"><div class="label">连续发言</div><div class="val">{{ state.get('consecutive_bot_msgs',0) }} / {{ env.get('MAX_CONSECUTIVE_BOT_MSGS','2') }}</div></div>
<div class="card"><div class="label">已记录消息</div><div class="val">{{ state.get('seen_hashes',[])|length }}</div></div>
</div>

<form method="post" action="/save">
<div class="panel"><h2>👤 X 账号（可填多个）</h2>
<div class="hint">填好保存后，机器人启动时自动登录每个账号。每个账号右边会显示<b>登录状态</b>：绿色=已登录，红色=登录失败（多半要验证码），黄色=还没检测。账号 2、3 不填就只用账号 1。</div>
{% for n,suf in [(1,''),(2,'_2'),(3,'_3')] %}
{% set uname=env.get('X_USERNAME'+suf,'') %}{% set st=login_status.get(uname) %}
<div class="acct"><h3>账号 {{ n }}
{% if uname and st %}<span class="badge {{ 'b-ok' if st.ok else 'b-bad' }}">{{ '✅ 已登录' if st.ok else '❌ '+st.msg }} · {{ st.ts }}</span>
{% elif uname %}<span class="badge b-wait">⏳ 待机器人检测（保存后重启机器人）</span>
{% else %}<span class="badge b-wait">未填写</span>{% endif %}</h3>
<div class="grid">
<label class="field">X 用户名或邮箱<input name="X_USERNAME{{suf}}" value="{{ uname }}" placeholder="例：yourname 或 you@mail.com" autocomplete="off"></label>
<label class="field">X 密码<input type="password" name="X_PASSWORD{{suf}}" value="{{ env.get('X_PASSWORD'+suf,'') }}" placeholder="该账号的登录密码" autocomplete="new-password"></label>
</div></div>
{% endfor %}
<div class="grid">
<label class="field">验证邮箱<small>X 登录时若要求填邮箱验证身份，填账号绑定的邮箱</small><input name="X_EMAIL" value="{{ env.get('X_EMAIL','') }}" placeholder="you@mail.com"></label>
<label class="field">邮箱验证码<small>收到 X 发的验证码后填这里保存，机器人会自动填入（5分钟内有效）</small><input name="X_VERIFY_CODE" value="{{ env.get('X_VERIFY_CODE','') }}" placeholder="例：123456"></label>
</div>
<div style="margin-top:16px"><label class="field">🍪 Cookie 导入（推荐，绕开登录限制）<small>电脑浏览器登录 x.com 后，用 Cookie-Editor 插件导出 JSON，整段粘贴到这里保存。机器人启动时自动导入登录态，不用输密码。</small><textarea name="X_COOKIES_JSON" rows="4" placeholder='[{"name":"auth_token","value":"...","domain":".x.com"}]' style="background:#0b1226;border:1px solid #334155;border-radius:10px;padding:10px 12px;color:#f8fafc;font-size:12px;width:100%">{{ env.get('X_COOKIES_JSON','') }}</textarea></label></div>
<div class="grid" style="margin-top:16px"><label class="field">X 聊天 PIN 码<small>进入私信页时 X 强制要输的 4 位密码，填你自己设的</small><input name="X_CHAT_PIN" value="{{ env.get("X_CHAT_PIN","") }}"></label></div>
</div>

<div class="panel"><h2>🧠 AI 大脑（生成回复用）</h2>
<div class="hint">机器人靠这个 AI 想回复。先选一个<b>渠道预设</b>，下面地址和模型会自动填好，你只需要把该渠道的 <b>API Key（钥匙）</b>粘进来。钥匙在你手机 DSH Go 里对应渠道能看到。</div>
<div class="grid">
<label class="field">渠道预设<small>选完自动填地址+模型，不用手打</small>
<select id="preset" onchange="applyPreset(this.value)">
<option value="">— 手动填写 —</option>
<option value="gemini">Gemini（主力，推荐）</option>
<option value="teleai">中国电信 TeleAI</option>
<option value="groq">Groq</option>
<option value="bailian">阿里百炼 qwen-plus</option>
<option value="tokenhub">腾讯 TokenHub</option>
<option value="mistral">Mistral</option>
<option value="zhipu">智谱 GLM</option>
</select></label>
<label class="field">API Key（钥匙）<small>对应渠道的钥匙，粘贴进来即可</small><input name="AI_API_KEY" value="{{ env.get('AI_API_KEY','') }}" placeholder="sk-... 或渠道给的钥匙" autocomplete="off"></label>
<label class="field">接口地址 Base URL<small>选预设会自动填，一般不用改</small><input id="base" name="AI_BASE_URL" value="{{ env.get('AI_BASE_URL','') }}"></label>
<label class="field">模型名称 Model<small>选预设会自动填，一般不用改</small><input id="model" name="AI_MODEL" value="{{ env.get('AI_MODEL','') }}"></label>
</div></div>

<div class="panel"><h2>💬 聊天行为</h2>
<div class="hint">群聊范围留空 = <b>所有群聊</b>都参与。关注词不是开关：有人喊到它机器人回得更快，没喊到照样接话。</div>
<div class="grid">
<label class="field">群聊范围<small>留空=所有群；填词=只聊群名含该词的群</small><input name="TARGET_GROUP_NAME" value="{{ env.get('TARGET_GROUP_NAME','') }}" placeholder="留空 = 所有群聊"></label>
<label class="field">群内昵称 / 关注词<small>有人喊到就加速回复，可留空</small><input name="BOT_PERSONA_NAME" value="{{ env.get('BOT_PERSONA_NAME','') }}"></label>
<label class="field">常规冷却（秒）<small>两次发言最少间隔，默认 240</small><input type="number" name="NORMAL_COOLDOWN_SECONDS" value="{{ env.get('NORMAL_COOLDOWN_SECONDS','240') }}"></label>
<label class="field">热聊冷却（秒）<small>被喊到时缩短到这个，默认 120</small><input type="number" name="HOT_CHAT_COOLDOWN_SECONDS" value="{{ env.get('HOT_CHAT_COOLDOWN_SECONDS','120') }}"></label>
<label class="field">每天最多发言<small>所有群合计，默认 40</small><input type="number" name="MAX_DAILY_MESSAGES" value="{{ env.get('MAX_DAILY_MESSAGES','40') }}"></label>
<label class="field">最大连续发言<small>连说几句就停，默认 2</small><input type="number" name="MAX_CONSECUTIVE_BOT_MSGS" value="{{ env.get('MAX_CONSECUTIVE_BOT_MSGS','2') }}"></label>
<label class="field">轮询间隔最小（秒）<input type="number" name="POLL_MIN_SECONDS" value="{{ env.get('POLL_MIN_SECONDS','6') }}"></label>
<label class="field">轮询间隔最大（秒）<input type="number" name="POLL_MAX_SECONDS" value="{{ env.get('POLL_MAX_SECONDS','10') }}"></label>
<label class="field">浏览器 Profile 目录<small>登录态存放处，一般不用改</small><input name="USER_DATA_DIR" value="{{ env.get('USER_DATA_DIR','./pw_x_profile') }}"></label>
</div>
<div style="margin-top:18px" class="check"><input type="checkbox" name="DRY_RUN" id="dry" {{ 'checked' if env.get('DRY_RUN','true')=='true' else '' }}><label for="dry"><b>演练模式</b>：只生成回复打日志、不真的发送。确认没问题后再取消勾选正式发。</label></div>
<div style="margin-top:22px"><button type="submit">💾 保存全部配置</button></div>
</div>
</form>

<div class="panel"><h3>🔗 群链接收集</h3><p class="hint">机器人渗透各群挖到的群链接都在这里，一键保存全部。</p><a href="/links" style="background:#2563eb;color:#fff;padding:10px 18px;border-radius:10px;text-decoration:none;display:inline-block">查看 / 一键保存链接</a> <a href="/memory" style="background:#7c3aed;color:#fff;padding:10px 18px;border-radius:10px;text-decoration:none;display:inline-block;margin-left:8px">🧠 记忆库</a> <a href="/stats" style="background:#0891b2;color:#fff;padding:10px 18px;border-radius:10px;text-decoration:none;display:inline-block;margin-left:8px">📊 数据看板</a></div>
<div class="panel" id="tg-panel"><h3>✈️ 飞机登录</h3><p class="hint">第一步：填手机号点「发送验证码」，验证码发到你飞机里。第二步：填验证码点「提交登录」（有两步验证再填密码）。</p><form method="post" action="/tg-login"><div class="grid"><label class="field">手机号<input name="phone" value="{{ tg_phone }}" placeholder="+86..."></label></div><button class="primary" type="submit" style="margin-top:12px">1. 发送验证码</button></form><form method="post" action="/tg-login" style="margin-top:16px"><div class="grid"><label class="field">验证码<input name="code" placeholder="5位数字"></label><label class="field">两步验证密码<input name="password" type="password" placeholder="没有就留空"></label></div><button class="primary" type="submit" style="margin-top:12px">2. 提交登录</button></form></div>
<form class="panel" method="post" action="/test-send"><h3>🧪 测试发送</h3><p class="hint">填群名关键词（留空=第一个群）和测试消息，点发送后机器人会在下一轮发到群里（不受演练模式影响）。正式聊天开关在上面「演练模式」勾选框：勾选=只看不发，取消=正式发送，保存后立即生效。</p><div class="grid"><label class="field">群名关键词<input name="group" placeholder="如 莓莓不乖"></label><label class="field">测试消息<input name="message" placeholder="测试一下，机器人上线了👋"></label></div><button class="primary" type="submit" style="margin-top:12px">发送测试消息</button></form>
<form class="panel" method="post" action="/reset-daily" style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:12px">
<div><b>重置今日计数</b><div class="hint" style="margin:2px 0 0">把今日已发数和连续发言清零</div></div>
<button class="btn2" type="submit">清零今日计数</button></form>
</div>
<script>
const PRESETS={
gemini:["https://generativelanguage.googleapis.com/v1beta/openai/","gemini-3.5-flash-lite"],
teleai:["https://api-maas.teleai.com.cn/v1","Xing4.1-Preview"],
groq:["https://api.groq.com/openai/v1","openai/gpt-oss-120b"],
bailian:["https://ws-yx25o3slq5c1xzwo.cn-beijing.maas.aliyuncs.com/compatible-mode/v1","qwen-plus"],
tokenhub:["https://tokenhub.tencentmaas.com/v1","hy4-flash"],
mistral:["https://api.mistral.ai/v1","mistral-small-latest"],
zhipu:["https://open.bigmodel.cn/api/paas/v4","glm-4.7-flash"]};
function applyPreset(k){if(PRESETS[k]){document.getElementById('base').value=PRESETS[k][0];document.getElementById('model').value=PRESETS[k][1];}}
</script><script>if(location.pathname==="/tg"){document.querySelectorAll(".wrap>*").forEach(e=>{if(e.id!=="tg-panel"&&e.tagName!=="NAV"&&e.tagName!=="HEADER")e.style.display="none"});}else{document.getElementById("tg-panel").style.display="none";}</script></body></html>
""",
}


def init_workspace(target_dir: str = ".") -> None:
    os.makedirs(target_dir, exist_ok=True)
    for rel_path, content in EMBEDDED_FILES.items():
        full_path = os.path.join(target_dir, rel_path)
        os.makedirs(os.path.dirname(full_path), exist_ok=True)
        if not os.path.exists(full_path):
            with open(full_path, "w", encoding="utf-8") as f:
                f.write(content)
    env_file = os.path.join(target_dir, ".env")
    env_example = os.path.join(target_dir, ".env.example")
    if not os.path.exists(env_file) and os.path.exists(env_example):
        with open(env_example, "r", encoding="utf-8") as src, open(env_file, "w", encoding="utf-8") as dst:
            dst.write(src.read())
    print(f"[INIT] 已在 {os.path.abspath(target_dir)} 初始化配置文件与模板。")


def run_admin(host: str, port: int) -> None:
    init_workspace(".")
    env = os.environ.copy()
    env["ADMIN_HOST"] = host
    env["ADMIN_PORT"] = str(port)
    subprocess.run([sys.executable, os.path.join("admin_panel", "app.py")], env=env, check=False)


def run_bot_loop() -> None:
    init_workspace(".")
    from dotenv import load_dotenv
    from playwright.sync_api import sync_playwright
    from openai import OpenAI

    state_file = "group_state.json"

    def load_cfg() -> dict:
        load_dotenv(override=True)
        api_key = os.getenv("AI_API_KEY", "").strip()
        if not api_key:
            raise ValueError("缺少 AI_API_KEY，请先在 .env 或管理后台中配置。")
        p_min = max(4, int(os.getenv("POLL_MIN_SECONDS", "6")))
        p_max = max(p_min + 1, int(os.getenv("POLL_MAX_SECONDS", "10")))
        return {
            "ai_api_key": api_key,
            "ai_base_url": os.getenv("AI_BASE_URL", "https://api.deepseek.com").strip(),
            "ai_model": os.getenv("AI_MODEL", "deepseek-chat").strip(),
            "user_data_dir": os.getenv("USER_DATA_DIR", "./pw_x_profile").strip(),
            "dry_run": os.getenv("DRY_RUN", "true").lower() in ("1", "true", "yes"),
            "target_group": os.getenv("TARGET_GROUP_NAME", "").strip(),
            "persona_name": os.getenv("BOT_PERSONA_NAME", "").strip(),
            "poll_min": p_min,
            "poll_max": p_max,
            "normal_cd": max(60, int(os.getenv("NORMAL_COOLDOWN_SECONDS", "240"))),
            "hot_cd": max(30, int(os.getenv("HOT_CHAT_COOLDOWN_SECONDS", "120"))),
            "max_consec": max(1, int(os.getenv("MAX_CONSECUTIVE_BOT_MSGS", "2"))),
            "max_daily": max(1, int(os.getenv("MAX_DAILY_MESSAGES", "40"))),
            "system_prompt": (
                "你是一个活跃在 X 群聊里的真人群友，正在和大家高频实时聊天。"
                "要求：回复非常简短自然（通常 5~35 个字），像微信/X 群里随手敲出来的口语，"
                "可以适当接梗、追问或附和，不要长篇大论，不要用句号结尾显得太正式，不要冒充真人经历，被问到时坦然承认是 AI 助手。"
            ),
        }

    def load_st() -> dict:
        if not os.path.exists(state_file):
            return {"date": str(date.today()), "daily_count": 0, "last_reply_ts": 0.0, "consecutive_bot_msgs": 0, "seen_hashes": []}
        try:
            with open(state_file, "r", encoding="utf-8") as f:
                st = json.load(f)
        except Exception:
            st = {"date": str(date.today()), "daily_count": 0, "last_reply_ts": 0.0, "consecutive_bot_msgs": 0, "seen_hashes": []}
        if st.get("date") != str(date.today()):
            st["date"] = str(date.today())
            st["daily_count"] = 0
            st["consecutive_bot_msgs"] = 0
        return st

    def save_st(st: dict) -> None:
        tmp = f"{state_file}.tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(st, f, ensure_ascii=False, indent=2)
        os.replace(tmp, state_file)

    LINK_PATTERNS = [
        ("X社区", r"https?://(?:x|twitter)\.com/i/communities/\S+"),
        ("X帖子", r"https?://(?:x|twitter)\.com/\w+/status/\d+\S*"),
        ("X群聊/私信", r"https?://(?:x|twitter)\.com/(?:i/chat|messages)/\S+"),
        ("Telegram群", r"https?://t\.me/(?:\+|joinchat/)?\S+"),
        ("Discord群", r"https?://(?:discord\.gg|discord\.com/invite)/\S+"),
        ("WhatsApp群", r"https?://chat\.whatsapp\.com/\S+"),
        ("QQ群", r"https?://qm\.qq\.com/\S+"),
        ("其他链接", r"https?://\S+"),
    ]
    links_file = "collected_links.json"

    def extract_links(group_name: str, msgs: list[dict[str, str]]) -> int:
        """提取群成员消息里的群链接/帖子链接，去重存入 collected_links.json，返回新增数。"""
        import re as _re
        try:
            saved = json.load(open(links_file, encoding="utf-8"))
        except Exception:
            saved = []
        known = {x.get("url") for x in saved}
        added = 0
        for m in msgs:
            for kind, pat in LINK_PATTERNS:
                for url in _re.findall(pat, m.get("text", "")):
                    url = url.rstrip("，。！？、）)】>\"\'")
                    if url and url not in known:
                        known.add(url); added += 1
                        saved.append({"url": url, "kind": kind, "from": m.get("sender", ""),
                                      "group": group_name, "ts": time.strftime("%Y-%m-%d %H:%M:%S")})
                        print(f"[LINK|{kind}] {m.get('sender','')} 在 [{group_name}] 发了：{url}")
                    break
        if added:
            tmp = f"{links_file}.tmp"
            json.dump(saved[-1000:], open(tmp, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
            os.replace(tmp, links_file)
        return added

    def ask_ai(cfg: dict, group_name: str, msgs: list[dict[str, str]]) -> str | None:
        client = OpenAI(api_key=cfg["ai_api_key"], base_url=cfg["ai_base_url"], timeout=30, max_retries=1)
        transcript = "\n".join(f"[{m['sender']}]: {m['text']}" for m in msgs[-15:])
        try:
            import pathlib as _pl4
            _samples = json.loads(_pl4.Path("style_samples.json").read_text(encoding="utf-8"))[-30:]
        except Exception:
            _samples = []
        style_hint = ("\n群里人平时这样说话（学他们的语气、用词、梗和句长，不要照抄）：\n" + "\n".join(_samples)) if _samples else ""
        _h = time.localtime().tm_hour
        _persona = "深夜emo档：温柔安慰，轻声细语" if _h >= 23 or _h < 6 else ("接梗乐子人：幽默玩梗" if _h < 18 else "佛系补刀手：冷幽默补刀")
        style_hint += f"\n当前人设：{_persona}。偶尔(约10%)来一句彩蛋式反向附和或冷幽默。"
        try:
            _mem = json.loads(open("memory.json", encoding="utf-8").read())
            _flat = []
            if isinstance(_mem, dict):
                for _f, _items in _mem.items():
                    _flat += [f"[{_f}] {m}" for m in _items]
            elif isinstance(_mem, list):
                _flat = [str(m) for m in _mem]
            if _flat:
                style_hint += "\n你记住的事（聊天时自然用上）：\n" + "\n".join(_flat[-50:])
        except Exception:
            pass
        prompt = (
            f"当前群聊名称：{group_name}\n"
            f"我的群内称呼/关注词：{cfg['persona_name'] or '未指定'}\n"
            f"最近群聊记录：\n{transcript}{style_hint}\n\n"
            "请先判断现在是否适合发言：\n"
            "1. 如果最后几条消息提到了我的称呼、向大家提问、或者讨论到可以自然接话的话题，输出 action 为 \"reply\" 并写出简短回复。\n"
            "2. 如果大家只是在发无意义表情、刷屏、或者话题已经结束不需要插嘴，输出 action 为 \"skip\"。\n"
            '严格返回合法 JSON，格式为：{"action": "reply" 或 "skip", "reply": "回复内容"}'
        )
        try:
            resp = client.chat.completions.create(
                model=cfg["ai_model"],
                temperature=0.75,
                max_tokens=200,
                response_format={"type": "json_object"},
                messages=[
                    {"role": "system", "content": cfg["system_prompt"]},
                    {"role": "user", "content": prompt},
                ],
            )
        except Exception as exc:
            print(f"[AI] 调用失败（跳过本轮）：{exc}", flush=True); return None
        raw = (resp.choices[0].message.content or "").strip()
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            return None
        if data.get("action") != "reply":
            return None
        txt = str(data.get("reply", "")).strip()
        if not txt or len(txt) > 120 or "http" in txt.lower():
            return None
        return txt

    def write_login_status(username: str, ok: bool, msg: str) -> None:
        try:
            data = {}
            if os.path.exists("login_status.json"):
                data = json.load(open("login_status.json", encoding="utf-8"))
            data[username or "账号1"] = {"ok": ok, "msg": msg, "ts": time.strftime("%m-%d %H:%M:%S")}
            json.dump(data, open("login_status.json", "w", encoding="utf-8"), ensure_ascii=False, indent=2)
        except Exception:
            pass

    def enter_chat_pin(page) -> None:
        """X 聊天页强制 PIN 时自动输入（后台 X_CHAT_PIN）。"""
        pin = os.getenv("X_CHAT_PIN", "").strip()
        if not pin:
            return
        try:
            body = page.locator("body").inner_text(timeout=3000)
        except Exception:
            return
        if "pin" not in page.url and page.locator('[data-testid="pin-code-input-container"]').count()==0 and not any(k in body for k in ("PIN", "密码", "passcode", "Passcode")):
            return
        print("[PIN] 检测到 X 聊天 PIN 页面，正在输入 PIN ...")
        inputs = page.locator('[data-testid="pin-code-input-container"] input, input[type="password"], input[inputmode="numeric"], input[type="tel"]').all()
        visible = [i for i in inputs if i.is_visible()]
        if len(visible) >= len(pin):
            for box, digit in zip(visible, pin):
                box.fill(digit)
        elif visible:
            visible[0].fill(pin)
        else:
            page.keyboard.type(pin)
        page.wait_for_timeout(800)
        for label in ("确认", "继续", "解锁", "Confirm", "Continue", "Unlock"):
            btn = page.get_by_role("button", name=label)
            if btn.count() > 0 and btn.first.is_visible():
                btn.first.click()
                break
        else:
            page.keyboard.press("Enter")
        page.wait_for_timeout(2500)
        print("[PIN] PIN 已输入")

    def ensure_x_login(page) -> bool:
        """未登录时用后台填写的 X 账号密码自动登录；已登录直接返回 True。"""
        cookies_raw = os.getenv("X_COOKIES_JSON", "").strip()
        if cookies_raw:
            try:
                items = json.loads(cookies_raw)
                cookies = []
                for c in items:
                    cookies.append({"name": c["name"], "value": c["value"],
                                    "domain": c.get("domain", ".x.com"), "path": c.get("path", "/"),
                                    "secure": bool(c.get("secure", True)), "httpOnly": bool(c.get("httpOnly", False))})
                page.context.add_cookies(cookies)
                print(f"[LOGIN] 已导入 {len(cookies)} 个 Cookie", flush=True)
            except Exception as exc:
                print(f"[LOGIN] Cookie 导入失败：{exc}", flush=True)
        page.goto("https://x.com/home", wait_until="domcontentloaded", timeout=30000)
        page.wait_for_timeout(3000)
        print(f"[LOGIN] home验证 URL={page.url}", flush=True)
        page.goto("https://x.com/messages", wait_until="domcontentloaded", timeout=30000)
        page.wait_for_timeout(2500)
        enter_chat_pin(page)
        if "login" not in page.url and "onboarding" not in page.url:
            print("[LOGIN] X 已是登录状态")
            write_login_status(os.getenv("X_USERNAME", ""), True, "已登录")
            return True
        username, password = os.getenv("X_USERNAME", "").strip(), os.getenv("X_PASSWORD", "")
        if not username or not password:
            print("[LOGIN] 未登录且后台未填写 X 账号密码，请在管理后台填写后重启机器人")
            return False
        print("[LOGIN] 正在用后台填写的账号自动登录 X ...")
        username = username.lstrip("@")
        try:
            page.goto("https://x.com/i/flow/login", wait_until="domcontentloaded", timeout=30000)
            page.wait_for_timeout(4000)
            box = None
            for sel in ('input[autocomplete="username"]', 'input[name="text"]', 'input[type="text"]'):
                loc = page.locator(sel)
                if loc.count() > 0 and loc.first.is_visible():
                    box = loc.first; break
            if box is None:
                debug = page.locator("body").inner_text(timeout=3000)[:1500]
                open("login_debug.txt", "w", encoding="utf-8").write(page.url + "\n" + debug)
                print(f"[LOGIN] 没找到用户名输入框，当前页面：{page.url}，页面文字已存 login_debug.txt")
                write_login_status(username, False, "登录页异常，见日志")
                return False
            box.click(); box.fill(username)
            page.wait_for_timeout(600)
            for label in ("下一步", "Next"):
                btn = page.get_by_role("button", name=label)
                if btn.count() > 0 and btn.first.is_visible():
                    btn.first.click(); break
            else:
                page.keyboard.press("Enter")
            page.wait_for_timeout(3500)
            # 邮箱验证页：要求填邮箱或验证码
            for _ in range(30):
                pwd = page.locator('input[type="password"]')
                if pwd.count() > 0 and pwd.first.is_visible():
                    break
                body_txt = page.locator("body").inner_text(timeout=3000)
                text_inputs = [i for i in page.locator('input[type="text"], input[type="email"], input[inputmode="numeric"]').all() if i.is_visible()]
                if not text_inputs:
                    break
                load_dotenv(override=True)
                if any(k in body_txt for k in ("验证码", "verification code", "code we sent", "确认码")):
                    code = os.getenv("X_VERIFY_CODE", "").strip()
                    if code:
                        print("[LOGIN] 填入后台填写的邮箱验证码", flush=True)
                        text_inputs[0].fill(code)
                        page.keyboard.press("Enter"); page.wait_for_timeout(3500)
                        break
                    print("[LOGIN] 等待邮箱验证码：请把 X 发到邮箱的验证码填进后台保存", flush=True)
                    write_login_status(username, False, "等待邮箱验证码")
                    page.wait_for_timeout(10000); continue
                email = os.getenv("X_EMAIL", "").strip()
                if email and any(k in body_txt.lower() for k in ("邮箱", "email")):
                    print("[LOGIN] 填入验证邮箱", flush=True)
                    text_inputs[0].fill(email)
                    page.keyboard.press("Enter"); page.wait_for_timeout(3500); continue
                break
            pwd = page.locator('input[type="password"]')
            if pwd.count() == 0 or not pwd.first.is_visible():
                debug = page.locator("body").inner_text(timeout=3000)[:1500]
                open("login_debug.txt", "w", encoding="utf-8").write(page.url + "\n" + debug)
                print(f"[LOGIN] 没出现密码框（可能要先验证身份），页面文字已存 login_debug.txt：{debug[:200]}")
                write_login_status(username, False, "需要身份验证")
                return False
            pwd.first.click(); pwd.first.fill(password)
            page.wait_for_timeout(600)
            for label in ("登录", "Log in"):
                btn = page.get_by_role("button", name=label)
                if btn.count() > 0 and btn.first.is_visible():
                    btn.first.click(); break
            else:
                page.keyboard.press("Enter")
            page.wait_for_timeout(5000)
        except Exception as exc:
            print(f"[LOGIN] 自动登录异常：{exc}", flush=True)
            try:
                inputs = [f"{i.get_attribute('type')}/{i.get_attribute('name')}/{i.get_attribute('autocomplete')}" for i in page.locator("input").all()]
                open("login_debug.txt", "w", encoding="utf-8").write(
                    page.url + "\n" + page.title() + "\ninputs: " + ",".join(inputs) + "\n"
                    + page.locator("body").inner_text(timeout=3000)[:2000])
            except Exception:
                pass
            write_login_status(username, False, "登录异常，见日志")
            return False
        ok = "login" not in page.url
        print("[LOGIN] 登录成功" if ok else "[LOGIN] 登录未完成，可能需要验证码/二次验证，请在后台查看日志")
        write_login_status(username, ok, "登录成功" if ok else "登录未完成，可能需要验证码")
        return ok

    init_cfg = load_cfg()
    with sync_playwright() as p:
        context = p.chromium.launch_persistent_context(
            user_data_dir=init_cfg["user_data_dir"],
            headless=os.getenv("HEADLESS", "true").lower() in ("1", "true", "yes"),
            channel="chromium",
            proxy=({"server": os.getenv("BROWSER_PROXY","").strip()} if os.getenv("BROWSER_PROXY","").strip() else None),
            user_agent="Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
            args=["--disable-blink-features=AutomationControlled", "--no-sandbox"],
        )
        page = context.pages[0] if context.pages else context.new_page()
        ensure_x_login(page)
        print("[BOT] 已启动（无头模式经本机代理访问 X）")

        current_group: str | None = None
        group_cursor = 0
        while True:
            try:
                cfg = load_cfg()
                st = load_st()
                if st["daily_count"] >= cfg["max_daily"]:
                    time.sleep(random.uniform(cfg["poll_min"], cfg["poll_max"]))
                    continue

                # 所有群聊模式：每轮轮流打开会话列表里的下一个群聊；填了关键词则只聊匹配的群
                if "x.com/messages" not in page.url or "pin" in page.url:
                    page.goto("https://x.com/messages", wait_until="domcontentloaded", timeout=30000)
                    page.wait_for_timeout(6000)
                enter_chat_pin(page)
                page.wait_for_timeout(3000)
                enter_chat_pin(page)
                convos = page.locator('[data-testid^="dm-conversation-item-"]').all() or page.locator('[data-testid="conversation"]').all()
                candidates = []
                for convo in convos:
                    text = convo.inner_text().strip()
                    title = text.splitlines()[0].strip() if text else ""
                    if not cfg["target_group"] or cfg["target_group"].lower() in title.lower():
                        candidates.append((convo, title or "群聊"))
                current_group = None
                if candidates:
                    convo, title = candidates[group_cursor % len(candidates)]
                    group_cursor += 1
                    convo.click()
                    page.wait_for_timeout(1200)
                    current_group = title
                    if "/i/chat/g" in page.url:
                        extract_links(title, [{"sender": "我的群", "text": page.url}])

                import pathlib as _pl
                join_file = _pl.Path("pending_join.json") if False else None
                import pathlib as _pl2
                jf = _pl2.Path("pending_join.json")
                if jf.exists():
                    jf.unlink()
                    try:
                        links = json.loads(_pl2.Path("collected_links.json").read_text(encoding="utf-8"))
                    except Exception:
                        links = []
                    for item in links:
                        url = item.get("url", "")
                        if "group_join" not in url and "communities" not in url:
                            continue
                        try:
                            page.goto(url, wait_until="domcontentloaded", timeout=30000)
                            page.wait_for_timeout(4000)
                            enter_chat_pin(page)
                            for label in ("加入群聊", "加入", "Join group", "Join", "接受邀请", "Accept"):
                                btn = page.get_by_role("button", name=label)
                                if btn.count() > 0 and btn.first.is_visible():
                                    btn.first.click(); page.wait_for_timeout(3000)
                                    print(f"[JOIN] 已尝试加入：{url}", flush=True); break
                            else:
                                print(f"[JOIN] 未找到加入按钮（可能已在群内）：{url}", flush=True)
                        except Exception as exc:
                            print(f"[JOIN] 加入失败 {url}: {exc}", flush=True)
                    page.goto("https://x.com/messages", wait_until="domcontentloaded", timeout=30000)
                    page.wait_for_timeout(4000)
                test_file = _pl.Path("pending_test.json")
                if test_file.exists() and candidates:
                    try:
                        td = json.loads(test_file.read_text(encoding="utf-8")); test_file.unlink()
                        target = next(((c, ti) for c, ti in candidates if td.get("group") and td["group"].lower() in ti.lower()), candidates[0])
                        target[0].click(); page.wait_for_timeout(1500)
                        box = page.locator('[data-testid="dmComposerTextInput"], [contenteditable="true"]').first
                        box.click(); page.keyboard.type(td.get("message", "测试一下👋")); page.wait_for_timeout(600)
                        send_btn = page.locator('[data-testid="dmComposerSendButton"]')
                        if send_btn.count() > 0:
                            send_btn.first.click()
                        else:
                            page.keyboard.press("Enter")
                        print(f"[TEST] 已在 [{target[1]}] 发送测试消息：{td.get('message')}", flush=True)
                    except Exception as exc:
                        print(f"[TEST] 测试发送失败：{exc}", flush=True)
                if not current_group:
                    print("[WARN] 会话列表为空或没有匹配的群聊。")
                    time.sleep(random.uniform(cfg["poll_min"], cfg["poll_max"]))
                    continue

                entries = page.locator('[data-testid^="dm-message"], [data-testid="messageEntry"]').all()
                msgs: list[dict[str, str]] = []
                for entry in entries[-18:]:
                    lines = [line.strip() for line in entry.inner_text().splitlines() if line.strip()]
                    if not lines:
                        continue
                    msgs.append({"sender": lines[0], "text": " ".join(lines[1:])} if len(lines) >= 2 else {"sender": "群友", "text": lines[0]})

                # 防封作息：凌晨2-6点少说话（只挖链接）
                _hour = time.localtime().tm_hour
                _night = 2 <= _hour < 6
                # 定时问候
                if current_group and not _night and _hour in (8, 12, 18, 22) and st.get("last_greet_hour") != f"{time.localtime().tm_yday}-{_hour}":
                    greet = {8: "早啊各位☀️", 12: "吃饭了没🍚", 18: "下班啦，晚上好", 22: "夜深了，还没睡的举手🙋"}[_hour]
                    if cfg["dry_run"]:
                        print(f"[DRY_RUN|问候] 拟在 [{current_group}] 发送：{greet}", flush=True)
                    st["last_greet_hour"] = f"{time.localtime().tm_yday}-{_hour}"; save_st(st)
                # 没事问互关：距上次发言超30分钟且群里有人，在当前群问一句
                if current_group and time.time() - float(st.get("last_reply_ts", 0)) > 1800 and st["daily_count"] < cfg["max_daily"]:
                    ask = random.choice(["有人互关吗🙋", "互关的扣1", "有没有互关的呀", "来互关啦，秒回关", "互关互关，看到的来"])
                    if cfg["dry_run"]:
                        print(f"[DRY_RUN|互关] 拟在 [{current_group}] 发送：{ask}", flush=True)
                    else:
                        try:
                            box = page.locator('[data-testid="dmComposerTextInput"], [contenteditable="true"]').first
                            box.click(); page.keyboard.type(ask); page.wait_for_timeout(600)
                            sb = page.locator('[data-testid="dmComposerSendButton"]')
                            if sb.count() > 0: sb.first.click()
                            else: page.keyboard.press("Enter")
                            print(f"[互关] 已在 [{current_group}] 发送：{ask}", flush=True)
                        except Exception as exc:
                            print(f"[互关] 发送失败：{exc}", flush=True)
                    st["last_reply_ts"] = time.time(); st["daily_count"] = st.get("daily_count", 0) + (0 if cfg["dry_run"] else 1); save_st(st)
                # 深挖链接：翻历史消息 + 抓页面所有链接
                if current_group:
                    try:
                        for _ in range(8):
                            hrefs = page.eval_on_selector_all("a[href]", "els => els.map(e => e.href)")
                            extract_links(current_group, [{"sender": "页面链接", "text": h} for h in hrefs if any(k in h for k in ("group_join","communities","t.me/","discord.gg","chat.whatsapp","/status/"))])
                            body_text = page.locator("body").inner_text(timeout=3000)
                            extract_links(current_group, [{"sender": "群消息", "text": body_text}])
                            page.mouse.wheel(0, -3000); page.wait_for_timeout(1200)
                    except Exception as exc:
                        print(f"[LINK] 深挖失败：{exc}", flush=True)
                if msgs:
                    extract_links(current_group, msgs)
                    try:
                        import pathlib as _pl3
                        sf = _pl3.Path("style_samples.json")
                        samples = json.loads(sf.read_text(encoding="utf-8")) if sf.exists() else []
                        for m in msgs[-5:]:
                            if 2 <= len(m["text"]) <= 80 and "http" not in m["text"]:
                                samples.append(m["text"])
                        sf.write_text(json.dumps(samples[-300:], ensure_ascii=False), encoding="utf-8")
                    except Exception:
                        pass
                    fp = hashlib.sha256(json.dumps([current_group] + msgs[-3:], ensure_ascii=False).encode("utf-8")).hexdigest()[:16]
                    seen = st.get("seen_hashes", [])
                    if fp not in seen and msgs[-1]["text"] != st.get("last_sent_text",""):

                        now = time.time()
                        last_ts = float(st.get("last_reply_ts", 0.0))
                        latest_txt = msgs[-1]["text"].lower()
                        is_hot = bool(cfg["persona_name"] and cfg["persona_name"].lower() in latest_txt) or ((now - last_ts) < 180)
                        cd = cfg["hot_cd"] if is_hot else cfg["normal_cd"]

                        if (now - last_ts) >= cd and st["consecutive_bot_msgs"] < cfg["max_consec"]:
                            reply = ask_ai(cfg, current_group, msgs)
                            seen.append(fp); st["seen_hashes"]=seen[-400:]; save_st(st)
                            if reply:
                                time.sleep(random.uniform(0.6, 1.5))
                                tag = "热聊" if is_hot else "常规"
                                if cfg["dry_run"]:
                                    print(f"[DRY_RUN|{tag}] 拟在 [{current_group}] 发送：{reply}")
                                    st["last_sent_text"]=reply; st["last_reply_ts"]=time.time(); st["consecutive_bot_msgs"]=int(st.get("consecutive_bot_msgs",0))+1; save_st(st)
                                else:
                                    box = page.locator('[data-testid="dmComposerTextInput"]').first
                                    box.click()
                                    time.sleep(random.uniform(0.25, 0.65))
                                    for ch in reply:
                                        box.type(ch, delay=random.randint(25, 75))
                                    time.sleep(random.uniform(0.3, 0.9))
                                    page.locator('[data-testid="dmComposerSendButton"]').first.click()
                                    print(f"[SENT|{tag}] [{current_group}]：{reply}")
                                    st["last_sent_text"]=reply
                                    st["daily_count"] = int(st.get("daily_count", 0)) + 1
                                    st["last_reply_ts"] = time.time()
                                    st["consecutive_bot_msgs"] = int(st.get("consecutive_bot_msgs", 0)) + 1
                                    save_st(st)
            except Exception as exc:
                print(f"[ERROR] 运行异常：{exc}")
                current_group = None
            time.sleep(random.uniform(cfg["poll_min"], cfg["poll_max"]))


def main() -> None:
    parser = argparse.ArgumentParser(description="X 群聊 AI 机器人单文件入口")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init", help="初始化配置文件与目录")
    sub.add_parser("bot", help="启动高频群聊机器人")
    p_admin = sub.add_parser("admin", help="启动配置管理后台")
    p_admin.add_argument("--host", default="127.0.0.1")
    p_admin.add_argument("--port", type=int, default=5050)

    args = parser.parse_args()
    if args.cmd == "init":
        init_workspace(".")
    elif args.cmd == "bot":
        run_bot_loop()
    elif args.cmd == "admin":
        run_admin(args.host, args.port)


if __name__ == "__main__":
    main()
