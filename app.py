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
import shutil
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

def get_cache_key(url, width, height, grayscale, mode, fmt, quality, dither="none"):
    """生成缓存Key"""
    key_str = f"{url}|{width}|{height}|{grayscale}|{mode}|{fmt}|{quality}|{dither}"
    return hashlib.md5(key_str.encode()).hexdigest()


def generate_filename(url, mode, selector, fmt, filename_type="auto"):
    """根据命名规则生成文件名（不含扩展名）
    
    Args:
        url: 目标网页URL
        mode: 截图模式 (viewport/full/element/page)
        selector: CSS选择器
        fmt: 输出格式
        filename_type: 命名规则 - "auto"(默认hash), "time"(时分秒毫秒), "domain"(域名)
    
    Returns:
        安全的文件名（不含扩展名）
    """
    if filename_type == "time":
        # 时分秒毫秒: HHmmssSSS
        now = datetime.now()
        return now.strftime("%H%M%S") + f"{now.microsecond // 1000:03d}"
    
    elif filename_type == "domain":
        # 从URL提取域名，去掉标点，拼接模式
        try:
            from urllib.parse import urlparse
            parsed = urlparse(url)
            domain = parsed.hostname or "unknown"
            # 去掉常见前缀和标点
            domain = domain.replace("www.", "").replace(".", "")
            # 拼接截图模式
            mode_map = {"viewport": "body", "full": "full", "element": selector or "element", "page": "page"}
            suffix = mode_map.get(mode, mode)
            # 清理selector中的特殊字符
            suffix = re.sub(r'[^a-zA-Z0-9]', '', suffix)
            if not suffix:
                suffix = "body"
            name = f"{domain}{suffix}"
            # 限制长度
            if len(name) > 100:
                name = name[:100]
            return name
        except:
            return "screenshot"
    
    else:
        # 默认：使用hash（向后兼容）
        return None  # 调用方使用 cache_key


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

def process_image(image_path, width, height, grayscale, fmt, quality, dither="none"):
    """处理图片：调整尺寸、灰度转换、锐化、量化（含抖动）
    
    处理顺序：灰度化 → 对比度增强 → 锐化 → 量化（含抖动）
    锐化在量化之前，避免放大抖动产生的颗粒噪声。
    """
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
        
        # 步骤3: 文字锐化（在量化之前，避免放大抖动颗粒）
        img_sharpened = img_enhanced.filter(ImageFilter.UnsharpMask(radius=2, percent=150, threshold=3))
        
        # 步骤4: 灰度量化（含抖动算法）
        if grayscale < 256:
            img_final = quantize_grayscale(img_sharpened, grayscale, dither)
        else:
            img_final = img_sharpened
        
        # 步骤5: 保存
        output_path = image_path
        if fmt.lower() == "jpg" or fmt.lower() == "jpeg":
            # JPG需要转换回RGB
            img_out = img_final.convert("RGB")
            img_out.save(output_path, "JPEG", quality=quality, optimize=True)
        else:
            img_final.save(output_path, "PNG", optimize=True)
        
        return output_path


def quantize_grayscale(img, levels, dither="none"):
    """将256级灰度图像量化为指定级别，支持抖动算法
    
    Args:
        img: 灰度图像 (mode 'L')
        levels: 量化级别数 (2, 4, 8, 16 等)
        dither: 抖动算法 - "none"(无抖动), "fs"(Floyd-Steinberg), "ordered"(Bayer有序)
    """
    if levels >= 256:
        return img
    
    if dither == "fs":
        return _dither_floyd_steinberg(img, levels)
    elif dither == "ordered":
        return _dither_ordered(img, levels)
    else:
        return _quantize_simple(img, levels)


def _quantize_simple(img, levels):
    """简单均匀量化（无抖动）
    
    将 0-255 映射到 levels 个离散值：
    levels=2  → [0, 255]（纯黑白）
    levels=4  → [0, 85, 170, 255]
    levels=16 → [0, 17, 34, 51, 68, 85, 102, 119, 136, 153, 170, 187, 204, 221, 238, 255]
    """
    if levels <= 1:
        return img
    
    # 生成 levels 个均匀分布的灰度值
    # 公式: round(i * 255 / (levels - 1))
    gray_values = [min(255, round(i * 255 / (levels - 1))) for i in range(levels)]
    
    # 为每个 0-255 的输入值找到最近的灰度值
    lut = []
    for p in range(256):
        # 找到最近的量化级别
        idx = min(levels - 1, p * levels // 256)
        # 检查 idx 和 idx+1 哪个更近
        if idx < levels - 1:
            dist_to_idx = abs(p - gray_values[idx])
            dist_to_next = abs(p - gray_values[idx + 1])
            if dist_to_next < dist_to_idx:
                idx = idx + 1
        lut.append(gray_values[idx])
    
    return img.point(lut)


def _quantize_value(val, gray_values, levels):
    """将单个像素值量化到最近的灰度级别"""
    idx = min(levels - 1, val * levels // 256)
    if idx < levels - 1:
        dist_to_idx = abs(val - gray_values[idx])
        dist_to_next = abs(val - gray_values[idx + 1])
        if dist_to_next < dist_to_idx:
            idx = idx + 1
    return gray_values[idx]


def _dither_floyd_steinberg(img, levels):
    """Floyd-Steinberg 误差扩散抖动
    
    将量化误差按 7/16, 3/16, 5/16, 1/16 的比例
    扩散到右、左下、下、右下四个相邻像素。
    """
    if levels <= 1:
        return img
    
    gray_values = [min(255, round(i * 255 / (levels - 1))) for i in range(levels)]
    width, height = img.size
    pixels = img.load()
    
    for y in range(height):
        for x in range(width):
            old_val = pixels[x, y]
            # 量化到最近的级别
            new_val = _quantize_value(old_val, gray_values, levels)
            pixels[x, y] = new_val
            error = old_val - new_val
            
            # 误差扩散
            if x + 1 < width:
                pixels[x + 1, y] = max(0, min(255, pixels[x + 1, y] + error * 7 // 16))
            if y + 1 < height:
                if x - 1 >= 0:
                    pixels[x - 1, y + 1] = max(0, min(255, pixels[x - 1, y + 1] + error * 3 // 16))
                pixels[x, y + 1] = max(0, min(255, pixels[x, y + 1] + error * 5 // 16))
                if x + 1 < width:
                    pixels[x + 1, y + 1] = max(0, min(255, pixels[x + 1, y + 1] + error * 1 // 16))
    
    return img


def _dither_ordered(img, levels):
    """Bayer 有序抖动
    
    使用 Bayer 矩阵进行有序抖动，产生规律的点阵效果。
    比 Floyd-Steinberg 更适合 E-ink 屏幕的点阵特性。
    """
    if levels <= 1:
        return img
    
    # 8x8 Bayer 矩阵（阈值矩阵）
    bayer = [
        [ 0, 32,  8, 40,  2, 34, 10, 42],
        [48, 16, 56, 24, 50, 18, 58, 26],
        [12, 44,  4, 36, 14, 46,  6, 38],
        [60, 28, 52, 20, 62, 30, 54, 22],
        [ 3, 35, 11, 43,  1, 33,  9, 41],
        [51, 19, 59, 27, 49, 17, 57, 25],
        [15, 47,  7, 39, 13, 45,  5, 37],
        [63, 31, 55, 23, 61, 29, 53, 21],
    ]
    
    gray_values = [min(255, round(i * 255 / (levels - 1))) for i in range(levels)]
    width, height = img.size
    pixels = img.load()
    step = 256 // levels
    bayer_size = 8
    bayer_max = 64  # 矩阵最大值+1
    
    # 将 Bayer 阈值映射到量化步长范围
    threshold_scale = step / bayer_max
    
    for y in range(height):
        for x in range(width):
            old_val = pixels[x, y]
            threshold = bayer[y % bayer_size][x % bayer_size] * threshold_scale
            # 加上阈值后量化到最近的灰度级别
            adjusted = old_val + threshold - step / 2
            new_val = _quantize_value(int(adjusted), gray_values, levels)
            pixels[x, y] = new_val
    
    return img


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
    no_cache = request.args.get("no_cache", "false").strip().lower() == "true"
    dither = request.args.get("dither", "none").strip().lower()
    filename_type = request.args.get("filename", "auto").strip().lower()
    
    # 抖动参数验证
    valid_dithers = ["none", "fs", "ordered"]
    if dither not in valid_dithers:
        dither = "none"
    
    # 文件名参数验证
    valid_filenames = ["auto", "time", "domain"]
    if filename_type not in valid_filenames:
        filename_type = "auto"
    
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
    cache_key = get_cache_key(url, width, height, grayscale, mode + (f"|{selector}" if selector else ""), fmt, quality, dither)
    cache_path = get_cache_path(cache_key, fmt)
    
    # 检查缓存（no_cache=true 时跳过缓存）
    if not no_cache and is_cache_valid(cache_path):
        processing_time = int((time.time() - start_time) * 1000)
        file_size = os.path.getsize(cache_path) // 1024
        
        # 根据命名规则确定文件名
        custom_name = generate_filename(url, mode, selector, fmt, filename_type)
        if custom_name:
            target_path = os.path.join(SCREENSHOTS_DIR, f"{custom_name}.{fmt}")
            url_name = f"{custom_name}.{fmt}"
        else:
            target_path = os.path.join(SCREENSHOTS_DIR, f"{cache_key}.{fmt}")
            url_name = f"{cache_key}.{fmt}"
        
        # 确保文件可用
        if os.path.exists(target_path) and not os.path.islink(target_path):
            pass  # 文件已存在
        else:
            # 复制缓存到目标位置（同名覆盖）
            if os.path.exists(target_path) and not os.path.islink(target_path):
                os.remove(target_path)
            try:
                shutil.copy2(cache_path, target_path)
            except:
                # 复制失败时使用缓存文件
                target_path = cache_path
                url_name = f"{cache_key}.{fmt}"
        
        # 如果请求直接返回图片
        if request.args.get("download", "false").lower() == "true":
            return send_file(cache_path, mimetype=f"image/{fmt}")
        
        return jsonify({
            "success": True,
            "data": {
                "image_url": f"/screenshots/{url_name}",
                "format": fmt,
                "size_kb": file_size,
                "resolution": {"width": width, "height": height},
                "grayscale": grayscale,
                "mode": mode,
                "dither": dither,
                "filename": url_name,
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
        
        # 截图保存路径
        temp_public = os.path.join(SCREENSHOTS_DIR, f"temp_{cache_key}.{fmt}")
        
        # 根据命名规则确定最终文件名
        custom_name = generate_filename(url, mode, selector, fmt, filename_type)
        if custom_name:
            public_path = os.path.join(SCREENSHOTS_DIR, f"{custom_name}.{fmt}")
        else:
            public_path = os.path.join(SCREENSHOTS_DIR, f"{cache_key}.{fmt}")
        
        # 截图
        try:
            take_screenshot(url, width, height, mode, selector, temp_public)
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
        
        # 确认截图文件已生成
        if not os.path.exists(temp_public):
            return jsonify({
                "success": False,
                "error": {
                    "code": "SCREENSHOT_FAILED",
                    "message": "截图文件未生成",
                    "suggestion": "请检查URL是否正确，或稍后重试"
                }
            }), 500
        
        # 图像处理（直接在 temp_public 上处理）
        try:
            process_image(temp_public, width, height, grayscale, fmt, quality, dither)
        except Exception as e:
            return jsonify({
                "success": False,
                "error": {
                    "code": "INTERNAL_ERROR",
                    "message": f"图像处理失败: {str(e)}",
                    "suggestion": "请稍后重试"
                }
            }), 500
        
        # 复制到缓存目录
        if not os.path.exists(temp_public):
            return jsonify({
                "success": False,
                "error": {
                    "code": "FILE_MISSING",
                    "message": f"截图文件在处理后丢失: {temp_public}",
                    "suggestion": "请稍后重试"
                }
            }), 500
        if os.path.exists(cache_path):
            os.remove(cache_path)
        shutil.copy2(temp_public, cache_path)
        
        # 重命名为最终文件名（同名则覆盖）
        try:
            if os.path.lexists(public_path) and not os.path.islink(public_path):
                # 目标是普通文件，直接覆盖
                os.remove(public_path)
            
            if os.path.lexists(public_path):
                # 旧软链接无法删除，使用 temp_public 作为最终路径
                final_path = temp_public
                final_url_name = os.path.basename(temp_public)
            else:
                os.rename(temp_public, public_path)
                final_path = public_path
                final_url_name = os.path.basename(public_path)
        except:
            final_path = temp_public
            final_url_name = os.path.basename(temp_public)
        
        processing_time = int((time.time() - start_time) * 1000)
        file_size = os.path.getsize(final_path) // 1024
        
        # 检查图片大小
        if file_size > MAX_IMAGE_SIZE_MB * 1024:
            os.remove(final_path)
            if os.path.exists(cache_path):
                os.remove(cache_path)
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
            return send_file(final_path, mimetype=f"image/{fmt}")
        
        return jsonify({
            "success": True,
            "data": {
                "image_url": f"/screenshots/{final_url_name}",
                "format": fmt,
                "size_kb": file_size,
                "resolution": {"width": width, "height": height},
                "grayscale": grayscale,
                "mode": mode,
                "dither": dither,
                "filename": final_url_name,
                "cached": False,
                "processing_time_ms": processing_time
            }
        })
        
    finally:
        screenshot_lock.release()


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
