#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ART-DECO 설정 파일 생성 스크립트 (gnomAD 기반, BED 사용)

작성자: Heme Pipeline
설명: 
- gnomAD VCF.bgz 파일과 BED 파일을 입력받아
- BED 영역으로 필터링하고 조건 적용 (AF_popmax 30~70%, TYPE=snp, FILTER=PASS)
- ART-DeCo callable_region.tsv 파일 생성
- TSO500 스크립트를 기반으로 하되, Manifest 대신 BED 파일을 직접 사용
"""

import argparse
import subprocess
import sys
import os
import yaml
from pathlib import Path


def check_docker():
    """
    Docker가 설치되어 있고 실행 중인지 확인합니다.
    
    Returns:
        bool: Docker가 사용 가능하면 True, 아니면 False
    """
    try:
        result = subprocess.run(
            ['docker', '--version'],
            capture_output=True,
            text=True,
            check=True
        )
        print(f"✅ Docker 확인: {result.stdout.strip()}")
        
        # Docker 데몬이 실행 중인지 확인
        subprocess.run(
            ['docker', 'info'],
            capture_output=True,
            check=True
        )
        return True
    except (subprocess.CalledProcessError, FileNotFoundError):
        print("❌ 오류: Docker가 설치되어 있지 않거나 실행 중이 아닙니다.")
        print("   Docker 설치 및 실행 확인 필요")
        return False


def check_and_create_index(vcf_file, docker_image='biocontainers/bcftools:v1.9-1-deb_cv1'):
    """
    VCF.bgz 파일의 인덱스 파일(.tbi)이 있는지 확인하고, 없으면 생성합니다.
    
    Args:
        vcf_file: VCF.bgz 파일 경로
        docker_image: Docker 이미지 (기본값: biocontainers/bcftools:v1.9-1-deb_cv1)
        
    Returns:
        bool: 인덱스 파일이 있거나 생성 성공하면 True, 실패하면 False
    """
    index_file = Path(f"{vcf_file}.tbi")
    
    if index_file.exists():
        print(f"✅ 인덱스 파일 존재: {index_file}")
        return True
    
    print(f"📥 인덱스 파일 생성 중: {index_file}")
    
    vcf_file_abs = str(Path(vcf_file).resolve())
    vcf_dir_abs = str(Path(vcf_file).parent.resolve())
    
    user_id = os.getuid()
    group_id = os.getgid()
    
    try:
        docker_cmd = [
            'docker', 'run', '--rm',
            '--user', f'{user_id}:{group_id}',
            '-v', f'{vcf_dir_abs}:/input:rw',
            docker_image,
            'bcftools', 'index', '-t', f'/input/{Path(vcf_file).name}'
        ]
        
        result = subprocess.run(
            docker_cmd,
            capture_output=True,
            text=True,
            check=True
        )
        
        if Path(f"{vcf_file}.tbi").exists():
            print(f"✅ 인덱스 파일 생성 완료: {index_file}")
            return True
        else:
            print(f"⚠️  경고: 인덱스 파일 생성 실패")
            return False
            
    except subprocess.CalledProcessError as e:
        print(f"⚠️  경고: 인덱스 파일 생성 실패: {e}")
        if e.stderr:
            print(f"   stderr: {e.stderr}")
        return False


def filter_vcf_by_bed(vcf_file_or_url, bed_file, output_vcf, docker_image='biocontainers/bcftools:v1.9-1-deb_cv1'):
    """
    VCF 파일(또는 URL)을 BED 영역으로 필터링하고 조건을 적용합니다.
    
    Args:
        vcf_file_or_url: VCF.bgz 파일 경로 또는 URL
        bed_file: BED 파일 경로
        output_vcf: 출력 VCF 파일 경로
        docker_image: Docker 이미지 (기본값: biocontainers/bcftools:v1.9-1-deb_cv1)
        
    Returns:
        bool: 성공하면 True, 실패하면 False
    """
    # URL인지 파일 경로인지 확인
    is_url = vcf_file_or_url.startswith('http://') or vcf_file_or_url.startswith('https://')
    
    if not is_url:
        if not Path(vcf_file_or_url).exists():
            print(f"❌ 오류: VCF 파일을 찾을 수 없습니다: {vcf_file_or_url}")
            return False
        
        # 로컬 파일인 경우 인덱스 파일 확인 및 생성
        if not check_and_create_index(vcf_file_or_url, docker_image):
            print(f"⚠️  경고: 인덱스 파일이 없어 필터링이 느릴 수 있습니다.")
    
    if not Path(bed_file).exists():
        print(f"❌ 오류: BED 파일을 찾을 수 없습니다: {bed_file}")
        return False
    
    output_path = Path(output_vcf)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    
    print(f"🔄 VCF 파일 필터링 중...")
    if is_url:
        print(f"   입력 VCF URL: {vcf_file_or_url}")
    else:
        print(f"   입력 VCF: {vcf_file_or_url}")
    print(f"   BED 파일: {bed_file}")
    print(f"   출력 VCF: {output_vcf}")
    
    # 절대 경로로 변환
    bed_file_abs = str(Path(bed_file).resolve())
    output_dir_abs = str(Path(output_vcf).parent.resolve())
    
    # Docker 컨테이너 내부 경로
    docker_bed = f"/input_bed/{Path(bed_file).name}"
    docker_output = f"/output/{Path(output_vcf).name}"
    
    # 현재 사용자 ID와 그룹 ID 가져오기
    user_id = os.getuid()
    group_id = os.getgid()
    
    try:
        # bcftools view로 필터링
        # 조건: AF_popmax 40~60%, TYPE=snp, FILTER=PASS
        docker_cmd = [
            'docker', 'run', '--rm',
            '--user', f'{user_id}:{group_id}',
            '-v', f'{Path(bed_file).parent.resolve()}:/input_bed:ro',
            '-v', f'{output_dir_abs}:/output',
        ]
        
        # URL인 경우 직접 사용, 파일인 경우 마운트
        if is_url:
            # 원격 URL 사용 시 추가 마운트 불필요
            docker_vcf_input = vcf_file_or_url
        else:
            # 로컬 파일인 경우 마운트 추가
            vcf_file_abs = str(Path(vcf_file_or_url).resolve())
            docker_cmd.extend([
                '-v', f'{Path(vcf_file_or_url).parent.resolve()}:/input_vcf:ro',
            ])
            docker_vcf_input = f"/input_vcf/{Path(vcf_file_or_url).name}"
        
        # Docker 이미지와 bcftools 명령어 추가
        docker_cmd.extend([
            docker_image,
            'bcftools', 'view',
            '-R', docker_bed,  # BED 영역으로 필터링
            '-i', 'AF_popmax > 0.3 && AF_popmax < 0.7 && TYPE="snp" && FILTER="PASS"',  # 조건 필터링 (AF_popmax 30-70%)
            '-O', 'z',  # bgzip 압축 형식
            '-o', docker_output,
            docker_vcf_input  # VCF 파일 경로 또는 URL
        ])
        
        print(f"🔧 실행 명령: {' '.join(docker_cmd)}")
        result = subprocess.run(
            docker_cmd,
            capture_output=True,
            text=True,
            check=True
        )
        
        if result.stdout:
            print(result.stdout)
        if result.stderr:
            print(result.stderr)
        
        print(f"✅ 필터링 완료: {output_vcf}")
        
        # VCF 파일 정렬 (인덱스 생성 전 필수)
        print("🔄 VCF 파일 정렬 중...")
        sort_docker_cmd = [
            'docker', 'run', '--rm',
            '--user', f'{user_id}:{group_id}',
            '-v', f'{output_dir_abs}:/output',
            docker_image,
            'bcftools', 'sort',
            '-O', 'z',
            '-o', docker_output,
            docker_output
        ]
        subprocess.run(sort_docker_cmd, check=True, capture_output=True, text=True)
        print("✅ VCF 파일 정렬 완료")
        
        # 인덱스 파일 생성 (.tbi)
        index_file = f"{output_vcf}.tbi"
        if Path(output_vcf).exists():
            index_docker_cmd = [
                'docker', 'run', '--rm',
                '--user', f'{user_id}:{group_id}',
                '-v', f'{output_dir_abs}:/output',
                docker_image,
                'bcftools', 'index', '-t', docker_output
            ]
            print(f"🔧 인덱스 생성: {' '.join(index_docker_cmd)}")
            subprocess.run(index_docker_cmd, check=True, capture_output=True, text=True)
            print(f"✅ 인덱스 생성 완료: {index_file}")
        
        return True
        
    except subprocess.CalledProcessError as e:
        print(f"❌ 오류: bcftools 실행 실패")
        print(f"   명령: {' '.join(docker_cmd)}")
        print(f"   반환 코드: {e.returncode}")
        if e.stdout:
            print(f"   stdout: {e.stdout}")
        if e.stderr:
            print(f"   stderr: {e.stderr}")
        return False


def convert_vcf_to_tsv(vcf_file, output_tsv, docker_image='biocontainers/bcftools:v1.9-1-deb_cv1'):
    """
    필터링된 VCF 파일을 TSV 형식으로 변환합니다.
    
    Args:
        vcf_file: VCF.bgz 파일 경로
        output_tsv: 출력 TSV 파일 경로
        docker_image: Docker 이미지 (기본값: biocontainers/bcftools:v1.9-1-deb_cv1)
        
    Returns:
        bool: 성공하면 True, 실패하면 False
    """
    if not Path(vcf_file).exists():
        print(f"❌ 오류: VCF 파일을 찾을 수 없습니다: {vcf_file}")
        return False
    
    output_path = Path(output_tsv)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    
    print(f"🔄 VCF 파일을 TSV 형식으로 변환 중...")
    print(f"   입력 VCF: {vcf_file}")
    print(f"   출력 TSV: {output_tsv}")
    
    # 절대 경로로 변환
    vcf_file_abs = str(Path(vcf_file).resolve())
    output_dir_abs = str(Path(output_tsv).parent.resolve())
    
    # Docker 컨테이너 내부 경로
    docker_vcf = f"/input_vcf/{Path(vcf_file).name}"
    docker_output = f"/output/{Path(output_tsv).name}"
    
    # 현재 사용자 ID와 그룹 ID 가져오기
    user_id = os.getuid()
    group_id = os.getgid()
    
    try:
        # bcftools query로 TSV 변환
        # 형식: CHROM, POS, REF, ALT, ID (rsid)
        docker_cmd = [
            'docker', 'run', '--rm',
            '--user', f'{user_id}:{group_id}',
            '-v', f'{Path(vcf_file).parent.resolve()}:/input_vcf:ro',
            '-v', f'{output_dir_abs}:/output',
            docker_image,
            'bcftools', 'query',
            '-f', '%CHROM\t%POS\t%REF\t%ALT\t%ID\n',
            docker_vcf
        ]
        
        print(f"🔧 실행 명령: {' '.join(docker_cmd)}")
        # 임시 파일에 먼저 저장
        temp_tsv = str(output_tsv) + '.tmp'
        with open(temp_tsv, 'w') as outfile:
            result = subprocess.run(
                docker_cmd,
                stdout=outfile,
                stderr=subprocess.PIPE,
                text=True,
                check=True
            )
        
        if result.stderr:
            print(result.stderr)
        
        # TSV 파일의 chromosome에서 'chr' 접두사 제거 (NCBI 버전으로 변환)
        print("🔄 chromosome에서 'chr' 접두사 제거 중 (NCBI 버전으로 변환)...")
        with open(temp_tsv, 'r') as infile, open(output_tsv, 'w') as outfile:
            for line in infile:
                line = line.strip()
                if not line:
                    outfile.write('\n')
                    continue
                
                fields = line.split('\t')
                if len(fields) > 0:
                    chrom = fields[0].strip()
                    # 'chr' 접두사가 있으면 제거
                    if chrom.startswith('chr'):
                        # chr1, chr2, ... -> 1, 2, ...
                        # chrX -> X, chrY -> Y, chrM 또는 chrMT -> MT
                        if chrom.upper() == 'CHRM' or chrom.upper() == 'CHRMT':
                            fields[0] = 'MT'
                        elif chrom.upper() == 'CHRX':
                            fields[0] = 'X'
                        elif chrom.upper() == 'CHRY':
                            fields[0] = 'Y'
                        else:
                            # chr1 -> 1, chr2 -> 2, ...
                            fields[0] = chrom[3:]  # 'chr' 제거 (3글자)
                    # 'chr' 접두사가 없으면 그대로 유지 (이미 NCBI 버전)
                
                outfile.write('\t'.join(fields) + '\n')
        
        # 임시 파일 삭제
        Path(temp_tsv).unlink()
        
        print(f"✅ TSV 파일 생성 완료: {output_tsv}")
        return True
        
    except subprocess.CalledProcessError as e:
        print(f"❌ 오류: bcftools query 실행 실패")
        print(f"   명령: {' '.join(docker_cmd)}")
        print(f"   반환 코드: {e.returncode}")
        if e.stderr:
            print(f"   stderr: {e.stderr}")
        return False


def write_bed_from_callable_tsv(tsv_file: Path, bed_file: Path) -> bool:
    """
    Callable region TSV(CHROM, POS, REF, ALT, ID)를 읽어 BED 파일을 생성합니다.

    Args:
        tsv_file: 입력 TSV 파일 경로
        bed_file: 출력 BED 파일 경로

    Returns:
        bool: 성공 시 True, 실패 시 False
    """
    if not tsv_file.exists():
        print(f"❌ 오류: TSV 파일을 찾을 수 없습니다: {tsv_file}")
        return False

    bed_file = Path(bed_file)
    bed_file.parent.mkdir(parents=True, exist_ok=True)

    try:
        with open(tsv_file, 'r', encoding='utf-8') as infile, open(bed_file, 'w', encoding='utf-8') as outfile:
            for line in infile:
                line = line.strip()
                if not line:
                    continue
                fields = line.split('\t')
                if len(fields) < 4:
                    continue
                chrom = fields[0]
                pos = int(fields[1])
                ref = fields[2]
                alt = fields[3]
                name = fields[4] if len(fields) > 4 else f"{chrom}:{pos}:{ref}:{alt}"
                # BED: 0-based start, end exclusive. end = pos + len(ref)
                start_0 = pos - 1
                end_excl = pos + len(ref)
                outfile.write(f"{chrom}\t{start_0}\t{end_excl}\t{name}\n")
        print(f"✅ BED 파일 생성 완료: {bed_file}")
        return True
    except Exception as e:
        print(f"❌ 오류: BED 파일 생성 실패: {e}")
        return False


def load_config(config_path: Path) -> dict:
    """
    config.yaml 파일을 로드합니다.
    
    Args:
        config_path: config.yaml 파일 경로
    
    Returns:
        dict: 설정 딕셔너리
    """
    if not config_path.exists():
        print(f"❌ 오류: 설정 파일을 찾을 수 없습니다: {config_path}")
        sys.exit(1)
    
    with open(config_path, 'r', encoding='utf-8') as f:
        config = yaml.safe_load(f)
    
    return config


def main():
    """
    메인 함수: ART-DECO 설정 파일 생성
    """
    parser = argparse.ArgumentParser(
        description='ART-DECO 설정 파일 생성 (gnomAD VCF.bgz + BED)',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
사용 예시:
    # config.yaml에서 경로 읽어오기:
    python art_deco_make_callable_region.py --config src/config.yaml
    
    # 직접 파일 경로 지정:
    python art_deco_make_callable_region.py \\
        --vcf /path/to/gnomad.exomes.r2.1.1.sites.vcf.bgz \\
        --bed reference/edsf/edsf_1000189215_20mm_primary_targets_nochr.bed \\
        --output reference/art-deco/art_deco_callable_region.tsv
        """
    )
    
    parser.add_argument(
        '--config',
        type=str,
        default='src/config.yaml',
        help='설정 파일 경로 (기본값: src/config.yaml)'
    )
    
    parser.add_argument(
        '--vcf',
        type=str,
        default=None,
        help='gnomAD VCF.bgz 파일 경로 또는 URL (지정하지 않으면 config.yaml에서 읽어옴)'
    )
    
    parser.add_argument(
        '--bed',
        type=str,
        default=None,
        help='BED 파일 경로 (지정하지 않으면 config.yaml에서 읽어옴)'
    )
    
    parser.add_argument(
        '--output',
        type=str,
        default=None,
        help='출력 TSV 파일 경로 (지정하지 않으면 config.yaml에서 읽어옴)'
    )
    
    parser.add_argument(
        '--docker-image',
        type=str,
        default='biocontainers/bcftools:v1.9-1-deb_cv1',
        help='Docker 이미지 (기본값: biocontainers/bcftools:v1.9-1-deb_cv1)'
    )
    
    parser.add_argument(
        '--temp-dir',
        type=str,
        default=None,
        help='임시 파일 저장 디렉토리 (기본값: 출력 파일과 같은 디렉토리)'
    )
    
    args = parser.parse_args()
    
    # Docker 확인
    if not check_docker():
        return 1
    
    # 설정 파일 로드
    config_path = Path(args.config)
    if not config_path.is_absolute():
        project_root = Path(__file__).parent.parent
        config_path = project_root / config_path
    
    config = load_config(config_path)
    project_root = config_path.parent.parent
    
    # VCF 파일 경로 결정
    if args.vcf:
        vcf_file = args.vcf
    else:
        # config.yaml에서 읽어오기 (gnomad_exomes_vcf_file 사용, 없으면 gnomad_vcf_file 사용)
        reference_dir = project_root / config['reference']['base_dir']
        if 'gnomad_exomes_vcf_file' in config['reference']:
            vcf_filename = config['reference']['gnomad_exomes_vcf_file']
        else:
            vcf_filename = config['reference']['gnomad_vcf_file']
        vcf_file = str(reference_dir / vcf_filename)
    
    # BED 파일 경로 결정
    if args.bed:
        bed_file = Path(args.bed)
        if not bed_file.is_absolute():
            bed_file = project_root / bed_file
    else:
        # config.yaml에서 읽어오기
        reference_dir = project_root / config['reference']['base_dir']
        bed_filename = config['reference']['mane_exon_bed_file']
        bed_file = reference_dir / bed_filename
    
    # 출력 TSV 파일 경로 결정
    if args.output:
        output_file = Path(args.output)
        if not output_file.is_absolute():
            output_file = project_root / output_file
    else:
        # config.yaml에서 읽어오기
        reference_dir = project_root / config['reference']['base_dir']
        tsv_filename = config['reference']['art_deco_callable_region_tsv_file']
        output_file = reference_dir / tsv_filename
    
    output_file = output_file.resolve()
    output_file.parent.mkdir(parents=True, exist_ok=True)
    
    # 임시 디렉토리 설정
    if args.temp_dir:
        temp_dir = Path(args.temp_dir).resolve()
    else:
        temp_dir = output_file.parent
    
    temp_dir.mkdir(parents=True, exist_ok=True)
    
    # 1. VCF 파일을 BED 영역으로 필터링
    filtered_vcf = temp_dir / "gnomad_filtered.vcf.gz"
    if not filter_vcf_by_bed(vcf_file, bed_file, filtered_vcf, args.docker_image):
        return 1
    
    # 2. 필터링된 VCF를 TSV로 변환
    if not convert_vcf_to_tsv(filtered_vcf, output_file, args.docker_image):
        return 1

    # 3. TSV에서 BED 생성 (동일 경로, 확장자만 .bed)
    output_bed = output_file.with_suffix('.bed')
    if not write_bed_from_callable_tsv(output_file, output_bed):
        return 1

    print("\n✅ ART-DECO 설정 파일 생성 완료!")
    print(f"   출력 TSV 파일: {output_file}")
    print(f"   출력 BED 파일: {output_bed}")
    
    # 중간 파일 정리
    print("\n🗑️  중간 파일 삭제 중...")
    try:
        # 필터링된 VCF 파일 삭제
        if filtered_vcf.exists():
            filtered_vcf.unlink()
            print(f"   ✅ 삭제: {filtered_vcf}")
        
        # VCF 인덱스 파일 삭제
        vcf_index = Path(f"{filtered_vcf}.tbi")
        if vcf_index.exists():
            vcf_index.unlink()
            print(f"   ✅ 삭제: {vcf_index}")
        
        print("✅ 중간 파일 정리 완료!")
        
    except Exception as e:
        print(f"⚠️  경고: 중간 파일 삭제 중 오류 발생: {e}")
        print("   파일은 수동으로 삭제해주세요.")
    
    return 0


if __name__ == "__main__":
    sys.exit(main())
