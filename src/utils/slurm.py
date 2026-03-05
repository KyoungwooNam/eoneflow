"""
SLURM 스크립트 생성 및 제출 유틸리티
"""

import subprocess
import logging
import time
import re
import shlex
from pathlib import Path
from typing import Optional, List, Dict, Any, Sequence

logger = logging.getLogger(__name__)

def create_apptainer_slurm_script(
    job_name: str,
    script_path: Path,
    image: str,
    command: Sequence[str],
    image_registry: Dict[str, str],
    slurm_defaults: Dict[str, Any],
    container_defaults: Optional[Dict[str, Any]] = None,
    sif_cache: Optional[str] = None,
    slurm_overrides: Optional[Dict[str, Any]] = None,
    container_overrides: Optional[Dict[str, Any]] = None
) -> str:
    """
    Apptainer 실행용 SLURM 스크립트를 생성한다.

    이 함수는 전달받은 설정만 사용하며, YAML 파싱/초기화는 담당하지 않는다.
    (YAML 공통 설정 정규화는 pipeline.__init__에서 처리)

    Args:
        job_name: SLURM job 이름
        script_path: 생성할 스크립트 경로
        image: 이미지 키(예: "gatk") 또는 직접 image URI
        command: 컨테이너 내부 실행 명령(list 형태 권장)
        image_registry: 이미지 레지스트리 매핑 (예: {"gatk": "docker://..."})
        slurm_defaults: 공통 SLURM 설정
        container_defaults: 공통 컨테이너 설정 (binds/extra_args/env)
        sif_cache: Apptainer 캐시 디렉토리
        slurm_overrides: SLURM 옵션 오버라이드
        container_overrides: binds/extra_args/env 등 컨테이너 옵션 오버라이드

    Returns:
        str: 생성된 스크립트 내용
    """
    if not command:
        raise ValueError("command must not be empty")

    slurm_cfg = dict(slurm_defaults or {})
    if slurm_overrides:
        slurm_cfg.update(slurm_overrides)

    image_uri = image_registry.get(image, image)

    container_cfg = dict(container_defaults or {})
    if container_overrides:
        for key in ("binds", "extra_args"):
            container_cfg.setdefault(key, [])
            container_cfg[key] = list(container_cfg[key]) + list(container_overrides.get(key, []))
        merged_env = dict(container_cfg.get("env", {}))
        merged_env.update(container_overrides.get("env", {}))
        container_cfg["env"] = merged_env

    # 중복 제거 (순서 유지)
    binds: List[str] = list(container_cfg.get("binds", []))
    binds = list(dict.fromkeys([str(item) for item in binds if item]))

    extra_args: List[str] = list(container_cfg.get("extra_args", []))
    env_vars: Dict[str, str] = dict(container_cfg.get("env", {}))

    sbatch_lines = [f"#SBATCH --job-name={job_name}"]
    for key in (
        "partition",
        "nodelist",
        "mem",
        "cpus-per-task",
        "time",
        "qos",
        "account",
        "gres",
        "constraint",
        "chdir",
    ):
        value = slurm_cfg.get(key)
        if value is not None and value != "":
            sbatch_lines.append(f"#SBATCH --{key}={value}")

    log_dir = script_path.resolve().parent
    out_prefix = log_dir / job_name
    sbatch_lines.append(f"#SBATCH --output={out_prefix}.out")
    sbatch_lines.append(f"#SBATCH --error={out_prefix}.err")

    bind_args = " ".join([f"--bind {shlex.quote(bind)}" for bind in binds])
    extra_arg_str = " ".join([str(arg) for arg in extra_args])
    env_arg_str = " ".join(
        [f"--env {shlex.quote(f'{key}={value}')}" for key, value in env_vars.items()]
    )
    cmd_str = shlex.join([str(item) for item in command])

    cache_lines = []
    if sif_cache:
        cache_lines.extend(
            [
                f'export APPTAINER_CACHEDIR="{sif_cache}"',
                'mkdir -p "$APPTAINER_CACHEDIR"',
            ]
        )

    script_lines = [
        "#!/bin/bash",
        *sbatch_lines,
        "",
        "set -euo pipefail",
        *cache_lines,
        "",
        "apptainer exec "
        f"{bind_args} {extra_arg_str} {env_arg_str} "
        f"{shlex.quote(str(image_uri))} {cmd_str}".strip(),
        "",
    ]
    script_content = "\n".join(script_lines)

    script_path.write_text(script_content)
    script_path.chmod(0o755)
    logger.debug(f"Created SLURM script: {script_path}")
    return script_content


def submit_slurm_job(
    script_path: Path,
) -> subprocess.CompletedProcess:
    """
    SLURM 작업 제출
    
    Args:
        script_path: SLURM 스크립트 파일 경로
    
    Returns:
        subprocess.CompletedProcess: 실행 결과 (stdout에 job ID 포함)
    
    Raises:
        RuntimeError: 작업 실패 시
    """
    logger.info(f"Submitting SLURM job: {script_path}")

    cmd = ['sbatch', str(script_path)]
    result = subprocess.run(cmd, capture_output=True, text=True)
    match = re.search(r'Submitted batch job (\d+)', result.stdout)
    job_id = int(match.group(1))
    logger.info(f"Submitted job ID: {job_id}")

    state, exit_code, start, end, elapsed, submit, node_list, alloc_cpus = wait_for_slurm_job_completion(job_id)
    if state != "COMPLETED" or exit_code != "0:0":
        raise RuntimeError(f"SLURM job failed: job_id={job_id}, state={state}, exit_code={exit_code}")

    logger.info(f"Completed job ID: {job_id}, start: {start}, end: {end}, elapsed: {elapsed}")
    done_path = script_path.with_suffix(".done")
    done_path.write_text("done\n")

    return 

def wait_for_slurm_job_completion(
    job_id: int,
    check_interval: int = 10,
) -> tuple[str, str]:
    """
    sacct를 사용해 단일 job의 최종 상태를 확인할 때까지 대기한다.

    Args:
        job_id: 확인할 SLURM job ID
        check_interval: 상태 확인 주기(초)
        max_wait_time: 최대 대기 시간(초)

    Returns:
        tuple[str, str]: (state, exit_code)

    Raises:
        RuntimeError: 조회 실패 또는 제한 시간 초과 시
    """
    terminal_states = {
        "COMPLETED",
        "FAILED",
        "CANCELLED",
        "TIMEOUT",
        "OUT_OF_MEMORY",
        "NODE_FAIL",
        "PREEMPTED",
        "BOOT_FAIL",
        "DEADLINE",
    }

    while True:
        cmd = [
            "sacct",
            "--jobs",
            str(job_id),
            "--noheader",
            "--parsable2",
            "--format=JobIDRaw,JobName,State,ExitCode,Start,End,Elapsed,Submit,NodeList,AllocCPUS",
        ]
        result = subprocess.run(cmd, capture_output=True, text=True)

        if result.returncode != 0:
            raise RuntimeError(f"sacct query failed for job {job_id}: {result.stderr}")

        for line in result.stdout.strip().split("\n"):
            if not line.strip():
                continue

            job_id_raw, job_name, state, exit_code, start, end, elapsed, submit, node_list, alloc_cpus = line.split("|")

            if state in terminal_states:
                return state, exit_code, start, end, elapsed, submit, node_list, alloc_cpus

        time.sleep(check_interval)
