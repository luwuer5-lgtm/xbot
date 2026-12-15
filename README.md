# xbot
Playwright 无头浏览器版 X 机器人：回复 @提及、点赞时间线、偶尔发帖，每日限量，只在 ACTIVE_HOURS 内活动。

## 运行
- Docker：`docker build -t xbot . && docker run --env-file .env xbot`
- 直接：`pip install -r requirements.txt && playwright install --with-deps chromium && python bot.py`

## 环境变量
见 `.env.example`。`X_COOKIE` 用浏览器 Cookie Editor 导出的 Header String。cookie 失效时日志会提示「cookie 失效」。
先用 `DRY_RUN=1` 试跑，只记录不点。
