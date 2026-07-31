# coding=utf-8
"""
发送器公共工具模块

抽取各推送渠道发送函数中重复的逻辑：
- 代理配置构建
- 日志前缀构建
- AI 分析内容与统计数据准备
- 分批内容准备（预留批次头部空间 + 添加批次头部）
- 批次发送循环（顺序发送 / 反向发送）
"""

import time
from typing import Any, Callable, Dict, List, Optional, Tuple

import requests

from .batch import add_batch_headers, get_max_batch_header_size

# ntfy / Bark 等基于推送通道的渠道单条消息大小上限（字节）
PUSH_MESSAGE_SIZE_LIMIT = 4096


def build_proxies(proxy_url: Optional[str]) -> Optional[Dict[str, str]]:
    """构建 requests 使用的代理配置"""
    if not proxy_url:
        return None
    return {"http": proxy_url, "https": proxy_url}


def build_log_prefix(channel_name: str, account_label: str = "") -> str:
    """构建日志前缀（多账号时附带账号标签）"""
    return f"{channel_name}{account_label}" if account_label else channel_name


def prepare_ai_content(
    ai_analysis: Any,
    channel: str,
    *,
    include_ai_mode: bool = True,
) -> Tuple[Optional[str], Optional[Dict]]:
    """
    渲染 AI 分析内容并提取统计数据

    Args:
        ai_analysis: AI 分析结果对象
        channel: 渠道名称（决定渲染格式）
        include_ai_mode: 统计数据中是否包含 ai_mode 字段

    Returns:
        (ai_content, ai_stats)：渲染后的内容与统计数据，均可能为 None
    """
    if not ai_analysis:
        return None, None

    try:
        from trendradar.ai.formatter import get_ai_analysis_renderer

        ai_content = get_ai_analysis_renderer(channel)(ai_analysis)
    except ImportError:
        ai_content = ""

    ai_stats = None
    # 只要 AI 分析成功就显示统计数据
    if getattr(ai_analysis, "success", False):
        ai_stats = {
            "total_news": getattr(ai_analysis, "total_news", 0),
            "analyzed_news": getattr(ai_analysis, "analyzed_news", 0),
            "max_news_limit": getattr(ai_analysis, "max_news_limit", 0),
            "hotlist_count": getattr(ai_analysis, "hotlist_count", 0),
            "rss_count": getattr(ai_analysis, "rss_count", 0),
        }
        if include_ai_mode:
            ai_stats["ai_mode"] = getattr(ai_analysis, "ai_mode", "")

    return ai_content, ai_stats


def prepare_batches(
    split_content_func: Callable,
    report_data: Dict,
    format_type: str,
    update_info: Optional[Dict],
    *,
    batch_size: int,
    mode: str,
    report_type: str,
    ai_content: Optional[str] = None,
    ai_stats: Optional[Dict] = None,
    rss_items: Optional[list] = None,
    rss_new_items: Optional[list] = None,
    standalone_data: Optional[Dict] = None,
    header_format_type: Optional[str] = None,
    header_reserve: Optional[int] = None,
) -> List[str]:
    """
    生成带批次头部的分批内容

    Args:
        split_content_func: 内容分批函数
        format_type: 内容渲染格式
        header_format_type: 批次头部格式（默认与 format_type 相同）
        header_reserve: 预留给批次头部的字节数（默认按头部格式估算）

    Returns:
        已添加批次头部的内容列表
    """
    header_format_type = header_format_type or format_type
    if header_reserve is None:
        header_reserve = get_max_batch_header_size(header_format_type)

    batches = split_content_func(
        report_data,
        format_type,
        update_info,
        max_bytes=batch_size - header_reserve,
        mode=mode,
        rss_items=rss_items,
        rss_new_items=rss_new_items,
        ai_content=ai_content,
        standalone_data=standalone_data,
        ai_stats=ai_stats,
        report_type=report_type,
    )

    # 统一添加批次头部（已预留空间，不会超限）
    return add_batch_headers(batches, header_format_type, batch_size)


def send_batches(
    batches: List[str],
    url: str,
    *,
    log_prefix: str,
    report_type: str,
    build_payload: Callable[[str], Dict],
    check_response: Callable[[requests.Response], Optional[str]],
    headers: Optional[Dict] = None,
    proxies: Optional[Dict] = None,
    batch_interval: float = 1.0,
    transform_content: Optional[Callable[[str], str]] = None,
    timeout: int = 30,
) -> bool:
    """
    顺序发送各批次，任一批次失败即终止

    Args:
        build_payload: 由批次内容构建请求 JSON 的函数
        check_response: 校验响应的函数，成功返回 None，失败返回错误描述
        transform_content: 发送前对批次内容做格式转换（可选）

    Returns:
        bool: 全部批次发送成功返回 True
    """
    total_batches = len(batches)
    print(f"{log_prefix}消息分为 {total_batches} 批次发送 [{report_type}]")

    for i, batch_content in enumerate(batches, 1):
        content = transform_content(batch_content) if transform_content else batch_content
        content_size = len(content.encode("utf-8"))
        print(
            f"发送{log_prefix}第 {i}/{total_batches} 批次，大小：{content_size} 字节 [{report_type}]"
        )

        try:
            response = requests.post(
                url,
                headers=headers,
                json=build_payload(content),
                proxies=proxies,
                timeout=timeout,
            )
            error = check_response(response)
        except Exception as e:
            print(f"{log_prefix}第 {i}/{total_batches} 批次发送出错 [{report_type}]：{e}")
            return False

        if error:
            print(f"{log_prefix}第 {i}/{total_batches} 批次发送失败 [{report_type}]，{error}")
            return False

        print(f"{log_prefix}第 {i}/{total_batches} 批次发送成功 [{report_type}]")
        # 批次间间隔
        if i < total_batches:
            time.sleep(batch_interval)

    print(f"{log_prefix}所有 {total_batches} 批次发送完成 [{report_type}]")

    return True


def send_batches_reversed(
    batches: List[str],
    *,
    log_prefix: str,
    report_type: str,
    send_batch: Callable[[str, int, int], bool],
    batch_interval: Callable[[], float],
) -> bool:
    """
    反向发送各批次（客户端最新消息在上，故最后一批先推送），容忍部分失败

    Args:
        send_batch: 发送单个批次的函数，参数为 (内容, 批次编号, 总批次数)，返回是否成功
        batch_interval: 返回批次间间隔秒数的函数

    Returns:
        bool: 至少一个批次发送成功返回 True
    """
    total_batches = len(batches)
    print(f"{log_prefix}消息分为 {total_batches} 批次发送 [{report_type}]")
    print(f"{log_prefix}将按反向顺序推送（最后批次先推送），确保客户端显示顺序正确")

    success_count = 0
    for idx, batch_content in enumerate(reversed(batches), 1):
        # 计算正确的批次编号（用户视角的编号）
        actual_batch_num = total_batches - idx + 1

        content_size = len(batch_content.encode("utf-8"))
        print(
            f"发送{log_prefix}第 {actual_batch_num}/{total_batches} 批次（推送顺序: {idx}/{total_batches}），大小：{content_size} 字节 [{report_type}]"
        )

        if content_size > PUSH_MESSAGE_SIZE_LIMIT:
            print(
                f"警告：{log_prefix}第 {actual_batch_num}/{total_batches} 批次消息过大（{content_size} 字节），可能被拒绝"
            )

        try:
            if send_batch(batch_content, actual_batch_num, total_batches):
                success_count += 1
                if idx < total_batches:
                    time.sleep(batch_interval())
        except requests.exceptions.ConnectTimeout:
            print(f"{log_prefix}第 {actual_batch_num}/{total_batches} 批次连接超时 [{report_type}]")
        except requests.exceptions.ReadTimeout:
            print(f"{log_prefix}第 {actual_batch_num}/{total_batches} 批次读取超时 [{report_type}]")
        except requests.exceptions.ConnectionError as e:
            print(f"{log_prefix}第 {actual_batch_num}/{total_batches} 批次连接错误 [{report_type}]：{e}")
        except Exception as e:
            print(f"{log_prefix}第 {actual_batch_num}/{total_batches} 批次发送异常 [{report_type}]：{e}")

    if success_count == total_batches:
        print(f"{log_prefix}所有 {total_batches} 批次发送完成 [{report_type}]")
    elif success_count > 0:
        print(f"{log_prefix}部分发送成功：{success_count}/{total_batches} 批次 [{report_type}]")
    else:
        print(f"{log_prefix}发送完全失败 [{report_type}]")
        return False

    return True
