#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
SpliceAI VCF 파일을 BED 영역으로 필터링하는 스크립트

작성자: TSO500 파이프라인
설명: 
- 일루미나 basespace에서 다운로드한 SpliceAI VCF 파일(raw.snv.vcf.gz, raw.indel.vcf.gz)을
  TST500C_manifest.bed 영역과 겹치는 영역만 추출
- Docker 컨테이너(biocontainers/bcftools:v1.9-1-deb_cv1)를 사용하여 BED 영역으로 필터링
- 출력 파일은 일반 VCF 형식(.vcf, 압축 없음)으로 생성되며, chromosome 형식은 입력과 동일하게 유지

동작 단계:
1. BED 파일에서 'chr' 접두사 제거 (VCF 형식에 맞춤)
2. Docker를 사용하여 VCF 파일을 BED 영역으로 필터링
3. 필터링된 결과 VCF 파일 정렬
4. 인덱스 파일 생성 (.idx)

참고:
- https://asia.ensembl.org/info/docs/tools/vep/script/vep_plugins.html#spliceai
- 일루미나 basespace: https://basespace.illumina.com/s/otSPW8hnhaZR
- 프로젝트 안에 raw.snv.vcf.gz과 raw.indel.vcf.gz 파일이 있음
- Docker 이미지: biocontainers/bcftools:v1.9-1-deb_cv1
"""

import argparse
import subprocess
import sys
import os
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


def filter_vcf_by_bed(vcf_file, bed_file, output_file, docker_image='biocontainers/bcftools:v1.9-1-deb_cv1'):
    """
    Docker를 사용하여 VCF 파일을 BED 영역으로 필터링합니다.
    
    처리 과정:
    1. BED 파일에서 'chr' 접두사 제거하여 임시 BED 파일 생성
    2. bcftools view로 VCF 파일을 BED 영역으로 필터링 (일반 VCF 형식으로 출력)
    3. bcftools sort로 결과 VCF 파일 정렬
    4. 인덱스 파일 생성 (.idx)
    
    Args:
        vcf_file: 입력 VCF 파일 경로 (.vcf 또는 .vcf.gz, chromosome 형식: 1, 2, ...)
        bed_file: BED 파일 경로 (chromosome 형식: chr1, chr2, ...)
        output_file: 출력 VCF 파일 경로 (.vcf 또는 .vcf.gz 지정 가능, 실제 출력은 .vcf)
        docker_image: Docker 이미지 (기본값: biocontainers/bcftools:v1.9-1-deb_cv1)
        
    Returns:
        bool: 성공하면 True, 실패하면 False
        
    Note:
        - 출력 파일은 항상 일반 VCF 형식(.vcf, 압축 없음)으로 생성됩니다
        - 사용자가 .vcf.gz로 지정해도 자동으로 .vcf로 변경됩니다
        - 최종 출력 파일의 chromosome 형식은 입력 파일과 동일하게 유지됩니다
    """
    if not Path(vcf_file).exists():
        print(f"❌ 오류: VCF 파일을 찾을 수 없습니다: {vcf_file}")
        return False
    
    if not Path(bed_file).exists():
        print(f"❌ 오류: BED 파일을 찾을 수 없습니다: {bed_file}")
        return False
    
    # 출력 디렉토리 생성
    output_path = Path(output_file)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    
    print(f"📂 입력 VCF: {vcf_file}")
    print(f"📂 BED 파일: {bed_file}")
    print(f"📂 출력 VCF: {output_file}")
    
    # 절대 경로로 변환
    vcf_file_abs = str(Path(vcf_file).resolve())
    bed_file_abs = str(Path(bed_file).resolve())
    output_file_abs = str(Path(output_file).resolve())
    output_dir_abs = str(Path(output_file).parent.resolve())
    
    # ===== 1단계: BED 파일 변환 (chr 접두사 제거) =====
    # VCF 파일은 'chr' 없이 '1', '2' 형식이므로, BED 파일의 'chr' 접두사를 제거하여
    # VCF 파일 형식에 맞춥니다. (효율성을 위해 작은 BED 파일만 변환)
    temp_bed_file = None
    try:
        # 임시 BED 파일 생성 (chr 제거)
        temp_bed_file = Path(output_dir_abs) / f"temp_{Path(bed_file).name}"
        
        print(f"🔄 [1단계] BED 파일 변환 중: 'chr' 접두사 제거...")
        with open(bed_file, 'r') as infile, open(temp_bed_file, 'w') as outfile:
            for line in infile:
                line = line.strip()
                if not line:
                    continue
                fields = line.split('\t')
                if len(fields) >= 3:
                    # chromosome에서 'chr' 제거 (예: chr1 → 1)
                    chrom = fields[0].replace('chr', '')
                    # 나머지 필드 그대로 유지
                    fields[0] = chrom
                    outfile.write('\t'.join(fields) + '\n')
        
        print(f"✅ 임시 BED 파일 생성: {temp_bed_file}")
        bed_file_to_use = temp_bed_file
        docker_bed_path = f"/data/{temp_bed_file.name}"
    except Exception as e:
        print(f"⚠️  경고: BED 파일 변환 실패, 원본 파일 사용: {e}")
        bed_file_to_use = bed_file
        docker_bed_path = f"/input_bed/{Path(bed_file).name}"
    
    # VCF 파일은 원본 그대로 사용 (chromosome 형식: 1, 2, ...)
    vcf_file_to_use = vcf_file
    docker_vcf_path = f"/input_vcf/{Path(vcf_file).name}"
    
    # 출력 파일 확장자를 .vcf로 변경 (gzip 제거)
    # 사용자가 .vcf.gz로 지정해도 일반 VCF 형식으로 출력됩니다
    output_file_path = Path(output_file)
    if output_file_path.suffix == '.gz':
        output_file_vcf = str(output_file_path.with_suffix(''))
    else:
        output_file_vcf = output_file
    
    # Docker 컨테이너 내부 경로
    docker_output = f"/data/{Path(output_file_vcf).name}"
    
    try:
        # 현재 사용자 ID와 그룹 ID 가져오기
        import os
        user_id = os.getuid()
        group_id = os.getgid()
        
        # ===== 2단계: Docker를 사용한 VCF 파일 필터링 =====
        # bcftools view를 사용하여 BED 영역으로 필터링
        # Docker run 명령 구성
        docker_cmd = [
            'docker', 'run', '--rm',
            '--user', f'{user_id}:{group_id}',  # 현재 사용자로 실행하여 권한 문제 해결
            '-v', f'{output_dir_abs}:/data',  # 출력 디렉토리 마운트
            '-v', f'{Path(vcf_file).parent.resolve()}:/input_vcf:ro',  # VCF 파일 디렉토리 (읽기 전용)
            docker_image,
            'bcftools', 'view',
            '-R', docker_bed_path,  # BED 파일로 지정된 영역만 추출 (chr 제거된 버전)
            '-O', 'v',  # VCF 형식 (압축 없음)
            '-o', docker_output,  # 출력 파일
            docker_vcf_path  # 입력 파일
        ]
        
        print(f"🔧 [2단계] 실행 명령: {' '.join(docker_cmd)}")
        result = subprocess.run(
            docker_cmd,
            capture_output=True,
            text=True,
            check=True
        )
        
        if result.stdout:
            print(result.stdout)
        
        print(f"✅ 필터링 완료: {output_file_vcf}")
        
        # 출력 파일 경로 업데이트
        output_file = output_file_vcf
        
        # ===== 3단계: VCF 파일 정렬 =====
        # chromosome과 position 기준으로 정렬
        if Path(output_file).exists():
            print(f"🔄 [3단계] VCF 파일 정렬 중...")
            sorted_output = f"{output_file}.sorted"
            docker_sorted_output = f"/data/{Path(sorted_output).name}"
            
            sort_docker_cmd = [
                'docker', 'run', '--rm',
                '--user', f'{user_id}:{group_id}',
                '-v', f'{output_dir_abs}:/data',
                docker_image,
                'bcftools', 'sort',
                '-O', 'v',  # VCF 형식 (압축 없음)
                '-o', docker_sorted_output,
                docker_output
            ]
            
            try:
                subprocess.run(sort_docker_cmd, check=True, capture_output=True)
                # 정렬된 파일로 교체
                Path(output_file).unlink()
                Path(sorted_output).rename(output_file)
                print(f"✅ VCF 파일 정렬 완료")
            except subprocess.CalledProcessError as e:
                print(f"⚠️  경고: VCF 파일 정렬 실패, 원본 파일 사용: {e.stderr.decode() if e.stderr else 'Unknown error'}")
        
        # ===== 4단계: 인덱스 파일 생성 (선택사항) =====
        # 일반 VCF 파일용 인덱스 (.idx) 생성
        index_file = f"{output_file}.idx"
        if Path(output_file).exists():
            index_docker_cmd = [
                'docker', 'run', '--rm',
                '--user', f'{user_id}:{group_id}',  # 현재 사용자로 실행
                '-v', f'{output_dir_abs}:/data',
                docker_image,
                'bcftools', 'index', docker_output  # 일반 VCF는 -t 옵션 없이 사용
            ]
            print(f"🔧 [4단계] 인덱스 생성: {' '.join(index_docker_cmd)}")
            try:
                subprocess.run(index_docker_cmd, check=True, capture_output=True)
                print(f"✅ 인덱스 생성 완료: {index_file}")
            except subprocess.CalledProcessError as e:
                print(f"⚠️  경고: 인덱스 생성 실패 (파일은 정상적으로 생성됨): {e.stderr.decode() if e.stderr else 'Unknown error'}")
        
        # ===== 정리: 임시 파일 삭제 =====
        if temp_bed_file and temp_bed_file.exists():
            temp_bed_file.unlink()
            print(f"🗑️  임시 BED 파일 삭제: {temp_bed_file}")
        
        return True
        
    except subprocess.CalledProcessError as e:
        print(f"❌ 오류: Docker bcftools 실행 실패")
        if e.stdout:
            print(f"   stdout: {e.stdout}")
        if e.stderr:
            print(f"   stderr: {e.stderr}")
        
        # 에러 발생 시에도 임시 BED 파일 정리
        if temp_bed_file and temp_bed_file.exists():
            temp_bed_file.unlink()
        
        return False


def main():
    """메인 함수"""
    parser = argparse.ArgumentParser(
        description="SpliceAI VCF 파일을 BED 영역으로 필터링",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
예시:
  # SNV 파일 필터링:
  python spliceai_filter_position_by_bed.py \\
    --snv /Storage01/TSO500/env/spliceai/spliceai_scores.raw.snv.hg19.vcf.gz \\
    --bed /Storage01/TSO500/env/dragen/TST500C_manifest.bed \\
    --output-snv /Storage01/TSO500/env/spliceai/spliceai_scores.raw.snv.hg19.filtered.vcf
  
  # Indel 파일 필터링:
  python spliceai_filter_position_by_bed.py \\
    --indel /Storage01/TSO500/env/spliceai/spliceai_scores.raw.indel.hg19.vcf.gz \\
    --bed /Storage01/TSO500/env/dragen/TST500C_manifest.bed \\
    --output-indel /Storage01/TSO500/env/spliceai/spliceai_scores.raw.indel.hg19.filtered.vcf
  
  # 두 파일 모두 필터링:
  python spliceai_filter_position_by_bed.py \\
    --snv /Storage01/TSO500/env/spliceai/spliceai_scores.raw.snv.hg19.vcf.gz \\
    --indel /Storage01/TSO500/env/spliceai/spliceai_scores.raw.indel.hg19.vcf.gz \\
    --bed /Storage01/TSO500/env/dragen/TST500C_manifest.bed \\
    --output-snv /Storage01/TSO500/env/spliceai/spliceai_scores.raw.snv.hg19.filtered.vcf \\
    --output-indel /Storage01/TSO500/env/spliceai/spliceai_scores.raw.indel.hg19.filtered.vcf
  
  참고:
    - 출력 파일은 항상 일반 VCF 형식(.vcf, 압축 없음)으로 생성됩니다
    - .vcf.gz로 지정해도 자동으로 .vcf로 변경됩니다
    - 최종 출력 파일의 chromosome 형식은 입력 파일과 동일하게 유지됩니다
        """
    )
    
    parser.add_argument(
        '--snv',
        type=str,
        help='SNV VCF 파일 경로 (.vcf 또는 .vcf.gz)'
    )
    
    parser.add_argument(
        '--indel',
        type=str,
        help='Indel VCF 파일 경로 (.vcf 또는 .vcf.gz)'
    )
    
    parser.add_argument(
        '--bed',
        type=str,
        default='/Storage01/TSO500/env/dragen/TST500C_manifest.bed',
        help='BED 파일 경로 (기본값: /Storage01/TSO500/env/dragen/TST500C_manifest.bed)'
    )
    
    parser.add_argument(
        '--output-snv',
        type=str,
        help='출력 SNV VCF 파일 경로 (.vcf 또는 .vcf.gz 지정 가능, 실제 출력은 .vcf)'
    )
    
    parser.add_argument(
        '--output-indel',
        type=str,
        help='출력 Indel VCF 파일 경로 (.vcf 또는 .vcf.gz 지정 가능, 실제 출력은 .vcf)'
    )
    
    parser.add_argument(
        '--docker-image',
        type=str,
        default='biocontainers/bcftools:v1.9-1-deb_cv1',
        help='Docker 이미지 (기본값: biocontainers/bcftools:v1.9-1-deb_cv1)'
    )
    
    args = parser.parse_args()
    
    # Docker 확인
    if not check_docker():
        return 1
    
    success_count = 0
    total_count = 0
    
    # SNV 파일 처리
    if args.snv:
        total_count += 1
        if not args.output_snv:
            # 출력 파일이 지정되지 않으면 자동 생성
            snv_path = Path(args.snv)
            args.output_snv = str(snv_path.parent / f"{snv_path.stem}.filtered.vcf.gz")
        
        if filter_vcf_by_bed(args.snv, args.bed, args.output_snv, args.docker_image):
            success_count += 1
    
    # Indel 파일 처리
    if args.indel:
        total_count += 1
        if not args.output_indel:
            # 출력 파일이 지정되지 않으면 자동 생성
            indel_path = Path(args.indel)
            args.output_indel = str(indel_path.parent / f"{indel_path.stem}.filtered.vcf.gz")
        
        if filter_vcf_by_bed(args.indel, args.bed, args.output_indel, args.docker_image):
            success_count += 1
    
    # 결과 출력
    print("\n" + "=" * 70)
    print("필터링 결과")
    print("=" * 70)
    print(f"성공: {success_count}/{total_count}")
    
    if success_count == total_count:
        print("✅ 모든 파일 필터링 완료!")
        return 0
    else:
        print("❌ 일부 파일 필터링 실패")
        return 1


if __name__ == "__main__":
    sys.exit(main())

