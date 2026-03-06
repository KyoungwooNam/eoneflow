"""
NGS Pipeline 패키지.

YAML 기반 process/step DAG 실행, SLURM/Apptainer 스크립트 생성·제출.
외부에서는 `from pipeline import NGSPipeline` 로 사용.
"""

from pipeline.core import NGSPipeline

__all__ = ["NGSPipeline"]
