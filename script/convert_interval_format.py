#!/usr/bin/env python3
"""
Interval Format 변환 스크립트
BED ↔ interval_list 양방향 변환 유틸리티
"""

import argparse
import logging
import os
import subprocess
from pathlib import Path

# Setup logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


def _write_and_submit_slurm_script(script_content: str, script_path: Path) -> None:
    """
    SLURM 스크립트를 파일로 저장한 뒤 sbatch로 제출한다.
    (src/pipeline/__init__.py의 스크립트 작성 및 _submit_slurm_job 방식 참고)
    """
    script_path.write_text(script_content)
    script_path.chmod(0o755)
    logger.info(f"Submitting SLURM job: {script_path}")
    result = subprocess.run(
        ["sbatch", str(script_path)],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        logger.error(f"sbatch stderr: {result.stderr}")
        raise RuntimeError(f"sbatch failed: {result.stderr or result.stdout}")
    logger.info(result.stdout.strip())


def interval_list_to_bed(
    input_path: str,
    output_path: str,
    force: bool = False,
    gatk_image: str = "broadinstitute/gatk:4.4.0.0",
    cpus_per_task: int = 4,
    mem_per_cpu: str = "4G",
    nodelist: str | None = None,
) -> None:
    """
    interval_list 파일을 BED 파일로 변환한다.

    Args:
        input_path: 입력 interval_list 파일 경로 (절대/상대)
        output_path: 출력 BED 파일 경로
        force: 기존 출력 파일이 있어도 재생성 여부
        gatk_image: GATK Docker 이미지
        cpus_per_task: SLURM --cpus-per-task
        mem_per_cpu: SLURM --mem-per-cpu
        nodelist: SLURM --nodelist (미지정 시 생략)
    """
    input_file = Path(input_path).resolve()
    output_file = Path(output_path).resolve()

    if not input_file.exists():
        raise FileNotFoundError(f"Input file not found: {input_file}")

    if output_file.exists() and not force:
        logger.info(f"Output file already exists: {output_file}. Use --force to regenerate.")
        return

    # Docker에서 접근할 수 있도록 사용하는 디렉터리만 마운트
    mount_dirs = {input_file.parent, output_file.parent}
    uid = os.getuid()
    gid = os.getgid()

    logger.info("Converting interval_list to BED...")
    logger.info(f"Input interval_list: {input_file}")
    logger.info(f"Output BED: {output_file}")

    script_dir = Path.cwd() / "scripts" / "setup"
    script_dir.mkdir(parents=True, exist_ok=True)
    script_file = script_dir / "interval_list_to_bed.sh"

    volume_args = " ".join(f"-v {d}:{d}" for d in sorted(mount_dirs))
    nodelist_line = f"#SBATCH --nodelist={nodelist}" if nodelist else ""

    slurm_script = f"""#!/bin/bash
#SBATCH --job-name=interval_list_to_bed
#SBATCH --nodes=1
#SBATCH --cpus-per-task={cpus_per_task}
#SBATCH --mem-per-cpu={mem_per_cpu}
{nodelist_line}
#SBATCH --output={script_dir}/interval_list_to_bed.out
#SBATCH --error={script_dir}/interval_list_to_bed.err

echo "=== interval_list to BED 변환 시작 ==="
echo "작업 시작: $(date)"
echo "Input interval_list: {input_file}"
echo "Output BED: {output_file}"

sg docker "docker run --rm --user {uid}:{gid} \\
    {volume_args} \\
    {gatk_image} gatk IntervalListToBed \\
    -I {input_file} \\
    -O {output_file}"

echo "interval_list to BED 변환 완료: $(date)"
echo "Output: {output_file}"
"""

    _write_and_submit_slurm_script(slurm_script, script_file)
    logger.info(f"Submitting conversion job: {script_file}")
    logger.info(f"interval_list to BED conversion submitted. Output: {output_file}")


def bed_to_interval_list(
    input_path: str,
    output_path: str,
    dict_path: str,
    force: bool = False,
    gatk_image: str = "broadinstitute/gatk:4.4.0.0",
    cpus_per_task: int = 4,
    mem_per_cpu: str = "4G",
    nodelist: str | None = None,
) -> None:
    """
    BED 파일을 interval_list로 변환한다.

    Args:
        input_path: 입력 BED 파일 경로
        output_path: 출력 interval_list 파일 경로
        dict_path: 참조 서열 사전 파일 경로 (.dict)
        force: 기존 출력 파일이 있어도 재생성 여부
        gatk_image: GATK Docker 이미지
        cpus_per_task: SLURM --cpus-per-task
        mem_per_cpu: SLURM --mem-per-cpu
        nodelist: SLURM --nodelist (미지정 시 생략)
    """
    input_file = Path(input_path).resolve()
    output_file = Path(output_path).resolve()
    genome_dict = Path(dict_path).resolve()

    if not input_file.exists():
        raise FileNotFoundError(f"Input file not found: {input_file}")
    if not genome_dict.exists():
        raise FileNotFoundError(f"Sequence dictionary not found: {genome_dict}")

    if output_file.exists() and not force:
        logger.info(f"Output file already exists: {output_file}. Use --force to regenerate.")
        return

    mount_dirs = {input_file.parent, output_file.parent, genome_dict.parent}
    uid = os.getuid()
    gid = os.getgid()

    logger.info("Converting BED to interval_list...")
    logger.info(f"Input BED: {input_file}")
    logger.info(f"Output interval_list: {output_file}")

    script_dir = Path.cwd() / "scripts" / "setup"
    script_dir.mkdir(parents=True, exist_ok=True)
    script_file = script_dir / "bed_to_interval_list.sh"

    volume_args = " ".join(f"-v {d}:{d}" for d in sorted(mount_dirs))
    nodelist_line = f"#SBATCH --nodelist={nodelist}" if nodelist else ""

    slurm_script = f"""#!/bin/bash
#SBATCH --job-name=bed_to_interval_list
#SBATCH --nodes=1
#SBATCH --cpus-per-task={cpus_per_task}
#SBATCH --mem-per-cpu={mem_per_cpu}
{nodelist_line}
#SBATCH --output={script_dir}/bed_to_interval_list.out
#SBATCH --error={script_dir}/bed_to_interval_list.err

echo "=== BED to interval_list 변환 시작 ==="
echo "작업 시작: $(date)"
echo "Input BED: {input_file}"
echo "Output interval_list: {output_file}"

sg docker "docker run --rm --user {uid}:{gid} \\
    {volume_args} \\
    {gatk_image} gatk BedToIntervalList \\
    -I {input_file} \\
    -O {output_file} \\
    -SD {genome_dict}"

echo "BED to interval_list 변환 완료: $(date)"
echo "Output: {output_file}"
"""

    _write_and_submit_slurm_script(slurm_script, script_file)
    logger.info(f"Submitting conversion job: {script_file}")
    logger.info(f"BED to interval_list conversion submitted. Output: {output_file}")


def main():
    parser = argparse.ArgumentParser(
        description='Convert between BED and interval_list formats (input/output paths only, no config)'
    )
    subparsers = parser.add_subparsers(dest='command', help='Conversion direction')

    # 공통 SLURM 옵션 (선택)
    def _add_slurm_opts(p):
        p.add_argument(
            '--image',
            type=str,
            default='broadinstitute/gatk:4.4.0.0',
            help='GATK Docker image (default: broadinstitute/gatk:4.4.0.0)',
        )
        p.add_argument('--cpus-per-task', type=int, default=4, help='SLURM cpus-per-task')
        p.add_argument('--mem-per-cpu', type=str, default='4G', help='SLURM mem-per-cpu')
        p.add_argument('--nodelist', type=str, default=None, help='SLURM nodelist (optional)')

    # interval_list → BED 변환 명령
    parser_il2bed = subparsers.add_parser('interval-list-to-bed', help='Convert interval_list to BED')
    parser_il2bed.add_argument('--input', type=str, required=True, help='Input interval_list file path')
    parser_il2bed.add_argument('--output', type=str, required=True, help='Output BED file path')
    parser_il2bed.add_argument('--force', action='store_true', help='Force regeneration if output exists')
    _add_slurm_opts(parser_il2bed)

    # BED → interval_list 변환 명령
    parser_bed2il = subparsers.add_parser('bed-to-interval-list', help='Convert BED file to interval_list')
    parser_bed2il.add_argument('--input', type=str, required=True, help='Input BED file path')
    parser_bed2il.add_argument('--output', type=str, required=True, help='Output interval_list file path')
    parser_bed2il.add_argument('--dict', type=str, required=True, dest='dict_path', help='Reference sequence dictionary path (.dict)')
    parser_bed2il.add_argument('--force', action='store_true', help='Force regeneration if output exists')
    _add_slurm_opts(parser_bed2il)

    args = parser.parse_args()

    if args.command == 'interval-list-to-bed':
        interval_list_to_bed(
            args.input,
            args.output,
            force=args.force,
            gatk_image=args.image,
            cpus_per_task=args.cpus_per_task,
            mem_per_cpu=args.mem_per_cpu,
            nodelist=args.nodelist,
        )
    elif args.command == 'bed-to-interval-list':
        bed_to_interval_list(
            args.input,
            args.output,
            args.dict_path,
            force=args.force,
            gatk_image=args.image,
            cpus_per_task=args.cpus_per_task,
            mem_per_cpu=args.mem_per_cpu,
            nodelist=args.nodelist,
        )
    else:
        parser.print_help()


if __name__ == '__main__':
    main()
