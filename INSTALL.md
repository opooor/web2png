# E-ink 网页抓图工具 — 完整安装指导

> 基于实际部署测试编写，适用于 NAS / PC / 轻量级服务器 / GitHub Actions

---

## 一、环境要求

| 项目 | 最低要求 | 推荐 |
|------|---------|------|
| Python | 3.8+ | 3.10+ |
| 内存 | 512MB | 1GB+ |
| 磁盘 | 1GB | 5GB+（含浏览器缓存） |
| 网络 | 可访问互联网 | — |
| 系统 | Linux / macOS / Windows(WSL) | Ubuntu 20.04+ |

---

## 二、安装步骤

### 步骤 1：克隆/下载项目

```bash
cd /opt  # 或你喜欢的目录
git clone <你的仓库地址> eink-screenshot
cd eink-screenshot
```

### 步骤 2：创建虚拟环境（推荐）

```bash
python3 -m venv venv
source venv/bin/activate  # Linux/macOS
# 或 venv\Scripts\activate  # Windows
```

### 步骤 3：切换国内 PyPI 源（中国大陆用户）

```bash
pip config set global.index-url https://pypi.tuna.tsinghua.edu.cn/simple
```

可选其他源：
- 阿里云：`https://mirrors.aliyun.com/pypi/simple/`
- 腾讯云：`https://mirrors.cloud.tencent.com/pypi/simple/`

### 步骤 4：安装 Python 依赖

```bash
pip install -r requirements.txt
```

> **注意**：`requirements.txt` 中 Playwright 固定为 `1.48.0`，这是经测试国内镜像可正常下载浏览器的版本。请勿自行升级到 1.60.0+，否则 Chromium 浏览器下载会 404。

### 步骤 5：安装 Chromium 浏览器

Playwright 需要下载专用的 Chromium 浏览器（约 165MB）。

#### 中国大陆用户（推荐）

使用淘宝镜像加速下载：

```bash
PLAYWRIGHT_DOWNLOAD_HOST=https://registry.npmmirror.com/-/binary/playwright playwright install chromium
```

#### 海外用户

```bash
playwright install chromium
```

#### 验证安装

```bash
python -c "from playwright.sync_api import sync_playwright; p = sync_playwright().start(); print('Chromium 路径:', p.chromium.executable_path); p.stop()"
```

正常应输出类似：
```
Chromium 路径: /root/.cache/ms-playwright/chromium-1140/chrome-linux/chrome
```

---

## 三、启动服务

### 开发模式

```bash
python app.py
```

服务启动后输出：
```
==================================================
E-ink Screenshot Tool
轻量级网页抓图工具
==================================================
截图目录: /opt/eink-screenshot/screenshots
缓存目录: /opt/eink-screenshot/cache
访问地址: http://localhost:5000
==================================================
 * Running on all addresses (0.0.0.0)
 * Running on http://127.0.0.1:5000
```

### 生产模式（推荐）

使用 Gunicorn 作为 WSGI 服务器：

```bash
pip install gunicorn
gunicorn -w 1 -b 0.0.0.0:5000 app:app
```

> 注意：`-w 1` 是必须的，因为截图使用了进程锁，多 worker 会导致并发问题。

### 后台运行

```bash
nohup python app.py > app.log 2>&1 &
```

---

## 四、验证测试

### 测试 1：Web 界面

浏览器访问：`http://<服务器IP>:5000`

应看到可视化配置页面，包含：
- URL 输入框
- 宽度/高度设置
- 灰度级别选择（2/4/8/16级）
- 截图模式选择
- 输出格式选择

### 测试 2：API 接口

```bash
# 基础截图
curl -s "http://localhost:5000/api/screenshot?url=https://example.com" | python -m json.tool

# 自定义参数（1024x758，16级灰度）
curl -s "http://localhost:5000/api/screenshot?url=https://example.com&width=1024&height=758&grayscale=16&mode=viewport&fmt=png" | python -m json.tool

# 直接下载图片
curl -o screenshot.png "http://localhost:5000/api/screenshot?url=https://example.com&download=true"
```

正常返回示例：
```json
{
    "success": true,
    "data": {
        "image_url": "/screenshots/6ba81a6bea23a9e7acd99f794aef39e9.png",
        "resolution": {"width": 1024, "height": 758},
        "grayscale": 16,
        "format": "png",
        "size_kb": 11,
        "processing_time_ms": 95,
        "cached": false,
        "mode": "viewport"
    }
}
```

### 测试 3：不同灰度级别

```bash
# 2级灰度（纯黑白）
curl -s "http://localhost:5000/api/screenshot?url=https://example.com&grayscale=2" | python -m json.tool

# 4级灰度
curl -s "http://localhost:5000/api/screenshot?url=https://example.com&grayscale=4" | python -m json.tool

# 8级灰度
curl -s "http://localhost:5000/api/screenshot?url=https://example.com&grayscale=8" | python -m json.tool
```

---

## 五、URL 参数速查表

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|------|------|------|--------|------|
| `url` | string | ✅ | — | 目标网页 URL |
| `width` | int | ❌ | 1024 | 输出宽度（100-4096） |
| `height` | int | ❌ | 758 | 输出高度（100-4096） |
| `grayscale` | int | ❌ | 16 | 灰度级别：2/4/8/16 |
| `mode` | string | ❌ | viewport | 截图模式：viewport/full/element/page |
| `fmt` | string | ❌ | png | 输出格式：png/jpg |
| `quality` | int | ❌ | 85 | JPG 质量（1-100） |
| `download` | bool | ❌ | false | 直接返回图片文件 |

**分享链接示例**：
```
http://localhost:5000/api/screenshot?url=https://news.ycombinator.com&width=1024&height=758&grayscale=16&mode=viewport&fmt=png&download=true
```

---

## 六、常见问题

### Q1：Playwright 安装 Chromium 时报 404

**原因**：Playwright 版本太新，国内镜像尚未同步对应版本的 Chromium。

**解决**：使用 `requirements.txt` 中固定的 `playwright==1.48.0` 版本，配合淘宝镜像下载。

```bash
pip install "playwright==1.48.0"
PLAYWRIGHT_DOWNLOAD_HOST=https://registry.npmmirror.com/-/binary/playwright playwright install chromium
```

### Q2：`playwright install chromium` 卡住不动

**原因**：网络连接超时或锁文件残留。

**解决**：
```bash
# 清除锁文件
rm -rf ~/.cache/ms-playwright/__dirlock

# 重新安装
PLAYWRIGHT_DOWNLOAD_HOST=https://registry.npmmirror.com/-/binary/playwright playwright install chromium
```

### Q3：启动服务后截图返回 500 错误

**原因**：Chromium 浏览器未正确安装或路径错误。

**解决**：
```bash
# 验证 Chromium 是否存在
python -c "from playwright.sync_api import sync_playwright; p = sync_playwright().start(); print(p.chromium.executable_path); p.stop()"

# 如果不存在，重新安装
playwright install chromium
```

### Q4：pip 安装时报 `Cannot uninstall 'blinker'`

**原因**：系统预装的 blinker 与 pip 版本冲突。

**解决**：
```bash
pip install --ignore-installed -r requirements.txt
```

### Q5：截图中文网页显示乱码

**原因**：系统缺少中文字体。

**解决**：
```bash
# Ubuntu/Debian
sudo apt-get install fonts-wqy-zenhei fonts-wqy-microhei

# 或安装完整字体包
sudo apt-get install fonts-noto-cjk
```

### Q6：如何在 NAS 上持久化运行

使用 systemd 服务（Linux）：

```bash
sudo tee /etc/systemd/system/eink-screenshot.service << 'EOF'
[Unit]
Description=E-ink Screenshot Tool
After=network.target

[Service]
Type=simple
User=your-user
WorkingDirectory=/opt/eink-screenshot
ExecStart=/opt/eink-screenshot/venv/bin/python app.py
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF

sudo systemctl daemon-reload
sudo systemctl enable eink-screenshot
sudo systemctl start eink-screenshot
```

---

## 七、目录结构

```
eink-screenshot/
├── app.py              # 主程序（Flask + Playwright + Pillow）
├── requirements.txt    # Python 依赖
├── INSTALL.md          # 本安装指导
├── README.md           # 项目说明
├── Dockerfile          # Docker 配置（可选）
├── templates/
│   └── index.html      # Web 前端页面
├── screenshots/        # 截图输出目录（自动创建）
└── cache/              # 缓存目录（自动创建）
```

---

## 八、卸载

```bash
# 停止服务
pkill -f "python app.py"

# 删除项目目录
rm -rf /opt/eink-screenshot

# 删除 Chromium 浏览器（可选）
rm -rf ~/.cache/ms-playwright

# 删除虚拟环境（如使用）
rm -rf /opt/eink-screenshot/venv
```

---

## 九、版本记录

| 日期 | 版本 | 说明 |
|------|------|------|
| 2025-06-06 | v1.0 | 初始版本，Playwright 1.48.0，Chromium 130 |

---

> 如有其他问题，请检查 `app.py` 同级目录下的日志输出，或查看 Flask 控制台错误信息。
