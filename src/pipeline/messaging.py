"""
Pipeline Kafka 메시징.

config settings에 kafka_topic, kafka_server가 있으면 분석 시작/종료(정상·에러) 메시지를
Kafka로 전송한다. 설정이 없거나 전송 실패 시 로그만 남기고 파이프라인은 계속 진행한다.

Author: eoneflow
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone, timedelta
from typing import Any

logger = logging.getLogger(__name__)

# 한국 시간대 (UTC+9)
_KST = timezone(timedelta(hours=9))

try:
    from kafka import KafkaProducer
    from kafka.errors import KafkaError
    _KAFKA_AVAILABLE = True
except ImportError:
    _KAFKA_AVAILABLE = False


def _get_producer_and_topic(config: dict) -> tuple[Any, str] | None:
    """
    config에서 Kafka 서버/토픽을 읽어 Producer와 토픽명을 반환.
    설정이 없거나 import 실패 시 None 반환.
    """
    if not _KAFKA_AVAILABLE:
        logger.debug("Kafka not available (kafka-python not installed), skip messaging.")
        return None
    settings = config.get("settings") or {}
    topic = (settings.get("kafka_topic") or "").strip()
    server = (settings.get("kafka_server") or "").strip()
    if not topic or not server:
        logger.debug("kafka_topic or kafka_server not set in settings, skip messaging.")
        return None
    try:
        # kafka-python 연결/브로커 INFO 로그 억제
        for _name in ("kafka", "kafka.conn", "kafka.cluster", "kafka.coordinator"):
            logging.getLogger(_name).setLevel(logging.WARNING)
        producer = KafkaProducer(
            bootstrap_servers=server,
            value_serializer=lambda v: v.encode("utf-8"),
            retries=2,
            retry_backoff_ms=500,
        )
        return (producer, topic)
    except Exception as e:
        logger.warning("Kafka producer creation failed: %s", e)
        return None


def _send_message(producer: Any, topic: str, payload: dict) -> None:
    """Kafka로 JSON 메시지 전송. 실패 시 로그만 남김."""
    try:
        producer.send(topic, value=json.dumps(payload, ensure_ascii=False))
        producer.flush(timeout=5)
        logger.debug("Kafka message sent: %s", payload.get("event_type", "?"))
    except KafkaError as e:
        logger.warning("Kafka send failed: %s", e)
    except Exception as e:
        logger.warning("Kafka send error: %s", e)


def send_analysis_started(
    config: dict,
    run_id: str,
    process_list: list[str],
    sample_count: int,
) -> None:
    """
    분석 시작 메시지를 Kafka로 전송.

    Args:
        config: 파이프라인 설정 (settings.kafka_topic, kafka_server 사용)
        run_id: Run ID (예: CSV stem)
        process_list: 실행할 process 이름 목록
        sample_count: 샘플 수
    """
    out = _get_producer_and_topic(config)
    if out is None:
        return
    producer, topic = out
    try:
        service = (config.get("version") or {}).get("name", "pipeline")
        service_label = (service or "pipeline").upper()
        now = datetime.now(_KST).strftime("%Y-%m-%d %H:%M:%S")
        payload = {
            "event_type": "analysis_started",
            "source": service,
            "message": (
                f"ℹ️ {service_label} 분석 시작\n"
                f"런 아이디: {run_id}\n"
                f"시작 시간: {now}"
            ),
            "metadata": {
                "run_id": run_id,
                "processes": process_list,
                "sample_count": sample_count,
            },
            "severity": "info",
        }
        _send_message(producer, topic, payload)
    finally:
        try:
            producer.close()
        except Exception:
            pass


def send_analysis_completed(
    config: dict,
    run_id: str,
    success: bool,
    *,
    success_count: int = 0,
    total_count: int = 0,
    failed_samples: list[tuple[str, str]] | None = None,
    duration_sec: float | None = None,
) -> None:
    """
    분석 종료(정상 또는 에러) 메시지를 Kafka로 전송.

    Args:
        config: 파이프라인 설정
        run_id: Run ID
        success: 전체 성공 여부
        success_count: 성공 샘플 수
        total_count: 전체 샘플 수
        failed_samples: 실패 목록 [(sample_name, error_message), ...]
        duration_sec: 소요 시간(초)
    """
    out = _get_producer_and_topic(config)
    if out is None:
        return
    producer, topic = out
    try:
        service = (config.get("version") or {}).get("name", "pipeline")
        service_label = (service or "pipeline").upper()
        now = datetime.now(_KST).strftime("%Y-%m-%d %H:%M:%S")
        failed_list = failed_samples or []
        if success:
            msg = (
                f"✅ {service_label} 분석 완료\n"
                f"런 아이디: {run_id}\n"
                f"완료 시간: {now}"
            )
            severity = "success"
        else:
            err_lines = [f"  - {s}: {e[:100]}" for s, e in failed_list[:10]]
            if len(failed_list) > 10:
                err_lines.append(f"  ... 외 {len(failed_list) - 10}건")
            msg = (
                f"❌ {service_label} 분석 실패\n"
                f"런 아이디: {run_id}\n"
                f"성공: {success_count}/{total_count}, 실패: {len(failed_list)}\n"
                f"실패 샘플:\n" + "\n".join(err_lines) + "\n"
                f"완료 시간: {now}"
            )
            severity = "error"
        payload = {
            "event_type": "analysis_completed",
            "source": service,
            "message": msg,
            "metadata": {
                "run_id": run_id,
                "success": success,
                "success_count": success_count,
                "total_count": total_count,
                "failed_count": len(failed_list),
                "failed_samples": [s for s, _ in failed_list],
            },
            "severity": severity,
        }
        if duration_sec is not None:
            payload["metadata"]["duration_sec"] = round(duration_sec, 1)
        _send_message(producer, topic, payload)
    finally:
        try:
            producer.close()
        except Exception:
            pass


def send_analysis_cancelled(
    config: dict,
    run_id: str,
    *,
    duration_sec: float | None = None,
) -> None:
    """
    사용자 취소(Ctrl+C) 시 Kafka로 취소 메시지 전송.

    Args:
        config: 파이프라인 설정
        run_id: Run ID
        duration_sec: 취소 시점까지 경과 시간(초)
    """
    out = _get_producer_and_topic(config)
    if out is None:
        return
    producer, topic = out
    try:
        service = (config.get("version") or {}).get("name", "pipeline")
        service_label = (service or "pipeline").upper()
        now = datetime.now(_KST).strftime("%Y-%m-%d %H:%M:%S")
        msg = (
            f"⚠️ {service_label} 분석 사용자 취소\n"
            f"런 아이디: {run_id}\n"
            f"취소 시간: {now}"
        )
        if duration_sec is not None:
            msg += f"\n경과 시간: {round(duration_sec, 1)}초"
        payload = {
            "event_type": "analysis_cancelled",
            "source": service,
            "message": msg,
            "metadata": {"run_id": run_id},
            "severity": "warning",
        }
        if duration_sec is not None:
            payload["metadata"]["duration_sec"] = round(duration_sec, 1)
        _send_message(producer, topic, payload)
    finally:
        try:
            producer.close()
        except Exception:
            pass
