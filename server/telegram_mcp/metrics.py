"""
Prometheus metrics for Telegram MCP Server.

Provides production-grade monitoring with:
- Request counts by endpoint and status
- Request latency histograms
- Active users gauge
- Message counts (sent/received)
- Button click vs text reply ratios
- Media usage tracking
"""

import time
from functools import wraps
from typing import Callable

from prometheus_client import Counter, Histogram, Gauge, generate_latest, CONTENT_TYPE_LATEST


# === Request Metrics ===

REQUEST_COUNT = Counter(
    "telegram_mcp_requests_total",
    "Total HTTP requests",
    ["endpoint", "method", "status"]
)

REQUEST_LATENCY = Histogram(
    "telegram_mcp_request_latency_seconds",
    "Request latency in seconds",
    ["endpoint"],
    buckets=[0.01, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0]
)


# === Telegram Message Metrics ===

MESSAGES_SENT = Counter(
    "telegram_mcp_messages_sent_total",
    "Total messages sent to Telegram",
    ["type"]  # text, photo, video, audio, document
)

MESSAGES_RECEIVED = Counter(
    "telegram_mcp_messages_received_total",
    "Total messages received from Telegram",
    ["type"]  # text, button_click, photo, video, audio, document, voice
)


# === User Metrics ===

ACTIVE_USERS = Gauge(
    "telegram_mcp_active_users",
    "Number of unique active users (from analytics)"
)

TOTAL_REQUESTS = Gauge(
    "telegram_mcp_total_requests",
    "Total requests processed (from analytics)"
)


# === Feature Usage Metrics ===

WAIT_FOR_REPLY_USAGE = Counter(
    "telegram_mcp_wait_for_reply_total",
    "Total wait_for_reply requests",
    ["result"]  # completed, expired, cancelled
)

BUTTON_CHOICES_USAGE = Counter(
    "telegram_mcp_button_choices_total",
    "Total messages with button choices"
)


# === Tool Usage Metrics ===

TOOL_USAGE = Counter(
    "telegram_mcp_tool_usage_total",
    "Tool invocations",
    ["tool_name"]
)


# === Helper Functions ===

def track_request(endpoint: str, method: str, status_code: int, duration: float) -> None:
    """Track an HTTP request."""
    REQUEST_COUNT.labels(endpoint=endpoint, method=method, status=str(status_code)).inc()
    REQUEST_LATENCY.labels(endpoint=endpoint).observe(duration)


def track_message_sent(message_type: str = "text") -> None:
    """Track a message sent to Telegram."""
    MESSAGES_SENT.labels(type=message_type).inc()


def track_message_received(message_type: str = "text") -> None:
    """Track a message received from Telegram."""
    MESSAGES_RECEIVED.labels(type=message_type).inc()


def track_wait_for_reply(result: str) -> None:
    """Track a wait_for_reply request result."""
    WAIT_FOR_REPLY_USAGE.labels(result=result).inc()


def track_button_choices() -> None:
    """Track a message with button choices."""
    BUTTON_CHOICES_USAGE.inc()


def track_tool_usage(tool_name: str) -> None:
    """Track a tool invocation."""
    TOOL_USAGE.labels(tool_name=tool_name).inc()


def update_user_metrics(unique_users: int, total_requests: int) -> None:
    """Update user gauge metrics from analytics."""
    ACTIVE_USERS.set(unique_users)
    TOTAL_REQUESTS.set(total_requests)


def get_metrics() -> bytes:
    """Get Prometheus metrics in exposition format."""
    return generate_latest()


def get_content_type() -> str:
    """Get the content type for Prometheus metrics."""
    return CONTENT_TYPE_LATEST
