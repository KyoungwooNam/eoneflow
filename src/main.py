#!/usr/bin/env python3
"""
NGS Pipeline for Hematologic Cancer Analysis
Main pipeline script for processing NGS data using Docker containers
"""

import argparse
import csv
import logging
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from concurrent.futures import ProcessPoolExecutor, as_completed
from functools import partial
import yaml
from pipeline import NGSPipeline

# Setup logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[logging.StreamHandler(sys.stdout)]
)
logger = logging.getLogger(__name__)


def load_samples_from_csv(csv_path: Path) -> list[dict]:
    """
    CSV 파일에서 샘플 정보를 로드한다.

    CSV 필수 컬럼:
        - sample_id
        - fastq_r1
        - fastq_r2
        - tag

    Args:
        csv_path: 입력 CSV 파일 경로

    Returns:
        list: 샘플 딕셔너리 목록
    """
    if not csv_path.exists():
        raise FileNotFoundError(f"CSV file not found: {csv_path}")

    samples: list[dict] = []
    seen_sample_ids = set()
    required_columns = {"sample_id", "fastq_r1", "fastq_r2", "tag"}

    with csv_path.open("r", newline="") as handle:
        reader = csv.DictReader(handle)
        if not reader.fieldnames:
            raise ValueError(f"CSV header is missing: {csv_path}")

        missing_columns = required_columns - set(reader.fieldnames)
        if missing_columns:
            raise ValueError(
                f"CSV is missing required columns {sorted(missing_columns)}: {csv_path}"
            )

        for row_idx, row in enumerate(reader, start=2):
            sample_id = (row.get("sample_id") or "").strip()
            fastq_r1 = (row.get("fastq_r1") or "").strip()
            fastq_r2 = (row.get("fastq_r2") or "").strip()
            tag = (row.get("tag") or "").strip()
            if not sample_id:
                raise ValueError(f"sample_id is empty at row {row_idx}")
            if sample_id in seen_sample_ids:
                raise ValueError(f"Duplicate sample_id '{sample_id}' at row {row_idx}")

            fastq_r1_path = Path(fastq_r1)
            fastq_r2_path = Path(fastq_r2)

            seen_sample_ids.add(sample_id)
            samples.append(
                {
                    "sample_id": sample_id,
                    "fastq_r1": fastq_r1_path.resolve(),
                    "fastq_r2": fastq_r2_path.resolve(),
                    "tag": tag,
                }
            )

    if not samples:
        raise ValueError(f"No samples found in CSV: {csv_path}")

    return samples


def rsync_fastq_from_csv(run_dir: Path, samples: list[dict]) -> Path:
    """
    CSV 기준 run 디렉토리를 만들고 global pre 단계로 FASTQ를 rsync 복사한다.

    출력 경로 규칙:
        run/{csv_stem}/99.fastq/

    Args:
        csv_path: 입력 CSV 파일 경로
        samples: load_samples_from_csv() 결과

    Returns:
        Path: 생성된 run 디렉토리 경로
    """
    fastq_dir = run_dir / "99.fastq"
    fastq_dir.mkdir(parents=True, exist_ok=True)

    for index, sample in enumerate(samples, start=1):
        sample_id = sample["sample_id"]
        source_r1 = sample["fastq_r1"]
        source_r2 = sample["fastq_r2"]
        if source_r1 == "" or source_r2 == "":
            continue

        if sample["fastq_r1"].suffix == ".gz":
            target_r1 = fastq_dir / f"{sample_id}_1.fastq.gz"
            target_r2 = fastq_dir / f"{sample_id}_2.fastq.gz"
        else:
            target_r1 = fastq_dir / f"{sample_id}_1.fastq"
            target_r2 = fastq_dir / f"{sample_id}_2.fastq"

        for target_path, source_path in ((target_r1, source_r1), (target_r2, source_r2)):
            subprocess.run(
                ["rsync", "-a", str(source_path), str(target_path)],
                check=True,
            )

    return


def setup_sample_logging(
    sample_name: str,
    run_dir: Path,
    process: str | int,
    console_output: bool = False,
    timestamp: str | None = None,
) -> None:
    """
    샘플별 로깅 설정 (병렬 처리 시 로그 중첩 방지)
    모든 로거의 핸들러를 재설정하여 샘플 이름을 포함하도록 함
    각 실행마다 타임스탬프가 포함된 로그 파일 하나를 사용하며,
    첫 스텝에서 파일 생성, 이후 스텝에서는 같은 파일에 이어서 작성함
    
    Args:
        sample_name: 샘플 ID
        run_dir: Run 디렉토리 경로
        process: 현재 process 이름
        console_output: 콘솔에 로그 출력 여부 (기본값: False, 파일로만 저장)
        timestamp: 로그 파일명에 사용할 타임스탬프 (형식: YYYYMMDD_HHMMSS, 기본값: 현재 시간)
    """
    from datetime import datetime
    
    # 루트 로거 가져오기
    root_logger = logging.getLogger()
    
    # 모든 기존 핸들러 제거 및 닫기
    for handler in root_logger.handlers[:]:
        root_logger.removeHandler(handler)
        handler.close()
    
    # 모든 자식 로거의 핸들러도 제거
    for logger_name in list(logging.Logger.manager.loggerDict.keys()):
        logger_obj = logging.getLogger(logger_name)
        for handler in logger_obj.handlers[:]:
            logger_obj.removeHandler(handler)
            handler.close()
        # propagate를 True로 설정하여 루트 로거로 전파되도록 함
        logger_obj.propagate = True
    
    # 타임스탬프 생성 (제공되지 않으면 현재 시간 사용)
    if timestamp is None:
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    
    # 로그/스크립트 산출물을 한 폴더로 통합 저장
    artifacts_dir = run_dir / "90.artifacts" / sample_name
    artifacts_dir.mkdir(parents=True, exist_ok=True)
    base_filename = f"{timestamp}_{sample_name}_all_processes"
    log_file = artifacts_dir / f"{base_filename}.log"
    
    # 같은 실행(같은 timestamp) 내 process가 바뀌면 이어서 작성, 없으면 새로 생성
    log_mode = 'a' if log_file.exists() else 'w'
    file_handler = logging.FileHandler(log_file, mode=log_mode)
    file_handler.setLevel(logging.DEBUG)
    file_formatter = logging.Formatter(
        '%(asctime)s - %(levelname)s - %(message)s'
    )
    file_handler.setFormatter(file_formatter)
    root_logger.addHandler(file_handler)
    
    # 콘솔 핸들러는 선택적으로만 추가 (기본적으로는 파일로만 저장)
    if console_output:
        console_handler = logging.StreamHandler(sys.stdout)
        console_handler.setLevel(logging.INFO)
        console_formatter = logging.Formatter(
            f'[{{sample_name}}] %(asctime)s - %(levelname)s - %(message)s'.format(sample_name=sample_name)
        )
        console_handler.setFormatter(console_formatter)
        root_logger.addHandler(console_handler)
    
    # 루트 로거 레벨 설정
    root_logger.setLevel(logging.INFO)
    
    # 루트 로거의 propagate는 기본적으로 True이므로 모든 자식 로거의 로그가 전파됨


def run_pipeline_process_for_sample(
    config: dict,
    run_dir: str,
    force: bool,
    timestamp: str,
    sample_name: str,
    process: str,
) -> tuple[str, bool, str | None]:
    """
    단일 샘플에 대해 특정 process를 실행 (병렬 처리용 wrapper 함수)

    Args:
        config: 파이프라인 설정 딕셔너리
        run_dir: Run 디렉토리 경로
        force: 강제 재실행 여부
        timestamp: 로그 파일명 타임스탬프
        sample_name: 샘플 ID
        process: 실행할 process 이름

    Returns:
        tuple: (sample_name, success: bool, error_message: str)
    """
    try:
        # 샘플별 로깅 설정 (콘솔 출력 없이 파일로만 저장)
        setup_sample_logging(sample_name, Path(run_dir), process, console_output=False, timestamp=timestamp)
        logger = logging.getLogger(__name__)
        
        pipeline = NGSPipeline(config, run_dir)
        pipeline.run_pipeline(
            sample_name=sample_name,
            process=process,
            force=force
        )
        return (sample_name, True, None)
    except Exception as exc:
        error_msg = str(exc)
        logger.error(f"Process {process} failed: {error_msg}")
        return (sample_name, False, error_msg)


def main():
    parser = argparse.ArgumentParser(
        description='NGS Pipeline for Hematologic Cancer Analysis'
    )
    parser.add_argument(
        '--config',
        type=str,
        required=True,
        help='Path to configuration YAML file (e.g., src/myeloid.yaml)'
    )
    parser.add_argument(
        '--input-csv',
        type=str,
        required=True,
        help='Path to input CSV file with columns: sample_id,fastq_r1,fastq_r2'
    )
    parser.add_argument(
        '--process',
        type=str,
        default=None,
        metavar='PROCESS_NAMES',
        help='Run process names (comma-separated), or use "all" for full run. '
             'Example: --process 01_preprocess,03_qc or --process all'
    )
    parser.add_argument(
        '--force',
        action='store_true',
        help='Force re-run steps even if output files already exist'
    )
    args = parser.parse_args()

    # 입력 검증(실행 배너 출력 전)
    try:
        with open(args.config, 'r') as f:
            config = yaml.safe_load(f)
    except FileNotFoundError:
        logger.error(f"Config file not found: {args.config}")
        sys.exit(1)

    process_names = [
        process.get("name", "").strip()
        for process in config.get("processes", [])
        if isinstance(process, dict) and process.get("name")
    ]
    if not process_names:
        parser.error("No processes defined in config YAML.")
    if not args.process:
        parser.error(
            "Missing required --process. "
            f"Available process names: {', '.join(process_names)}. \n"
            "Use --process all for full run, or --process <name1,name2> "
            "(e.g., --process 01_preprocess,03_qc)."
        )

    # 실행할 process 결정
    process_arg = args.process.strip()
    if process_arg.lower() == "all":
        selected_processes = process_names
    else:
        selected_process_names = [
            process_name.strip()
            for process_name in process_arg.split(",")
            if process_name.strip()
        ]
        if not selected_process_names:
            parser.error("--process is empty. Use comma-separated process names.")

        unknown_process_names = [
            process_name
            for process_name in selected_process_names
            if process_name not in process_names
        ]
        if unknown_process_names:
            parser.error(
                "Unknown process name(s) in --process: "
                f"{unknown_process_names}. Available: {process_names}"
            )

        selected_set = set(selected_process_names)
        selected_processes = [name for name in process_names if name in selected_set]

    qc_process_name = next(
        (process_name for process_name in selected_processes if "qc" in process_name.lower()),
        None,
    )
    last_process_name = selected_processes[-1]

    csv_path = Path(args.input_csv)
    project_path = Path(__file__).resolve().parent.parent        
    service_name = config['version']['name']
    sample_rows = load_samples_from_csv(csv_path)
    run_id = csv_path.stem    
    run_dir_path = project_path / "service" / service_name / "run" / run_id
    sample_names = [sample["sample_id"] for sample in sample_rows]
    
    # 스크립트 실행 정보 헤더 출력 (검증 통과 후)
    start_time = datetime.now()
    execution_timestamp = start_time.strftime('%Y%m%d_%H%M%S')
    config["execution_timestamp"] = execution_timestamp
    logger.info("================================================")
    logger.info("NGS Pipeline started")
    logger.info(f"Execution started: {start_time.strftime('%Y-%m-%d %H:%M:%S')}")
    logger.info("================================================")
    logger.info("Parameters:")
    logger.info(f"  Config file: {args.config}")
    logger.info(f"  Input CSV: {args.input_csv}")
    logger.info(f"  Service name: {service_name}")
    logger.info("Configuration:")
    logger.info(f"  Processes to run: {selected_processes}")    
    for idx, sample_name in enumerate(sample_names):
        logger.info(f"  Sample ({idx+1}/{len(sample_names)}): {sample_name} ")
        logger.info(f"    Log file: {run_dir_path}/90.artifacts/{sample_name}/{execution_timestamp}_{sample_name}_all_processes.log")
    logger.info("================================================")
    logger.info("FASTQ files copied from CSV")
    rsync_fastq_from_csv(run_dir_path, sample_rows)
    logger.info("================================================")
    
    failed_samples = []

    # 각 process를 순차적으로 실행
    for process_name in selected_processes:
        process_cfg = [x for x in config["processes"] if x["name"] == process_name]
        strategy = process_cfg[0].get("strategy", None)
        logger.info(f"START process: {process_name} strategy: {strategy}")

        # batch면 run_id 1건, per_sample/None이면 CSV 샘플 목록 사용 (sample_names는 덮어쓰지 않음)
        if strategy == "batch":
            tasks_for_this_process = [run_id]
        else:
            tasks_for_this_process = sample_names

        run_func = partial(
            run_pipeline_process_for_sample,
            config=config,
            run_dir=str(run_dir_path),
            force=args.force,
            timestamp=execution_timestamp,
            process=process_name
        )

        step_success_count = 0
        step_failed_samples = []

        with ProcessPoolExecutor() as executor:
            future_to_sample = {
                executor.submit(run_func, sample_name=sample_name): sample_name
                for sample_name in tasks_for_this_process
            }

            try:
                for future in as_completed(future_to_sample):
                    result = future.result()
                    sample_name, success, error_message = result
                    if success:
                        step_success_count += 1
                    else:
                        step_failed_samples.append((sample_name, error_message))
            except KeyboardInterrupt:
                logger.warning(
                    "사용자 인터럽트(Ctrl+C) 감지: 현재 process의 남은 작업을 취소합니다."
                )
                executor.shutdown(wait=False, cancel_futures=True)
                raise

        logger.info(
            f"END process: {process_name} | "
            f"success={step_success_count}/{len(tasks_for_this_process)} "
            f"failed={len(step_failed_samples)}"
        )

        if step_failed_samples:
            failed_samples.extend(step_failed_samples)
            process_status = 'Failed'
            break
        else:
            process_status = 'Completed'

    success_count = len(sample_names) - len(failed_samples)
    logger.info("")
    logger.info("=" * 80)
    logger.info(f"Batch processing Ended: {process_status}")
    logger.info(f"  Total samples: {len(sample_names)} | Success: {success_count} | Failed: {len(failed_samples)}")

    if failed_samples:
        logger.error("Failed samples:")
        for sample_name, error_msg in failed_samples:
            logger.error(f"  - {sample_name}: {error_msg}")

    end_time = datetime.now()
    duration = end_time - start_time
    logger.info("")
    logger.info(f"Execution completed: {end_time.strftime('%Y-%m-%d %H:%M:%S')}")
    logger.info(f"Total execution time: {duration}")
    logger.info("=" * 80)


if __name__ == '__main__':
    start_time = datetime.now()
    try:
        main()
    except KeyboardInterrupt:
        end_time = datetime.now()
        duration = end_time - start_time
        logger.warning(f"Execution completed: {end_time.strftime('%Y-%m-%d %H:%M:%S')}")
        logger.warning("사용자 인터럽트(Ctrl+C)로 파이프라인을 중단합니다.")
        logger.warning("=" * 80)
        # 남아 있는 로그 핸들러가 모두 flush 및 close 되도록 정리
        logging.shutdown()
        # 관례적으로 Ctrl+C 종료 코드는 130 사용
        sys.exit(130)
