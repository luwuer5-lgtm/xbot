# Altare 搬家包（2026-12-16 备好，未部署）

广州腾讯机先不动。Altare 这边验证跑通了，再停广州，避免两边同时发。

## 包里有什么
- `bot.py` — Altare 启动入口（启动命令不用改，还是 `python bot.py`），同时拉起后台 + X 机器人 + 飞机机器人，挂了自动重启
- `app.py` — 现在广州跑的 X 机器人+后台，已改两处：① 新加坡不用代理（`BROWSER_PROXY` 不填就不走代理）② 去掉写死的聊天 PIN，改在后台/环境变量填
- `tg_bot.py` — 飞机机器人，已改：登录提交文件和浏览器资料改相对路径、代理可选
- `requirements.txt` / `.gitignore` — 依赖清单；`.env`、Cookie、链接库、记忆库都不进 GitHub

## Altare 设置（照抄）
- 构建命令：`pip install -r requirements.txt && python -m playwright install chromium`（已配好，不用改）
- 启动命令：`python bot.py`（已配好，不用改）
- 内存：xbot 现在只分了 2GiB，资源池 4GiB。两个浏览器偏紧，能调就调到 4GiB
- 环境变量（在 Altare 后台填，不要写进代码/仓库）：`DRY_RUN=true`、`ADMIN_USERNAME`、`ADMIN_PASSWORD`、`ADMIN_SECRET_KEY`（随便一串长的）、`AI_BASE_URL`、`AI_MODEL`、`AI_API_KEY`、`X_COOKIES_JSON`、`X_CHAT_PIN`
- 不要填 `BROWSER_PROXY`（新加坡直连 X/飞机）

## 还差你两步
1. Altare 免费套餐首次部署要电话验证——这个只能你过
2. 代码推到你的 GitHub 仓库 luwuer5-lgtm/xbot（公开仓库，所以密钥只放 Altare 环境变量，绝不进仓库）

## 部署后怎么验（别只看"启动成功"）
1. 打开后台地址，能登录、模式显示「🧪 演练」
2. X 账号状态变绿「已登录」
3. 日志里出现演练拟发送 / 链接收集计数在涨
4. 飞机页填手机号点「发送验证码」，收到码再填码
5. 以上都对了，再决定停广州、要不要正式发送（默认演练，不真发）

## 已知没验的
- 这包只做了语法编译检查，没在 Altare 上真跑过；2GiB 够不够、电话验证后能不能部署，要实测
- 飞机机器人仍只是登录骨架，读群接话还没做（和广州一样）
- 4 个 X 号的轮换还没做，主号在跑，其余号在账号库里
