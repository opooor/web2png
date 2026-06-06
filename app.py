#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
E-ink Screenshot Tool
轻量级网页抓图工具，专为16级灰度墨水屏优化
支持NAS/PC/服务器部署，零外部依赖
"""

import os
import re
import json
import hashlib
import socket
import ipaddress
import time
import threading
from urllib.parse import urlparse
from datetime import datetime, timedelta

from flask import Flask, request, jsonify, render_template, send_file, Response
from playwright.sync_api import sync_playwright
from PIL import Image, ImageEnhance, ImageFilter

# ==================== 配置 ====================
APP_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(APP_DIR, "config.json")

# 加载配置文件
def load_config():
    """从 config.json 加载配置，文件不存在则使用默认值"""
    defaults = {
        "port": 8964,
        "host": "0.0.0.0",
        "screenshot_timeout": 30,
        "max_cache_size_gb": 5,
        "max_image_size_mb": 10,
        "default_width": 1024,
        "default_height": 758,
        "default_grayscale": 16
    }
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                user_config = json.load(f)
                defaults.update(user_config)
        except Exception:
            pass
    return defaults

CONFIG = load_config()

SCREENSHOTS_DIR = os.path.join(APP_DIR, "screenshots")
CACHE_DIR = os.path.join(APP_DIR, "cache")
MAX_CACHE_SIZE_GB = CONFIG["max_cache_size_gb"]
MAX_IMAGE_SIZE_MB = CONFIG["max_image_size_mb"]
SCREENSHOT_TIMEOUT = CONFIG["screenshot_timeout"]
DEFAULT_WIDTH = CONFIG["default_width"]
DEFAULT_HEIGHT = CONFIG["default_height"]
DEFAULT_GRAYSCALE = CONFIG["default_grayscale"]
SERVER_PORT = CONFIG["port"]
SERVER_HOST = CONFIG["host"]

# 创建目录
os.makedirs(SCREENSHOTS_DIR, exist_ok=True)
os.makedirs(CACHE_DIR, exist_ok=True)

app = Flask(__name__)

# 进程锁，限制同时只能处理1个截图请求
screenshot_lock = threading.Lock()

# ==================== 安全校验 ====================

def is_private_ip(ip_str):
    """检查IP是否为内网地址"""
    try:
        ip = ipaddress.ip_address(ip_str)
        return ip.is_private or ip.is_loopback or ip.is_reserved or ip.is_multicast
    except ValueError:
        return False


def validate_url(url):
    """验证URL安全性，防止SSRF攻击"""
    if not url or not isinstance(url, str):
        return False, "URL不能为空"
    
    # 解析URL
    try:
        parsed = urlparse(url)
    except Exception:
        return False, "URL格式无效"
    
    # 检查协议
    if parsed.scheme not in ("http", "https"):
        return False, f"不支持的协议: {parsed.scheme}，仅支持http/https"
    
    # 检查域名/IP
    hostname = parsed.hostname
    if not hostname:
        return False, "URL缺少主机名"
    
    # 拒绝localhost和常见内网域名
    lower_host = hostname.lower()
    blocked_hosts = {"localhost", "127.0.0.1", "0.0.0.0", "::1"}
    if lower_host in blocked_hosts:
        return False, "禁止访问本地地址"
    
    # 解析DNS并检查IP
    try:
        resolved_ip = socket.gethostbyname(hostname)
        if is_private_ip(resolved_ip):
            return False, "禁止访问内网地址"
    except socket.gaierror:
        # DNS解析失败，可能是域名不存在，允许继续（渲染时会失败）
        pass
    
    return True, None


# ==================== 缓存管理 ====================

def get_cache_key(url, width, height, grayscale, mode, fmt, quality):
    """生成缓存Key"""
    key_str = f"{url}|{width}|{height}|{grayscale}|{mode}|{fmt}|{quality}"
    return hashlib.md5(key_str.encode()).hexdigest()


def get_cache_path(cache_key, fmt):
    """获取缓存文件路径"""
    return os.path.join(CACHE_DIR, f"{cache_key}.{fmt}")


def is_cache_valid(cache_path):
    """检查缓存是否有效（未过期）"""
    if not os.path.exists(cache_path):
        return False
    
    # 检查修改时间，24小时内有效
    mtime = datetime.fromtimestamp(os.path.getmtime(cache_path))
    if datetime.now() - mtime > timedelta(hours=24):
        return False
    
    return True


def clean_expired_cache():
    """清理过期缓存文件"""
    try:
        now = datetime.now()
        for filename in os.listdir(CACHE_DIR):
            filepath = os.path.join(CACHE_DIR, filename)
            if os.path.isfile(filepath):
                mtime = datetime.fromtimestamp(os.path.getmtime(filepath))
                if now - mtime > timedelta(hours=24):
                    os.remove(filepath)
    except Exception:
        pass


def enforce_cache_size_limit():
    """强制执行缓存大小限制"""
    try:
        max_size = MAX_CACHE_SIZE_GB * 1024 * 1024 * 1024
        files = []
        total_size = 0
        
        for filename in os.listdir(CACHE_DIR):
            filepath = os.path.join(CACHE_DIR, filename)
            if os.path.isfile(filepath):
                size = os.path.getsize(filepath)
                mtime = os.path.getmtime(filepath)
                files.append((filepath, size, mtime))
                total_size += size
        
        if total_size > max_size:
            # 按修改时间排序，删除最旧的
            files.sort(key=lambda x: x[2])
            for filepath, size, _ in files:
                if total_size <= max_size:
                    break
                os.remove(filepath)
                total_size -= size
    except Exception:
        pass


# ==================== 图像处理 ====================

def process_image(image_path, width, height, grayscale, fmt, quality):
    """处理图片：调整尺寸、灰度转换、量化、锐化"""
    with Image.open(image_path) as img:
        # 转换为RGB（处理RGBA或P模式）
        if img.mode in ("RGBA", "P"):
            img = img.convert("RGB")
        
        # 调整尺寸
        img = img.resize((width, height), Image.LANCZOS)
        
        # 步骤1: 灰度化（256级）
        img_gray = img.convert("L")
        
        # 步骤2: 对比度增强（CLAHE效果，使用自适应增强）
        enhancer = ImageEnhance.Contrast(img_gray)
        img_enhanced = enhancer.enhance(1.5)
        
        # 步骤3: 灰度量化
        if grayscale < 256:
            img_quantized = quantize_grayscale(img_enhanced, grayscale)
        else:
            img_quantized = img_enhanced
        
        # 步骤4: 文字锐化
        img_sharpened = img_quantized.filter(ImageFilter.UnsharpMask(radius=2, percent=150, threshold=3))
        
        # 步骤5: 保存
        output_path = image_path
        if fmt.lower() == "jpg" or fmt.lower() == "jpeg":
            # JPG需要转换回RGB
            img_final = img_sharpened.convert("RGB")
            img_final.save(output_path, "JPEG", quality=quality, optimize=True)
        else:
            img_sharpened.save(output_path, "PNG", optimize=True)
        
        return output_path


def quantize_grayscale(img, levels):
    """将256级灰度图像量化为指定级别"""
    if levels >= 256:
        return img
    
    # 计算量化步长
    step = 256 // levels
    
    # 使用点运算进行量化
    def quantize_pixel(p):
        return min(255, (p // step) * step + step // 2)
    
    # 创建查找表
    lut = [quantize_pixel(i) for i in range(256)]
    
    return img.point(lut)


# ==================== 截图功能 ====================

def take_screenshot(url, width, height, mode, selector, output_path):
    """使用Playwright截取网页"""
    with sync_playwright() as p:
        # 启动浏览器（无头模式）
        browser = p.chromium.launch(headless=True)
        
        try:
            context = browser.new_context(
                viewport={"width": width, "height": height},
                user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
            )
            page = context.new_page()
            
            # 导航到目标页面，等待网络空闲
            page.goto(url, wait_until="networkidle", timeout=SCREENSHOT_TIMEOUT * 1000)
            
            # 额外等待：确保页面渲染完成
            # 1. 等待页面加载事件
            page.wait_for_load_state("load", timeout=5000)
            # 2. 短暂等待让JS渲染和动画完成
            page.wait_for_timeout(1500)
            
            # 根据模式截图
            if mode == "viewport":
                page.screenshot(path=output_path, full_page=False)
            elif mode == "full":
                page.screenshot(path=output_path, full_page=True)
            elif mode == "element":
                # 支持自定义CSS选择器，默认截取body
                selector_str = selector if selector else "body"
                try:
                    element = page.locator(selector_str).first
                    # 等待元素可见
                    element.wait_for(state="visible", timeout=5000)
                    element.screenshot(path=output_path)
                except Exception as e:
                    raise Exception(f"元素截取失败，选择器 '{selector_str}' 未找到或不可见: {str(e)}")
            elif mode == "page":
                # 分页模式：截取视口，多页由调用方处理
                page.screenshot(path=output_path, full_page=False)
            else:
                page.screenshot(path=output_path, full_page=False)
            
            context.close()
        finally:
            browser.close()
    
    return output_path


# ==================== API路由 ====================

@app.route("/")
def index():
    """Web前端页面"""
    return render_template("index.html")


@app.route("/api/screenshot", methods=["GET"])
def api_screenshot():
    """截图API"""
    start_time = time.time()
    
    # 获取参数
    url = request.args.get("url", "").strip()
    width = request.args.get("width", DEFAULT_WIDTH, type=int)
    height = request.args.get("height", DEFAULT_HEIGHT, type=int)
    grayscale = request.args.get("grayscale", DEFAULT_GRAYSCALE, type=int)
    mode = request.args.get("mode", "viewport").strip().lower()
    selector = request.args.get("selector", "").strip()
    fmt = request.args.get("format", "png").strip().lower()
    quality = request.args.get("quality", 85, type=int)
    
    # 参数验证
    if not url:
        return jsonify({
            "success": False,
            "error": {
                "code": "INVALID_URL",
                "message": "URL不能为空",
                "suggestion": "请提供有效的网页URL"
            }
        }), 400
    
    # 宽度验证
    if width < 100 or width > 4096:
        return jsonify({
            "success": False,
            "error": {
                "code": "INVALID_PARAMETER",
                "message": "参数验证失败",
                "details": {"width": "宽度必须为100-4096之间的整数"},
                "suggestion": "请修正宽度参数"
            }
        }), 400
    
    # 高度验证
    if height < 100 or height > 4096:
        return jsonify({
            "success": False,
            "error": {
                "code": "INVALID_PARAMETER",
                "message": "参数验证失败",
                "details": {"height": "高度必须为100-4096之间的整数"},
                "suggestion": "请修正高度参数"
            }
        }), 400
    
    # 灰度级别验证
    if grayscale not in (2, 4, 8, 16):
        return jsonify({
            "success": False,
            "error": {
                "code": "UNSUPPORTED_GRAYSCALE",
                "message": "灰度级别不支持",
                "details": {"grayscale": "灰度级别必须为 2、4、8、16 之一"},
                "suggestion": "请选择支持的灰度级别"
            }
        }), 400
    
    # 格式验证
    if fmt not in ("png", "jpg", "jpeg"):
        fmt = "png"
    if fmt == "jpeg":
        fmt = "jpg"
    
    # 质量验证
    if quality < 1 or quality > 100:
        quality = 85
    
    # 模式验证
    if mode not in ("viewport", "full", "element", "page"):
        mode = "viewport"
    
    # 安全校验
    is_safe, error_msg = validate_url(url)
    if not is_safe:
        return jsonify({
            "success": False,
            "error": {
                "code": "FORBIDDEN_URL",
                "message": error_msg,
                "suggestion": "请使用公开的网页URL"
            }
        }), 403
    
    # 生成缓存Key（包含selector）
    cache_key = get_cache_key(url, width, height, grayscale, mode + (f"|{selector}" if selector else ""), fmt, quality)
    cache_path = get_cache_path(cache_key, fmt)
    
    # 检查缓存
    if is_cache_valid(cache_path):
        processing_time = int((time.time() - start_time) * 1000)
        file_size = os.path.getsize(cache_path) // 1024
        
        # 如果请求直接返回图片
        if request.args.get("download", "false").lower() == "true":
            return send_file(cache_path, mimetype=f"image/{fmt}")
        
        return jsonify({
            "success": True,
            "data": {
                "image_url": f"/screenshots/{cache_key}.{fmt}",
                "format": fmt,
                "size_kb": file_size,
                "resolution": {"width": width, "height": height},
                "grayscale": grayscale,
                "mode": mode,
                "cached": True,
                "processing_time_ms": processing_time
            }
        })
    
    # 获取锁，限制并发
    if not screenshot_lock.acquire(blocking=False):
        return jsonify({
            "success": False,
            "error": {
                "code": "RATE_LIMITED",
                "message": "当前有截图任务正在处理，请稍后再试",
                "suggestion": "服务为单进程处理，请等待当前任务完成"
            }
        }), 429
    
    try:
        # 清理过期缓存
        clean_expired_cache()
        enforce_cache_size_limit()
        
        # 临时截图路径
        temp_path = os.path.join(SCREENSHOTS_DIR, f"temp_{cache_key}.png")
        
        # 截图
        try:
            take_screenshot(url, width, height, mode, selector, temp_path)
        except Exception as e:
            error_str = str(e).lower()
            if "timeout" in error_str:
                return jsonify({
                    "success": False,
                    "error": {
                        "code": "SCREENSHOT_TIMEOUT",
                        "message": "网页加载超时",
                        "details": {"url": url, "timeout": f"{SCREENSHOT_TIMEOUT}秒"},
                        "suggestion": "网页加载过慢，请尝试截图更简单的页面"
                    }
                }), 504
            else:
                return jsonify({
                    "success": False,
                    "error": {
                        "code": "RENDER_ERROR",
                        "message": f"网页渲染失败: {str(e)}",
                        "suggestion": "请确认URL正确且网页可访问"
                    }
                }), 500
        
        # 图像处理
        try:
            process_image(temp_path, width, height, grayscale, fmt, quality)
        except Exception as e:
            return jsonify({
                "success": False,
                "error": {
                    "code": "INTERNAL_ERROR",
                    "message": f"图像处理失败: {str(e)}",
                    "suggestion": "请稍后重试"
                }
            }), 500
        
        # 移动到缓存目录
        os.rename(temp_path, cache_path)
        
        # 创建软链接到screenshots目录供访问
        public_path = os.path.join(SCREENSHOTS_DIR, f"{cache_key}.{fmt}")
        if os.path.exists(public_path):
            os.remove(public_path)
        os.symlink(cache_path, public_path)
        
        processing_time = int((time.time() - start_time) * 1000)
        file_size = os.path.getsize(cache_path) // 1024
        
        # 检查图片大小
        if file_size > MAX_IMAGE_SIZE_MB * 1024:
            os.remove(cache_path)
            if os.path.exists(public_path):
                os.remove(public_path)
            return jsonify({
                "success": False,
                "error": {
                    "code": "IMAGE_TOO_LARGE",
                    "message": f"输出图片超出大小限制({MAX_IMAGE_SIZE_MB}MB)",
                    "suggestion": "请减小分辨率或降低质量"
                }
            }), 400
        
        # 如果请求直接返回图片
        if request.args.get("download", "false").lower() == "true":
            return send_file(cache_path, mimetype=f"image/{fmt}")
        
        return jsonify({
            "success": True,
            "data": {
                "image_url": f"/screenshots/{cache_key}.{fmt}",
                "format": fmt,
                "size_kb": file_size,
                "resolution": {"width": width, "height": height},
                "grayscale": grayscale,
                "mode": mode,
                "cached": False,
                "processing_time_ms": processing_time
            }
        })
        
    finally:
        screenshot_lock.release()
        # 清理临时文件
        if os.path.exists(temp_path):
            try:
                os.remove(temp_path)
            except:
                pass


@app.route("/screenshots/<path:filename>")
def serve_screenshot(filename):
    """提供截图文件访问"""
    filepath = os.path.join(SCREENSHOTS_DIR, filename)
    if os.path.exists(filepath):
        return send_file(filepath)
    return jsonify({"success": False, "error": {"code": "NOT_FOUND", "message": "文件不存在"}}), 404


@app.route("/api/health")
def health_check():
    """健康检查"""
    return jsonify({"status": "ok", "timestamp": datetime.now().isoformat()})


# ==================== 启动 ====================

if __name__ == "__main__":
    print("=" * 50)
    print("E-ink Screenshot Tool")
    print("轻量级网页抓图工具")
    print("=" * 50)
    print(f"截图目录: {SCREENSHOTS_DIR}")
    print(f"缓存目录: {CACHE_DIR}")
    print(f"访问地址: http://localhost:{SERVER_PORT}")
    print(f"配置文件: {CONFIG_PATH}")
    print("=" * 50)
    
    # 清理过期缓存
    clean_expired_cache()
    
    app.run(host=SERVER_HOST, port=SERVER_PORT, debug=False)
