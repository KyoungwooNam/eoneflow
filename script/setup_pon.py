#!/usr/bin/env python3
"""
Panel of Normals (PON) 생성 스크립트
정상 샘플들로부터 Mutect2 PON VCF 파일 생성하는 일회성 작업
"""

import argparse
import logging
import yaml
from pathlib import Path
from typing import List

from utils.slurm import create_slurm_script, submit_slurm_job, submit_slurm_job_async, wait_for_slurm_jobs

# Setup logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


def setup_pon(
    config_path: str,
    normal_bams: List[str],
    interval_list: str = None,
    force: bool = False
):
    """
    Panel of Normals (PON) 생성
    
    Args:
        config_path: 설정 파일 경로
        normal_bams: 정상 BAM 파일 경로 리스트
        interval_list: Interval list 파일 경로 (선택적, 기본값: config의 target_panel_interval_list_file)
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
    
    # Interval list 파일 경로
    if interval_list:
        interval_list_file = Path(interval_list)
        if not interval_list_file.is_absolute():
            interval_list_file = reference_dir / interval_list
    else:
        interval_list_file = reference_dir / config['reference']['target_panel_interval_list_file']
    
    # 출력 파일 경로
    pon_output_file = reference_dir / config['reference']['PON_vcf_file']
    pon_output_dir = pon_output_file.parent / "pon_build"
    pon_vcfs_dir = pon_output_dir / "vcfs"
    pon_db_dir = pon_output_dir / "pon_db"
    sample_map_file = pon_output_dir / "sample_map.txt"
    
    # Docker 이미지
    gatk_image = config['tools']['gatk']['docker_image']
    
    # UID/GID (현재 사용자)
    import os
    uid = os.getuid()
    gid = os.getgid()
    
    logger.info(f"Setting up Panel of Normals (PON)...")
    logger.info(f"Project root: {project_root}")
    logger.info(f"Reference directory: {reference_dir}")
    logger.info(f"Interval list: {interval_list_file}")
    logger.info(f"Normal BAM files: {len(normal_bams)} files")
    logger.info(f"PON output: {pon_output_file}")
    
    # 정상 BAM 파일 존재 확인 및 경로 정리
    normal_bam_paths = []
    bam_dirs = set()
    for bam_path in normal_bams:
        bam_file = Path(bam_path)
        if not bam_file.is_absolute():
            bam_file = project_root / bam_path
        if not bam_file.exists():
            raise FileNotFoundError(f"Normal BAM file not found: {bam_file}")
        normal_bam_paths.append(bam_file.resolve())
        bam_dirs.add(str(bam_file.parent.resolve()))
    
    # Interval list 파일 존재 확인
    if not interval_list_file.exists():
        raise FileNotFoundError(
            f"Interval list file not found: {interval_list_file}\n"
            f"Please ensure the interval list file exists."
        )
    
    # 출력 파일 존재 확인
    if pon_output_file.exists() and not force:
        logger.info("PON file already exists. Use --force to regenerate.")
        return
    
    # 출력 디렉토리 생성
    pon_vcfs_dir.mkdir(parents=True, exist_ok=True)
    
    # BAM 파일들이 있는 디렉토리들 수집 (볼륨 마운트용)
    volume_mounts = f"-v {reference_dir.resolve()}:{reference_dir.resolve()}"
    for bam_dir in bam_dirs:
        volume_mounts += f" \\\n    -v {bam_dir}:{bam_dir}:ro"
    volume_mounts += f" \\\n    -v {pon_output_dir.resolve()}:{pon_output_dir.resolve()}"
    
    # ==========================================
    # Step 1: 각 정상 샘플에 대해 Mutect2 실행 (Tumor-Only 모드)
    # ==========================================
    logger.info(f"[Step 1] Running Mutect2 on {len(normal_bam_paths)} normal samples...")
    
    script_dir = project_root / "scripts" / "setup"
    script_dir.mkdir(parents=True, exist_ok=True)
    
    mutect2_jobs = []
    sample_map_entries = []
    
    for bam_file in normal_bam_paths:
        sample_name = bam_file.stem.replace("_marked_duplicates", "").replace("_aligned", "")
        output_vcf = pon_vcfs_dir / f"{sample_name}.vcf.gz"
        
        # Mutect2 SLURM 스크립트 생성
        mutect2_script_file = script_dir / f"pon_mutect2_{sample_name}.sh"
        
        mutect2_script = f"""#!/bin/bash
#SBATCH --job-name=pon_mutect2_{sample_name}
#SBATCH --nodes=1
#SBATCH --cpus-per-task={config['resources']['threads']}
#SBATCH --mem-per-cpu={config['resources']['memory_per_cpu']}
#SBATCH --nodelist={config['resources']['nodelist']}
#SBATCH --output={script_dir}/pon_mutect2_{sample_name}.out
#SBATCH --error={script_dir}/pon_mutect2_{sample_name}.err

echo "=== PON Mutect2: {sample_name} ==="
echo "작업 시작: $(date)"
echo "Input BAM: {bam_file}"
echo "Output VCF: {output_vcf}"

sg docker "docker run --rm --user {uid}:{gid} \\
    {volume_mounts} \\
    {gatk_image} gatk Mutect2 \\
    -R {genome_fasta.resolve()} \\
    -I {bam_file.resolve()} \\
    -O {output_vcf.resolve()} \\
    -L {interval_list_file.resolve()} \\
    --max-mnp-distance 0 \\
    --native-pair-hmm-threads {config['resources']['threads']}"

echo "Mutect2 완료: $(date)"
"""
        
        create_slurm_script(mutect2_script, mutect2_script_file)
        job_id = submit_slurm_job_async(mutect2_script_file)
        mutect2_jobs.append((job_id, sample_name, output_vcf))
        sample_map_entries.append((sample_name, output_vcf))
    
    # Step 1 완료 대기
    if mutect2_jobs:
        job_ids = [job_id for job_id, _, _ in mutect2_jobs]
        logger.info(f"Waiting for {len(job_ids)} Mutect2 jobs to complete...")
        wait_for_slurm_jobs(job_ids)
        logger.info("All Mutect2 jobs completed")
    
    # sample_map.txt 파일 생성
    logger.info(f"Creating sample map file: {sample_map_file}")
    with open(sample_map_file, 'w') as f:
        for sample_name, vcf_path in sample_map_entries:
            f.write(f"{sample_name}\t{vcf_path.resolve()}\n")
    
    # ==========================================
    # Step 2: GenomicsDBImport
    # ==========================================
    logger.info("[Step 2] Importing VCFs to GenomicsDB...")
    
    # 기존 DB 삭제 (덮어쓰기 안됨)
    if pon_db_dir.exists():
        import shutil
        logger.info(f"Removing existing GenomicsDB: {pon_db_dir}")
        shutil.rmtree(pon_db_dir)
    
    genomicsdb_script_file = script_dir / "pon_genomicsdb_import.sh"
    
    genomicsdb_script = f"""#!/bin/bash
#SBATCH --job-name=pon_genomicsdb
#SBATCH --nodes=1
#SBATCH --cpus-per-task={config['resources']['threads']}
#SBATCH --mem-per-cpu={config['resources']['memory_per_cpu']}
#SBATCH --nodelist={config['resources']['nodelist']}
#SBATCH --output={script_dir}/pon_genomicsdb_import.out
#SBATCH --error={script_dir}/pon_genomicsdb_import.err

echo "=== GenomicsDBImport 시작 ==="
echo "작업 시작: $(date)"
echo "Sample map: {sample_map_file}"
echo "GenomicsDB: {pon_db_dir}"

sg docker "docker run --rm --user {uid}:{gid} \\
    {volume_mounts} \\
    {gatk_image} gatk GenomicsDBImport \\
    -R {genome_fasta.resolve()} \\
    --genomicsdb-workspace-path {pon_db_dir.resolve()} \\
    --sample-name-map {sample_map_file.resolve()} \\
    -L {interval_list_file.resolve()} \\
    --merge-input-intervals"

echo "GenomicsDBImport 완료: $(date)"
"""
    
    create_slurm_script(genomicsdb_script, genomicsdb_script_file)
    logger.info(f"Submitting GenomicsDBImport job: {genomicsdb_script_file}")
    submit_slurm_job(genomicsdb_script_file)
    
    # ==========================================
    # Step 3: CreateSomaticPanelOfNormals
    # ==========================================
    logger.info("[Step 3] Creating Somatic Panel of Normals...")
    
    pon_script_file = script_dir / "pon_create.sh"
    
    pon_script = f"""#!/bin/bash
#SBATCH --job-name=pon_create
#SBATCH --nodes=1
#SBATCH --cpus-per-task={config['resources']['threads']}
#SBATCH --mem-per-cpu={config['resources']['memory_per_cpu']}
#SBATCH --nodelist={config['resources']['nodelist']}
#SBATCH --output={script_dir}/pon_create.out
#SBATCH --error={script_dir}/pon_create.err

echo "=== CreateSomaticPanelOfNormals 시작 ==="
echo "작업 시작: $(date)"
echo "GenomicsDB: gendb://{pon_db_dir}"
echo "PON output: {pon_output_file}"

sg docker "docker run --rm --user {uid}:{gid} \\
    {volume_mounts} \\
    {gatk_image} gatk CreateSomaticPanelOfNormals \\
    -R {genome_fasta.resolve()} \\
    -V gendb://{pon_db_dir.resolve()} \\
    -O {pon_output_file.resolve()}"

echo "PON 생성 완료: $(date)"
echo "PON file: {pon_output_file}"
"""
    
    create_slurm_script(pon_script, pon_script_file)
    logger.info(f"Submitting CreateSomaticPanelOfNormals job: {pon_script_file}")
    submit_slurm_job(pon_script_file)
    
    logger.info("PON creation completed!")
    logger.info(f"PON file: {pon_output_file}")


def main():
    parser = argparse.ArgumentParser(
        description='Create Panel of Normals (PON) from normal samples',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
사용 예시:
  python3 src/setup_pon.py \\
      --normal-bams /path/to/normal1.bam /path/to/normal2.bam \\
      [--interval-list gatk-best-practices/targets.interval_list]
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
        required=True,
        help='Normal BAM file paths (PON 생성용 정상 샘플들)'
    )
    parser.add_argument(
        '--interval-list',
        type=str,
        default=None,
        help='Interval list file path (기본값: config.yaml의 target_panel_interval_list_file)'
    )
    parser.add_argument(
        '--force',
        action='store_true',
        help='Force regeneration even if PON file exists'
    )
    
    args = parser.parse_args()
    setup_pon(
        args.config,
        args.normal_bams,
        interval_list=args.interval_list,
        force=args.force
    )


if __name__ == '__main__':
    main()
