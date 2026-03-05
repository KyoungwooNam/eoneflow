"""
샘플 탐지 유틸리티 모듈
FASTQ 파일에서 샘플 정보를 추출하는 함수들
"""

import logging
import re
from pathlib import Path
from typing import Dict

logger = logging.getLogger(__name__)


def detect_samples_from_fastq(run_dir: Path) -> Dict[str, Dict[str, str]]:
    """
    Run 디렉토리에서 FASTQ 파일을 스캔하여 샘플 목록 추출

    Args:
        run_dir: Run 디렉토리 경로

    Returns:
        dict: 샘플 ID와 R1, R2, I1, I2 파일 경로 딕셔너리
              예: {
                  'sample1': {
                      'R1': '/path/to/sample1_R1.fastq.gz',
                      'R2': '/path/to/sample1_R2.fastq.gz',
                  }
              }
    """
    samples = {}
    
    # FASTQ 파일은 항상 99.fastq 폴더 안에 있음
    fastq_dir = run_dir / "99.fastq"
    
    if not fastq_dir.exists():
        logger.error(f"FASTQ directory not found: {fastq_dir}")
        return {}
    
    if not fastq_dir.is_dir():
        logger.error(f"FASTQ path is not a directory: {fastq_dir}")
        return {}
    
    logger.info(f"Scanning FASTQ files in: {fastq_dir}")
    
    # 정규식 정의
    # (.+)      : 샘플 이름 (언더바 포함 가능, 최대한 길게 잡음)
    # _S(\d+)   : Sample Number (반드시 _S 뒤에 숫자)
    # _L(\d+)   : Lane Number (선택사항, 보통 _L001)
    # _R(\d+)   : Read Number (1 or 2)
    # _001      : Set Number (고정)
    pattern = re.compile(r"^(.+)_S(\d+)(_L(\d+))?_R(\d+)_001\.fastq\.gz$")

    # 모든 fastq.gz 파일 순회
    for file_path in fastq_dir.glob("*.fastq.gz"):
        match = pattern.match(file_path.name)
        if match:
            sample_name = match.group(1)
            # s_num = match.group(2) # 필요하면 사용
            # lane_full = match.group(3)  # Lane 부분 전체 (선택사항)
            # lane_num = match.group(4)  # Lane 번호 (있으면)
            read_num = match.group(5) # '1' or '2'
            
            # 딕셔너리에 저장 (샘플이 처음 발견되면 초기화)
            if 'Undetermined' in sample_name:
                continue
            
            if sample_name not in samples:
                samples[sample_name] = {}

            if read_num == '1':
                samples[sample_name]['R1'] = str(file_path.absolute())
            elif read_num == '2':
                samples[sample_name]['R2'] = str(file_path.absolute())
    
    # 무결성 검사 (R1, R2 짝이 맞는지)
    valid_samples = {}
    for name, files in samples.items():
        if 'R1' in files and 'R2' in files:
            valid_samples[name] = files
        else:
            logger.warning(f"Sample '{name}' is missing paired read. Found: {list(files.keys())}")
            
    return valid_samples
