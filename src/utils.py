"""公共工具函数"""
import base64
import io
from PIL import Image


def convert_to_webp(base64_data: str, quality: int = 90) -> tuple[str, str]:
    """将任意格式的base64图片转换为WebP格式的base64数据
    
    Args:
        base64_data: 原始图片的base64编码数据
        quality: WebP压缩质量，1-100，默认90
    
    Returns:
        tuple[str, str]: (转换后的base64数据, MIME类型'image/webp')
    """
    image_bytes = base64.b64decode(base64_data)
    pil_image = Image.open(io.BytesIO(image_bytes))
    
    if pil_image.mode in ("RGBA", "P"):
        pil_image_converted = pil_image.convert("RGBA")
    elif pil_image.mode != "RGB":
        pil_image_converted = pil_image.convert("RGB")
    else:
        pil_image_converted = pil_image
    
    output_buffer = io.BytesIO()
    pil_image_converted.save(output_buffer, format="WEBP", quality=quality)
    webp_base64 = base64.b64encode(output_buffer.getvalue()).decode("utf-8")
    
    return webp_base64, "image/webp"


def get_image_dimensions(base64_data: str) -> tuple[int, int]:
    """获取图片尺寸
    
    Args:
        base64_data: base64编码的图片数据
    
    Returns:
        tuple[int, int]: (宽度, 高度)
    """
    try:
        image_bytes = base64.b64decode(base64_data)
        pil_image = Image.open(io.BytesIO(image_bytes))
        return pil_image.size
    except Exception:
        return (0, 0)


def infer_image_type(width: int, height: int, alt_text: str = "") -> str:
    """推断图片类型
    
    基于尺寸比例和alt文本推断图片类型：
    - diagram: 图表、流程图（通常宽高相近）
    - screenshot: 截图（通常较宽）
    - chart: 数据图表
    - table: 表格截图
    - photo: 照片
    
    Args:
        width: 图片宽度
        height: 图片高度
        alt_text: 图片alt文本
    
    Returns:
        图片类型标识
    """
    if not width or not height:
        return "unknown"
    
    alt_lower = alt_text.lower()
    
    if any(kw in alt_lower for kw in ["图", "chart", "图表", "饼图", "柱状图", "折线"]):
        return "chart"
    if any(kw in alt_lower for kw in ["表", "table", "表格"]):
        return "table"
    if any(kw in alt_lower for kw in ["流程", "架构", "diagram", "flow", "architecture"]):
        return "diagram"
    if any(kw in alt_lower for kw in ["截图", "screenshot", "screen"]):
        return "screenshot"
    
    aspect_ratio = width / height if height > 0 else 1.0
    
    if aspect_ratio > 1.5:
        return "screenshot"
    elif 0.8 <= aspect_ratio <= 1.2:
        return "diagram"
    else:
        return "photo"


def base64_to_pil_image(base64_data: str) -> Image.Image:
    """将base64数据转换为PIL.Image对象
    
    Args:
        base64_data: base64编码的图片数据
    
    Returns:
        PIL.Image 对象
    """
    image_bytes = base64.b64decode(base64_data)
    return Image.open(io.BytesIO(image_bytes))


def pil_image_to_base64(pil_image: Image.Image, format: str = "WEBP", quality: int = 90) -> str:
    """将PIL.Image对象转换为base64数据
    
    Args:
        pil_image: PIL.Image 对象
        format: 图片格式，默认 WEBP
        quality: 压缩质量，1-100，默认90
    
    Returns:
        base64编码的图片数据
    """
    output_buffer = io.BytesIO()
    pil_image.save(output_buffer, format=format, quality=quality)
    return base64.b64encode(output_buffer.getvalue()).decode("utf-8")
