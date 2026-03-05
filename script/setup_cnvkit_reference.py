#!/usr/bin/env python3
"""
CNVkit Reference 설정 스크립트
CNVkit reference 파일 생성하는 일회성 작업
"""

import argparse
import logging
import yaml
from pathlib import Path

from utils.slurm import create_slurm_script, submit_slurm_job

# Setup logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


def setup_cnvkit_reference(
    config_path: str,
    normal_bams: list = None,
    access_bed: str = None,
    antitargets: str = None,
    force: bool = False
):
    """
    CNVkit reference 파일 생성 (일회성 작업)
    
    시나리오 A: 정상 샘플(Normal BAM)들이 있는 경우
        -> cnvkit.py batch를 사용하여 Pooled Normal reference 생성 (강력 추천)
    
    시나리오 B: Tumor 샘플만 있는 경우
        -> cnvkit.py reference를 사용하여 Flat Reference 생성
    
    Args:
        config_path: 설정 파일 경로
        normal_bams: 정상 BAM 파일 경로 리스트 (시나리오 A용, 없으면 시나리오 B 실행)
        access_bed: Access BED 파일 경로 (시나리오 A용, 선택적)
        antitargets: Antitargets 파일 경로 (시나리오 B용, None이면 /dev/null 사용)
        force: 기존 파일이 있어도 재생성할지 여부
    """
    # Config 로드
    with open(config_path, 'r') as f:
        config = yaml.safe_load(f)
    
    # 경로 설정
    config_file = Path(config_path)
    if config_file.is_absolute():
        if config_file.parent.name == 'src':
            project_root = config_file.parent.parent.resolve()
        else:
            project_root = config_file.parent.resolve()
    else:
        config_resolved = Path.cwd() / config_file
        if config_resolved.parent.name == 'src':
            project_root = config_resolved.parent.parent.resolve()
        else:
            project_root = Path.cwd()
    
    reference_dir = project_root / config['reference']['base_dir']
    genome_fasta = reference_dir / config['reference']['genome_fasta']
    target_bed_file = reference_dir / config['reference']['mane_exon_bed_file']
    
    # Access BED 파일 경로 (config에서 기본값 사용, 강제 사용)
    if access_bed is None:
        if 'access_bed_file' not in config['reference']:
            raise ValueError("access_bed_file이 config.yaml에 설정되어 있지 않습니다.")
        access_bed = config['reference']['access_bed_file']
    
    # 출력 파일 경로
    reference_cnn_file = reference_dir / config['reference']['my_panel_reference_file']
    batch_output_dir = reference_dir / "cnvkit" / "batch_output"
    
    # Docker 이미지
    cnvkit_image = config['tools']['cnvkit']['docker_image']
    
    # UID/GID (현재 사용자)
    import os
    uid = os.getuid()
    gid = os.getgid()
    
    # 시나리오 결정: 정상 BAM이 있으면 시나리오 A, 없으면 시나리오 B
    use_normal_bams = normal_bams and len(normal_bams) > 0
    
    logger.info(f"Setting up CNVkit reference files...")
    logger.info(f"Project root: {project_root}")
    logger.info(f"Reference directory: {reference_dir}")
    logger.info(f"Target BED: {target_bed_file}")
    logger.info(f"Reference CNN: {reference_cnn_file}")
    
    if use_normal_bams:
        logger.info(f"시나리오 A: Pooled Normal reference 생성 (정상 BAM 사용)")
        logger.info(f"Normal BAM files: {len(normal_bams)} files")
    else:
        logger.info(f"시나리오 B: Flat Reference 생성 (Tumor 샘플만)")
    
    # BED 파일 존재 확인
    if not target_bed_file.exists():
        raise FileNotFoundError(
            f"Target BED file not found: {target_bed_file}\n"
            f"Please ensure the BED file exists or convert interval_list to BED using:\n"
            f"python3 src/convert_interval_format.py interval-list-to-bed --input <interval_list_file>"
        )
    
    # Access BED 파일 경로 처리 (시나리오 A에서 강제 사용)
    access_bed_path = None
    if use_normal_bams:
        access_bed_file = Path(access_bed)
        if not access_bed_file.is_absolute():
            access_bed_file = reference_dir / access_bed
        if not access_bed_file.exists():
            raise FileNotFoundError(
                f"Access BED file not found: {access_bed_file}\n"
                f"시나리오 A에서는 Access BED 파일이 필수입니다."
            )
        access_bed_path = access_bed_file.resolve()
        logger.info(f"Using Access BED: {access_bed_path}")
    
    # 시나리오 A: 정상 BAM 파일 존재 확인
    if use_normal_bams:
        normal_bam_paths = []
        for bam_path in normal_bams:
            bam_file = Path(bam_path)
            if not bam_file.is_absolute():
                # 상대 경로인 경우 프로젝트 루트 기준으로 해석
                bam_file = project_root / bam_path
            if not bam_file.exists():
                raise FileNotFoundError(f"Normal BAM file not found: {bam_file}")
            normal_bam_paths.append(bam_file.resolve())
    
    # Reference 파일 존재 확인
    if reference_cnn_file.exists() and not force:
        logger.info("CNVkit reference file already exists. Use --force to regenerate.")
        return
    
    # SLURM 스크립트 생성
    script_dir = project_root / "scripts" / "setup"
    script_dir.mkdir(parents=True, exist_ok=True)
    script_file = script_dir / "setup_cnvkit_reference.sh"
    
    # BAM 파일들이 있는 디렉토리들 수집 (볼륨 마운트용)
    bam_dirs = set()
    if use_normal_bams:
        for bam_path in normal_bam_paths:
            bam_dirs.add(str(bam_path.parent.resolve()))
    
    # 볼륨 마운트 문자열 생성
    volume_mounts = f"-v {reference_dir.resolve()}:{reference_dir.resolve()}"
    for bam_dir in bam_dirs:
        volume_mounts += f" \\\n    -v {bam_dir}:{bam_dir}:ro"
    
    if use_normal_bams:
        # 시나리오 A: cnvkit.py batch 사용
        normal_bam_args = " ".join([str(bam) for bam in normal_bam_paths])
        access_arg = f" --access {access_bed_path}"  # 시나리오 A에서는 필수
        
        slurm_script = f"""#!/bin/bash
#SBATCH --job-name=setup_cnvkit_reference
#SBATCH --nodes=1
#SBATCH --cpus-per-task={config['resources']['threads']}
#SBATCH --mem-per-cpu={config['resources']['memory_per_cpu']}
#SBATCH --nodelist={config['resources']['nodelist']}
#SBATCH --output={script_dir}/setup_cnvkit_reference.out
#SBATCH --error={script_dir}/setup_cnvkit_reference.err

echo "=== CNVkit Reference 설정 시작 (시나리오 A: Pooled Normal) ==="
echo "작업 시작: $(date)"
echo "Target BED: {target_bed_file}"
echo "Access BED: {access_bed_path}"
echo "Reference CNN: {reference_cnn_file}"
echo "Normal BAM files: {len(normal_bam_paths)} files"

echo "[Step 1] Creating Pooled Normal Reference using cnvkit.py batch..."
sg docker "docker run --rm --user {uid}:{gid} \\
    {volume_mounts} \\
    {cnvkit_image} cnvkit.py batch \\
    {normal_bam_args} \\
    --normal \\
    --targets {target_bed_file.resolve()} \\
    --fasta {genome_fasta.resolve()}{access_arg} \\
    --output-reference {reference_cnn_file.resolve()} \\
    --dir {batch_output_dir.resolve()} \\
    --processes {config['resources']['threads']}"

echo "CNVkit reference 설정 완료: $(date)"
echo "Reference CNN: {reference_cnn_file}"
"""
    else:
        # 시나리오 B: cnvkit.py reference 사용 (Flat Reference)
        antitargets_arg = f" --antitargets {antitargets}" if antitargets else " --antitargets /dev/null"
        
        slurm_script = f"""#!/bin/bash
#SBATCH --job-name=setup_cnvkit_reference
#SBATCH --nodes=1
#SBATCH --cpus-per-task={config['resources']['threads']}
#SBATCH --mem-per-cpu={config['resources']['memory_per_cpu']}
#SBATCH --nodelist={config['resources']['nodelist']}
#SBATCH --output={script_dir}/setup_cnvkit_reference.out
#SBATCH --error={script_dir}/setup_cnvkit_reference.err

echo "=== CNVkit Reference 설정 시작 (시나리오 B: Flat Reference) ==="
echo "작업 시작: $(date)"
echo "Target BED: {target_bed_file}"
echo "Reference CNN: {reference_cnn_file}"

echo "[Step 1] Creating Flat Reference..."
sg docker "docker run --rm --user {uid}:{gid} \\
    {volume_mounts} \\
    {cnvkit_image} cnvkit.py reference \\
    --output {reference_cnn_file.resolve()} \\
    --fasta {genome_fasta.resolve()} \\
    --targets {target_bed_file.resolve()}{antitargets_arg}"

echo "CNVkit reference 설정 완료: $(date)"
echo "Reference CNN: {reference_cnn_file}"
"""
    
    create_slurm_script(slurm_script, script_file)
    
    logger.info(f"Submitting setup job: {script_file}")
    submit_slurm_job(script_file)
    
    logger.info("CNVkit reference setup completed!")
    logger.info(f"Target BED: {target_bed_file}")
    logger.info(f"Reference CNN: {reference_cnn_file}")


def main():
    parser = argparse.ArgumentParser(
        description='Setup CNVkit reference files (one-time setup)',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
시나리오 A: 정상 샘플(Normal BAM)들이 있는 경우 (강력 추천)
  python3 src/setup_cnvkit_reference.py \\
      --normal-bams /path/to/normal1.bam /path/to/normal2.bam \\
      [--access /path/to/access.bed]

시나리오 B: Tumor 샘플만 있는 경우 (Flat Reference)
  python3 src/setup_cnvkit_reference.py
        """
    )
    parser.add_argument(
        '--config',
        type=str,
        default='src/config.yaml',
        help='Path to configuration YAML file'
    )
    parser.add_argument(
        '--normal-bams',
        type=str,
        nargs='+',
        default=None,
        help='Normal BAM file paths (시나리오 A: Pooled Normal reference 생성용)'
    )
    parser.add_argument(
        '--access',
        type=str,
        default=None,
        help='Access BED file path (시나리오 A용, 기본값: config.yaml의 access_bed_file)'
    )
    parser.add_argument(
        '--antitargets',
        type=str,
        default=None,
        help='Antitargets file path (시나리오 B용, 기본값: /dev/null)'
    )
    parser.add_argument(
        '--force',
        action='store_true',
        help='Force regeneration even if files exist'
    )
    
    args = parser.parse_args()
    setup_cnvkit_reference(
        args.config,
        normal_bams=args.normal_bams,
        access_bed=args.access,
        antitargets=args.antitargets,
        force=args.force
    )


if __name__ == '__main__':
    main()
